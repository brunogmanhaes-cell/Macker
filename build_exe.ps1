<#
.SYNOPSIS
    Compila o executável único Macker.exe v2.3.0 em app\Macker.exe com ícone próprio, metadados Windows, consolidação da pasta app\macros\ e pacote opcional limpo para GitHub Releases.

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -Zip
    .\build_exe.ps1 -OneDir
    .\build_exe.ps1 -Mode nuitka
#>
param(
    [ValidateSet("pyinstaller", "nuitka")]
    [string]$Mode = "pyinstaller",
    [switch]$OneFile,
    [switch]$OneDir,
    [switch]$Zip
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$IconPath = Join-Path $ProjectRoot "assets\macker.ico"
$VersionFile = Join-Path $ProjectRoot "version_info.txt"

if (-not (Test-Path $Python)) {
    throw "Ambiente virtual não encontrado em $Python. Crie a .venv e instale as dependências primeiro."
}

$UseOneFile = -not $OneDir
$BuildRoot = Join-Path $ProjectRoot "build"

Push-Location $ProjectRoot
$MacrosBackup = $null
$ReleaseStage = $null
try {
    $Version = (& $Python -c "import sys; sys.path.insert(0, 'src'); import macker; print(macker.__version__)").Trim()
    if (-not $Version) { $Version = "2.3.0" }

    if (-not (Test-Path $IconPath)) {
        Write-Host "Gerando assets\macker.ico..." -ForegroundColor Cyan
        & $Python "scripts\generate_assets.py"
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao gerar assets\macker.ico"
        }
    }

    if ($Mode -eq "pyinstaller") {
        $AppDir = Join-Path $ProjectRoot "app"
        $AppMacrosDir = Join-Path $AppDir "macros"
        $AppExe = Join-Path $AppDir "Macker.exe"
        $DistMacrosDir = Join-Path $ProjectRoot "dist\Macker\macros"

        if ($UseOneFile -and (Test-Path $AppMacrosDir)) {
            $existingAppMacros = Get-ChildItem -Path $AppMacrosDir -File -ErrorAction SilentlyContinue
            if ($existingAppMacros) {
                New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null
                $MacrosBackup = Join-Path $BuildRoot ("_macros_backup_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $MacrosBackup -Force | Out-Null
                Copy-Item -Path (Join-Path $AppMacrosDir "*") -Destination $MacrosBackup -Recurse -Force
                Write-Host "Backup temporário criado para app\macros ($($existingAppMacros.Count) arquivo(s))." -ForegroundColor DarkCyan
            }
        }
        elseif (-not $UseOneFile -and (Test-Path $DistMacrosDir)) {
            $existingMacros = Get-ChildItem -Path $DistMacrosDir -File -ErrorAction SilentlyContinue
            if ($existingMacros) {
                New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null
                $MacrosBackup = Join-Path $BuildRoot ("_macros_backup_" + [guid]::NewGuid().ToString("N"))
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

        if ($UseOneFile) {
            $args += "--onefile"
        } else {
            $args += "--onedir"
        }

        $args += "src\macker\main.py"
        & $Python @args

        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller falhou com código $LASTEXITCODE"
        }

        if ($UseOneFile) {
            $BuiltExe = Join-Path $ProjectRoot "dist\Macker.exe"
            if (-not (Test-Path $BuiltExe)) {
                throw "Executável não encontrado após PyInstaller: $BuiltExe"
            }

            New-Item -ItemType Directory -Path $AppDir -Force | Out-Null
            New-Item -ItemType Directory -Path $AppMacrosDir -Force | Out-Null

            $AppInternal = Join-Path $AppDir "_internal"
            if (Test-Path $AppInternal) {
                Remove-Item -Path $AppInternal -Recurse -Force -ErrorAction SilentlyContinue
            }

            Copy-Item -Path $BuiltExe -Destination $AppExe -Force

            if ($MacrosBackup -and (Test-Path $MacrosBackup)) {
                Copy-Item -Path (Join-Path $MacrosBackup "*") -Destination $AppMacrosDir -Recurse -Force
                Write-Host "Macros de app\macros restauradas." -ForegroundColor DarkCyan
            }

            # Consolidação e proteção [S4] das macros existentes sem sobrescrever edições em app\macros\
            $MacroSources = @(
                (Join-Path $ProjectRoot "dist\Macker\macros"),
                (Join-Path $ProjectRoot "macros")
            )
            try {
                if ($env:APPDATA) {
                    $MacroSources += (Join-Path $env:APPDATA "Macker\macros")
                }
            } catch {
                # Ambiente restrito sem acesso a APPDATA
            }

            $consolidated = 0
            foreach ($srcDir in $MacroSources) {
                if (-not $srcDir) { continue }
                try {
                    if (-not (Test-Path $srcDir)) { continue }
                    Get-ChildItem -Path $srcDir -Filter "*.json" -File -ErrorAction SilentlyContinue | ForEach-Object {
                        if ($_.Name.ToLower() -eq "config.json") { return }
                        $destFile = Join-Path $AppMacrosDir $_.Name
                        if (-not (Test-Path $destFile)) {
                            Copy-Item -Path $_.FullName -Destination $destFile -Force
                            $consolidated++
                        }
                    }
                } catch {
                    # Ignora pastas sem permissão de leitura no sandbox
                }
            }

            Write-Host "Build único concluído: app\Macker.exe ($consolidated macro(s) consolidada(s) em app\macros\)" -ForegroundColor Green

            if ($Zip) {
                New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null
                $ReleaseStage = Join-Path $BuildRoot ("_release_stage_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $ReleaseStage -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $ReleaseStage "macros") -Force | Out-Null
                Copy-Item -Path $AppExe -Destination (Join-Path $ReleaseStage "Macker.exe") -Force

                $zipName = "Macker-v$Version-win64.zip"
                $zipPath = Join-Path $ProjectRoot "dist\$zipName"
                $shaPath = "$zipPath.sha256"
                if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                [System.IO.Compression.ZipFile]::CreateFromDirectory(
                    $ReleaseStage,
                    $zipPath,
                    [System.IO.Compression.CompressionLevel]::Optimal,
                    $false
                )
                $hash = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLower()
                "$hash  $zipName" | Set-Content -Path $shaPath -Encoding ascii
                Write-Host "Pacote Release limpo gerado: dist\$zipName (SHA-256 salvo, sem macros pessoais)" -ForegroundColor Green
            }
        } else {
            # Limpeza segura de traduções e plugins não utilizados no modo --onedir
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
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                [System.IO.Compression.ZipFile]::CreateFromDirectory(
                    (Join-Path $ProjectRoot "dist\Macker"),
                    $zipPath,
                    [System.IO.Compression.CompressionLevel]::Optimal,
                    $false
                )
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
        if ($UseOneFile) {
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
    if ($ReleaseStage -and (Test-Path $ReleaseStage)) {
        Remove-Item -Path $ReleaseStage -Recurse -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
