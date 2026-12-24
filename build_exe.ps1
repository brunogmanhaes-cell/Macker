<#
.SYNOPSIS
    Compila o executável Macker.exe v2.3.1 em app\Macker.exe (ou dist\Macker\ com -OneDir),
    com ícone próprio, metadados Windows, preservação/consolidação segura de app\macros\ e
    empacotamento opcional limpo para GitHub Releases (-Zip).

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -Zip
    .\build_exe.ps1 -OneDir
    .\build_exe.ps1 -Mode nuitka -Zip
#>
param(
    [ValidateSet("pyinstaller", "nuitka")]
    [string]$Mode = "pyinstaller",
    [switch]$OneFile,
    [switch]$OneDir,
    [switch]$Zip,
    [switch]$ConsolidateLegacy
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

if ($OneFile -and $OneDir) {
    throw "Use -OneFile ou -OneDir, não ambos."
}

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$IconPath = Join-Path $ProjectRoot "assets\macker.ico"
$VersionFile = Join-Path $ProjectRoot "version_info.txt"
$PyProjectFile = Join-Path $ProjectRoot "pyproject.toml"
$InitFile = Join-Path $ProjectRoot "src\macker\__init__.py"

if (-not (Test-Path $Python)) {
    throw "Ambiente virtual não encontrado em $Python. Crie a .venv e instale as dependências primeiro."
}

$UseOneFile = -not $OneDir
$BuildRoot = Join-Path $ProjectRoot "build"

function Get-SynchronizedVersion {
    param(
        [string]$PyExe,
        [string]$PyProjectPath,
        [string]$VersionInfoPath
    )

    $initVer = (& $PyExe -c "import sys; sys.path.insert(0, 'src'); import macker; print(macker.__version__)").Trim()
    if (-not $initVer) {
        throw "Não foi possível ler __version__ em src\macker\__init__.py."
    }

    $pyProjectVer = (& $PyExe -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path(r'$PyProjectPath').read_text(encoding='utf-8'))['project']['version'])").Trim()
    if ($initVer -ne $pyProjectVer) {
        throw "Divergência de versão: src\macker\__init__.py='$initVer' != pyproject.toml='$pyProjectVer'."
    }

    if ($initVer -notmatch '^(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?$') {
        throw "Formato de versão inválido: '$initVer'. Esperado X.Y.Z ou X.Y.Z.W."
    }
    $v4Part = if ($Matches[4]) { $Matches[4] } else { "0" }
    $version4 = "$($Matches[1]).$($Matches[2]).$($Matches[3]).$v4Part"
    $expectedTuple = "$($Matches[1]), $($Matches[2]), $($Matches[3]), $v4Part"

    if (-not (Test-Path $VersionInfoPath)) {
        throw "Arquivo de versão não encontrado: $VersionInfoPath"
    }
    $verInfoText = Get-Content -Path $VersionInfoPath -Raw -Encoding UTF8
    if ($verInfoText -notmatch ("filevers=\(" + [regex]::Escape($expectedTuple) + "\)")) {
        throw "Divergência em version_info.txt: filevers não corresponde a ($expectedTuple)."
    }
    if ($verInfoText -notmatch ("prodvers=\(" + [regex]::Escape($expectedTuple) + "\)")) {
        throw "Divergência em version_info.txt: prodvers não corresponde a ($expectedTuple)."
    }
    if ($verInfoText -notmatch ('StringStruct\("FileVersion",\s*"' + [regex]::Escape($version4) + '"\)')) {
        throw "Divergência em version_info.txt: FileVersion não corresponde a $version4."
    }
    if ($verInfoText -notmatch ('StringStruct\("ProductVersion",\s*"' + [regex]::Escape($version4) + '"\)')) {
        throw "Divergência em version_info.txt: ProductVersion não corresponde a $version4."
    }

    return @{
        Version = $initVer
        Version4 = $version4
    }
}

