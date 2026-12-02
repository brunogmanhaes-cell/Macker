<#
.SYNOPSIS
    Compila o executável Macker.exe v2.2.0 com ícone próprio, metadados Windows, proteção da pasta macros/ e pacote opcional para GitHub Releases.

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -Zip
    .\build_exe.ps1 -Mode pyinstaller -OneFile
    .\build_exe.ps1 -Mode nuitka
#>
param(
    [ValidateSet("pyinstaller", "nuitka")]
    [string]$Mode = "pyinstaller",
    [switch]$OneFile,
    [switch]$Zip
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$IconPath = Join-Path $ProjectRoot "assets\macker.ico"
$VersionFile = Join-Path $ProjectRoot "version_info.txt"

if (-not (Test-Path $Python)) {
    throw "Ambiente virtual não encontrado em $Python. Crie a .venv e instale as dependências primeiro."
}

Push-Location $ProjectRoot
$MacrosBackup = $null
try {
    $Version = (& $Python -c "import sys; sys.path.insert(0, 'src'); import macker; print(macker.__version__)").Trim()
    if (-not $Version) { $Version = "2.2.0" }

    if (-not (Test-Path $IconPath)) {
        Write-Host "Gerando assets\macker.ico..." -ForegroundColor Cyan
        & $Python "scripts\generate_assets.py"
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao gerar assets\macker.ico"
        }
    }

    if ($Mode -eq "pyinstaller") {
        $DistMacrosDir = Join-Path $ProjectRoot "dist\Macker\macros"
        if (-not $OneFile -and (Test-Path $DistMacrosDir)) {
            $existingMacros = Get-ChildItem -Path $DistMacrosDir -File -ErrorAction SilentlyContinue
            if ($existingMacros) {
                $MacrosBackup = Join-Path $env:TEMP ("macker_macros_backup_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $MacrosBackup -Force | Out-Null
                Copy-Item -Path (Join-Path $DistMacrosDir "*") -Destination $MacrosBackup -Recurse -Force
                Write-Host "Backup temporário criado para dist\Macker\macros ($($existingMacros.Count) arquivo(s))." -ForegroundColor DarkCyan
            }
        }

        Write-Host "Gerando Macker.exe v$Version com PyInstaller (ícone próprio, metadados Windows, sem UPX)..." -ForegroundColor Cyan

        $args = @(
            "-m", "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--noupx",
            "--name", "Macker",
            "--icon", $IconPath,
            "--version-file", $VersionFile,
            "--add-data", "assets\macker.ico;assets",
            "--paths", "src",
            # Exclui módulos pesados do PySide6 não utilizados pelo Macker
            "--exclude-module", "PySide6.QtWebEngineCore",
            "--exclude-module", "PySide6.QtWebEngineWidgets",
            "--exclude-module", "PySide6.QtWebEngineQuick",
            "--exclude-module", "PySide6.QtPdf",
            "--exclude-module", "PySide6.QtPdfWidgets",
            "--exclude-module", "PySide6.Qt3DCore",
            "--exclude-module", "PySide6.Qt3DRender",
            "--exclude-module", "PySide6.QtMultimedia",
            "--exclude-module", "PySide6.QtMultimediaWidgets",
            "--exclude-module", "PySide6.QtQuick",
            "--exclude-module", "PySide6.QtQml",
            "--exclude-module", "PySide6.QtCharts",
            "--exclude-module", "PySide6.QtSql",
            "--exclude-module", "PySide6.QtNetwork",
            "--exclude-module", "PySide6.QtSvg",
            "--exclude-module", "PySide6.QtOpenGL",
            "--exclude-module", "PySide6.QtOpenGLWidgets"
        )

        if ($OneFile) {
            $args += "--onefile"
        } else {
            $args += "--onedir"
        }

        $args += "src\macker\main.py"
        & $Python @args

        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller falhou com código $LASTEXITCODE"
        }

        # Limpeza segura de traduções e plugins não utilizados no modo --onedir
        if (-not $OneFile) {
            $qtDir = Join-Path $ProjectRoot "dist\Macker\_internal\PySide6"
            $translationsDir = Join-Path $qtDir "translations"
            if (Test-Path $translationsDir) {
                Get-ChildItem $translationsDir -Filter "*.qm" -ErrorAction SilentlyContinue |
                    Where-Object { $_.Name -notmatch '^(qtbase_pt|qt_pt|qtbase_en|qt_en)' } |
                    Remove-Item -Force -ErrorAction SilentlyContinue
            }
            foreach ($unusedPlugin in @("sqldrivers", "tls", "networkinformation", "generic", "iconengines")) {
                $p = Join-Path $qtDir "plugins\$unusedPlugin"
                if (Test-Path $p) {
                    Remove-Item $p -Recurse -Force -ErrorAction SilentlyContinue
                }
            }
            foreach ($unusedDll in @("opengl32sw.dll", "Qt6Pdf.dll", "Qt6Network.dll", "Qt6Svg.dll", "Qt6Qml.dll", "Qt6Quick.dll")) {
                $d = Join-Path $qtDir $unusedDll
                if (Test-Path $d) {
                    Remove-Item $d -Force -ErrorAction SilentlyContinue
                }
            }
            $DistMacrosDir = Join-Path $ProjectRoot "dist\Macker\macros"
            New-Item -ItemType Directory -Path $DistMacrosDir -Force | Out-Null
            Write-Host "Build concluída: dist\Macker\Macker.exe" -ForegroundColor Green

            if ($Zip) {
                $zipName = "Macker-v$Version-win64.zip"
                $zipPath = Join-Path $ProjectRoot "dist\$zipName"
                $shaPath = "$zipPath.sha256"
                if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
                Compress-Archive -Path (Join-Path $ProjectRoot "dist\Macker\*") -DestinationPath $zipPath -CompressionLevel Optimal
                $hash = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLower()
                "$hash  $zipName" | Set-Content -Path $shaPath -Encoding ascii
                Write-Host "Pacote Release gerado: dist\$zipName (SHA-256 salvo, sem macros pessoais)" -ForegroundColor Green
            }

            if ($MacrosBackup -and (Test-Path $MacrosBackup)) {
                Copy-Item -Path (Join-Path $MacrosBackup "*") -Destination $DistMacrosDir -Recurse -Force
                Write-Host "Macros restauradas em dist\Macker\macros." -ForegroundColor DarkCyan
            }
            $ProjectMacrosDir = Join-Path $ProjectRoot "macros"
            if (Test-Path $ProjectMacrosDir) {
                Get-ChildItem -Path $ProjectMacrosDir -Filter "*.json" -File -ErrorAction SilentlyContinue | ForEach-Object {
                    $destFile = Join-Path $DistMacrosDir $_.Name
                    if (-not (Test-Path $destFile)) {
                        Copy-Item -Path $_.FullName -Destination $destFile -Force
                    }
                }
            }
        } else {
            Write-Host "Build concluída: dist\Macker.exe" -ForegroundColor Green
            if ($Zip) {
                $exePath = Join-Path $ProjectRoot "dist\Macker.exe"
                $shaPath = "$exePath.sha256"
                $hash = (Get-FileHash -Path $exePath -Algorithm SHA256).Hash.ToLower()
                "$hash  Macker.exe" | Set-Content -Path $shaPath -Encoding ascii
                Write-Host "SHA-256 gerado: dist\Macker.exe.sha256" -ForegroundColor Green
            }
        }
    }
    elseif ($Mode -eq "nuitka") {
        Write-Host "Gerando Macker.exe v$Version otimizado com Nuitka..." -ForegroundColor Cyan
        $env:PYTHONPATH = Join-Path $ProjectRoot "src"

        $args = @(
            "-m", "nuitka",
            "--standalone",
            "--windows-console-mode=disable",
            "--enable-plugin=pyside6",
            "--windows-icon-from-ico=$IconPath",
            "--include-data-file=assets\macker.ico=assets/macker.ico",
            "--product-name=Macker",
            "--file-description=Macker - Macro Recorder & Auto Clicker",
            "--file-version=$Version.0",
            "--product-version=$Version.0",
            "--output-dir=dist\nuitka",
            "--output-filename=Macker.exe",
            "--include-package=macker"
        )
        if ($OneFile) {
            $args += "--onefile"
        }
        $args += "src\macker\main.py"

        & $Python @args
        if ($LASTEXITCODE -ne 0) {
            throw "Nuitka falhou com código $LASTEXITCODE"
        }
        Write-Host "Build Nuitka concluída em dist\nuitka" -ForegroundColor Green
    }
}
finally {
    if ($MacrosBackup -and (Test-Path $MacrosBackup)) {
        Remove-Item -Path $MacrosBackup -Recurse -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