function Backup-TargetMacros {
    param(
        [string]$SourceDir,
        [string]$BackupParentDir
    )

    if (-not (Test-Path $SourceDir)) {
        return $null
    }
    $existing = Get-ChildItem -Path $SourceDir -Recurse -File -Force -ErrorAction SilentlyContinue
    if (-not $existing -or $existing.Count -eq 0) {
        return $null
    }

    New-Item -ItemType Directory -Path $BackupParentDir -Force | Out-Null
    $backupPath = Join-Path $BackupParentDir ("_macros_backup_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $backupPath -Force | Out-Null

    foreach ($entry in (Get-ChildItem -Path $SourceDir -Force -ErrorAction SilentlyContinue)) {
        Copy-Item -Path $entry.FullName -Destination $backupPath -Recurse -Force
    }
    Write-Host "Backup temporário criado para $SourceDir ($($existing.Count) arquivo(s))." -ForegroundColor DarkCyan
    return $backupPath
}

function Restore-MacroBackup {
    param(
        [string]$BackupDir,
        [string]$TargetDir
    )

    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    if (-not $BackupDir -or -not (Test-Path $BackupDir)) {
        return $true
    }
    foreach ($entry in (Get-ChildItem -Path $BackupDir -Force -ErrorAction SilentlyContinue)) {
        Copy-Item -Path $entry.FullName -Destination $TargetDir -Recurse -Force
    }
    Write-Host "Macros restauradas em $TargetDir." -ForegroundColor DarkCyan
    return $true
}

function Invoke-MacroConsolidation {
    param(
        [string]$TargetMacrosDir,
        [string]$ProjectRootDir,
        [bool]$IncludeAppDataLegacy,
        [bool]$WriteInitMarker
    )

    New-Item -ItemType Directory -Path $TargetMacrosDir -Force | Out-Null
    $initMarker = Join-Path $TargetMacrosDir ".macker_initialized"
    $hasInitialized = (Test-Path $initMarker) -or [bool](
        Get-ChildItem -Path $TargetMacrosDir -Filter "*.macker.json" -File -ErrorAction SilentlyContinue
    )

    $macroSources = @(
        (Join-Path $ProjectRootDir "dist\Macker\macros"),
        (Join-Path $ProjectRootDir "macros")
    )
    if ($IncludeAppDataLegacy -or -not $hasInitialized) {
        try {
            if ($env:APPDATA) {
                $macroSources += (Join-Path $env:APPDATA "Macker\macros")
            }
        } catch {
            # Ambiente restrito sem acesso a APPDATA
        }
    }

    $consolidated = 0
    foreach ($srcDir in $macroSources) {
        if (-not $srcDir) { continue }
        try {
            $srcFull = [System.IO.Path]::GetFullPath($srcDir)
            $dstFull = [System.IO.Path]::GetFullPath($TargetMacrosDir)
            if ($srcFull.Equals($dstFull, [System.StringComparison]::OrdinalIgnoreCase)) {
                continue
            }
            if (-not (Test-Path $srcDir)) { continue }
            Get-ChildItem -Path $srcDir -Filter "*.macker.json" -File -ErrorAction SilentlyContinue | ForEach-Object {
                $destFile = Join-Path $TargetMacrosDir $_.Name
                if (-not (Test-Path $destFile)) {
                    Copy-Item -Path $_.FullName -Destination $destFile -Force
                    $consolidated++
                }
            }
        } catch {
            # Ignora pastas sem permissão de leitura no sandbox
        }
    }

    if ($WriteInitMarker -and -not (Test-Path $initMarker)) {
        "initialized" | Set-Content -Path $initMarker -Encoding ascii
    }
    return $consolidated
}

function New-CleanReleaseZip {
    param(
        [string]$SourceDir,
        [string]$ProjectRootDir,
        [string]$Version
    )

    $distDir = Join-Path $ProjectRootDir "dist"
    New-Item -ItemType Directory -Path $distDir -Force | Out-Null
    $zipName = "Macker-v$Version-win64.zip"
    $zipPath = Join-Path $distDir $zipName
    $shaPath = "$zipPath.sha256"
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $SourceDir,
        $zipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )
    $hash = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLower()
    "$hash  $zipName" | Set-Content -Path $shaPath -Encoding ascii
    Write-Host "Pacote Release limpo gerado: dist\$zipName (SHA-256 salvo, sem macros pessoais)" -ForegroundColor Green
}

Push-Location $ProjectRoot
$MacrosBackup = $null
$ReleaseStage = $null
$RestoreSucceeded = $false
try {
    $verInfo = Get-SynchronizedVersion -PyExe $Python -PyProjectPath $PyProjectFile -VersionInfoPath $VersionFile
    $Version = $verInfo.Version
    $Version4 = $verInfo.Version4

    if (-not (Test-Path $IconPath)) {
        Write-Host "Gerando assets\macker.ico..." -ForegroundColor Cyan
        & $Python "scripts\generate_assets.py"
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao gerar assets\macker.ico"
        }
    }

    $AppDir = Join-Path $ProjectRoot "app"
    $AppMacrosDir = Join-Path $AppDir "macros"
    $AppExe = Join-Path $AppDir "Macker.exe"
    $DistMacrosDir = Join-Path $ProjectRoot "dist\Macker\macros"
    $TargetBackupSource = if ($UseOneFile) { $AppMacrosDir } else { $DistMacrosDir }
    $MacrosBackup = Backup-TargetMacros -SourceDir $TargetBackupSource -BackupParentDir $BuildRoot
    if (-not $MacrosBackup) {
        $RestoreSucceeded = $true
    }

    New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null

    if ($Mode -eq "pyinstaller") {
        Write-Host "Gerando Macker.exe v$Version com PyInstaller (ícone próprio, metadados Windows, sem UPX)..." -ForegroundColor Cyan

        $args = @(
            "-m", "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--noupx",
            "--name", "Macker",
            "--specpath", $BuildRoot,
            "--icon", $IconPath,
            "--version-file", $VersionFile,
            "--add-data", "$IconPath;assets",
            "--paths", (Join-Path $ProjectRoot "src"),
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

        $args += (Join-Path $ProjectRoot "src\macker\main.py")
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
            $RestoreSucceeded = Restore-MacroBackup -BackupDir $MacrosBackup -TargetDir $AppMacrosDir
            $consolidated = Invoke-MacroConsolidation `
                -TargetMacrosDir $AppMacrosDir `
                -ProjectRootDir $ProjectRoot `
                -IncludeAppDataLegacy ([bool]$ConsolidateLegacy) `
                -WriteInitMarker $true

            Write-Host "Build único concluído: app\Macker.exe ($consolidated macro(s) *.macker.json consolidada(s) em app\macros\)" -ForegroundColor Green

            if ($Zip) {
                $ReleaseStage = Join-Path $BuildRoot ("_release_stage_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $ReleaseStage -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $ReleaseStage "macros") -Force | Out-Null
                Copy-Item -Path $AppExe -Destination (Join-Path $ReleaseStage "Macker.exe") -Force
                New-CleanReleaseZip -SourceDir $ReleaseStage -ProjectRootDir $ProjectRoot -Version $Version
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
            New-Item -ItemType Directory -Path $DistMacrosDir -Force | Out-Null
            Write-Host "Build concluída: dist\Macker\Macker.exe" -ForegroundColor Green

            if ($Zip) {
                New-CleanReleaseZip -SourceDir (Join-Path $ProjectRoot "dist\Macker") -ProjectRootDir $ProjectRoot -Version $Version
            }

            $RestoreSucceeded = Restore-MacroBackup -BackupDir $MacrosBackup -TargetDir $DistMacrosDir
            [void](Invoke-MacroConsolidation `
                -TargetMacrosDir $DistMacrosDir `
                -ProjectRootDir $ProjectRoot `
                -IncludeAppDataLegacy ([bool]$ConsolidateLegacy) `
                -WriteInitMarker $true)
        }
    }
    elseif ($Mode -eq "nuitka") {
        Write-Host "Gerando Macker.exe v$Version ($Version4) otimizado com Nuitka..." -ForegroundColor Cyan
        $env:PYTHONPATH = Join-Path $ProjectRoot "src"
        $NuitkaOutDir = Join-Path $ProjectRoot "dist\nuitka"

        $args = @(
            "-m", "nuitka",
            "--standalone",
            "--windows-console-mode=disable",
            "--enable-plugin=pyside6",
            "--windows-icon-from-ico=$IconPath",
            "--include-data-file=assets\macker.ico=assets/macker.ico",
            "--product-name=Macker",
            "--file-description=Macker - Macro Recorder & Auto Clicker",
            "--file-version=$Version4",
            "--product-version=$Version4",
            "--output-dir=dist\nuitka",
            "--output-filename=Macker.exe",
            "--include-package=macker"
        )
        if ($UseOneFile) {
            $args += "--onefile"
        }
        $args += (Join-Path $ProjectRoot "src\macker\main.py")

        & $Python @args
        if ($LASTEXITCODE -ne 0) {
            throw "Nuitka falhou com código $LASTEXITCODE"
        }

        if ($UseOneFile) {
            $BuiltExe = Join-Path $NuitkaOutDir "Macker.exe"
            if (-not (Test-Path $BuiltExe)) {
                throw "Executável não encontrado após Nuitka: $BuiltExe"
            }

            New-Item -ItemType Directory -Path $AppDir -Force | Out-Null
            New-Item -ItemType Directory -Path $AppMacrosDir -Force | Out-Null

            $AppInternal = Join-Path $AppDir "_internal"
            if (Test-Path $AppInternal) {
                Remove-Item -Path $AppInternal -Recurse -Force -ErrorAction SilentlyContinue
            }

            Copy-Item -Path $BuiltExe -Destination $AppExe -Force
            $RestoreSucceeded = Restore-MacroBackup -BackupDir $MacrosBackup -TargetDir $AppMacrosDir
            $consolidated = Invoke-MacroConsolidation `
                -TargetMacrosDir $AppMacrosDir `
                -ProjectRootDir $ProjectRoot `
                -IncludeAppDataLegacy ([bool]$ConsolidateLegacy) `
                -WriteInitMarker $true

            Write-Host "Build Nuitka concluído em app\Macker.exe ($consolidated macro(s) *.macker.json consolidada(s) em app\macros\)" -ForegroundColor Green

            if ($Zip) {
                $ReleaseStage = Join-Path $BuildRoot ("_release_stage_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $ReleaseStage -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $ReleaseStage "macros") -Force | Out-Null
                Copy-Item -Path $AppExe -Destination (Join-Path $ReleaseStage "Macker.exe") -Force
                New-CleanReleaseZip -SourceDir $ReleaseStage -ProjectRootDir $ProjectRoot -Version $Version
            }
        } else {
            $NuitkaDistDir = Get-ChildItem -Path $NuitkaOutDir -Directory -Filter "*.dist" -ErrorAction SilentlyContinue | Select-Object -First 1
            if (-not $NuitkaDistDir) {
                throw "Diretório .dist do Nuitka não encontrado em $NuitkaOutDir"
            }
            $DistTarget = Join-Path $ProjectRoot "dist\Macker"
            if (Test-Path $DistTarget) {
                Remove-Item -Path $DistTarget -Recurse -Force
            }
            New-Item -ItemType Directory -Path $DistTarget -Force | Out-Null
            foreach ($entry in (Get-ChildItem -Path $NuitkaDistDir.FullName -Force)) {
                Copy-Item -Path $entry.FullName -Destination $DistTarget -Recurse -Force
            }
            New-Item -ItemType Directory -Path $DistMacrosDir -Force | Out-Null
            Write-Host "Build Nuitka --onedir concluído em dist\Macker\Macker.exe" -ForegroundColor Green

            if ($Zip) {
                New-CleanReleaseZip -SourceDir $DistTarget -ProjectRootDir $ProjectRoot -Version $Version
            }

            $RestoreSucceeded = Restore-MacroBackup -BackupDir $MacrosBackup -TargetDir $DistMacrosDir
            [void](Invoke-MacroConsolidation `
                -TargetMacrosDir $DistMacrosDir `
                -ProjectRootDir $ProjectRoot `
                -IncludeAppDataLegacy ([bool]$ConsolidateLegacy) `
                -WriteInitMarker $true)
        }
    }
}
finally {
    if ($MacrosBackup -and (Test-Path $MacrosBackup)) {
        if ($RestoreSucceeded) {
            Remove-Item -Path $MacrosBackup -Recurse -Force -ErrorAction SilentlyContinue
        } else {
            Write-Warning "Build interrompido antes da restauração das macros. Backup preservado para recuperação manual em: $MacrosBackup"
        }
    }
    if ($ReleaseStage -and (Test-Path $ReleaseStage)) {
        Remove-Item -Path $ReleaseStage -Recurse -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
