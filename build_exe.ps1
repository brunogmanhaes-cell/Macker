<#
.SYNOPSIS
    Compila o Macker: executável local (app\Macker.exe), Instalador nativo
    Inno Setup 6 (-Installer), pacote Portátil autocontido (-Portable) ou ambos (-ReleaseAll).

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -Zip
    .\build_exe.ps1 -OneDir
    .\build_exe.ps1 -Installer
    .\build_exe.ps1 -Portable
    .\build_exe.ps1 -ReleaseAll
    .\build_exe.ps1 -Mode nuitka -Zip
#>
param(
    [ValidateSet("pyinstaller", "nuitka")]
    [string]$Mode = "pyinstaller",
    [switch]$OneFile,
    [switch]$OneDir,
    [switch]$Zip,
    [switch]$ConsolidateLegacy,
    [switch]$Installer,
    [switch]$Portable,
    [switch]$ReleaseAll,
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

if ($OneFile -and $OneDir) {
    throw "Use -OneFile ou -OneDir, não ambos."
}

if ($ReleaseAll) {
    $Installer = $true
    $Portable = $true
}

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = if ($PythonPath) { $PythonPath } else { Join-Path $ProjectRoot ".venv\Scripts\python.exe" }
$AssetsDir = Join-Path $ProjectRoot "assets"
$IconPath = Join-Path $AssetsDir "macker.ico"
$DocIconPath = Join-Path $AssetsDir "macker_doc.ico"
$SidebarBmpPath = Join-Path $AssetsDir "installer_sidebar.bmp"
$HeaderBmpPath = Join-Path $AssetsDir "installer_header.bmp"
$VersionFile = Join-Path $ProjectRoot "version_info.txt"
$PyProjectFile = Join-Path $ProjectRoot "pyproject.toml"
$InstallerScript = Join-Path $ProjectRoot "installer\macker.iss"
$LicenseFile = Join-Path $ProjectRoot "LICENSE"
$ThirdPartyNoticesFile = Join-Path $ProjectRoot "THIRD_PARTY_NOTICES.txt"

if (-not (Test-Path $Python)) {
    throw "Ambiente virtual não encontrado em $Python. Crie a .venv e instale as dependências primeiro."
}
foreach ($legalFile in @($LicenseFile, $ThirdPartyNoticesFile)) {
    if (-not (Test-Path $legalFile)) {
        throw "Arquivo legal obrigatório não encontrado: $legalFile"
    }
}

$UseOneFile = -not $OneDir
$BuildRoot = Join-Path $ProjectRoot "build"
$DistDir = Join-Path $ProjectRoot "dist"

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

    $pyProjectVer = (& $PyExe -c "import sys, tomllib, pathlib; print(tomllib.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))['project']['version'])" $PyProjectPath).Trim()
    if ($initVer -ne $pyProjectVer) {
        throw "Divergência de versão: src\macker\__init__.py='$initVer' != pyproject.toml='$pyProjectVer'."
    }

    if ($initVer -notmatch '^(\d+)\.(\d+)\.(\d+)(?:-(?:[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$') {
        throw "Formato de versão inválido: '$initVer'. Esperado SemVer X.Y.Z (com pré-release opcional -rc.N)."
    }
    $v4Part = "0"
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

function Find-InnoSetupCompiler {
    $cmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return $candidate
        }
    }
    throw "Inno Setup 6 (ISCC.exe) não encontrado. Instale com: winget install JRSoftware.InnoSetup"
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
        Get-ChildItem -Path $TargetMacrosDir -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object {
                $ln = $_.Name.ToLower()
                $ln.EndsWith(".macker.json") -or $ln.EndsWith(".macker")
            } | Select-Object -First 1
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
            Get-ChildItem -Path $srcDir -Recurse -File -ErrorAction SilentlyContinue |
                Where-Object {
                    $ln = $_.Name.ToLower()
                    $ln.EndsWith(".macker.json") -or $ln.EndsWith(".macker")
                } | ForEach-Object {
                    $relPath = $_.FullName.Substring($srcFull.Length).TrimStart('\', '/')
                    $destFile = Join-Path $TargetMacrosDir $relPath
                    $destParent = Split-Path -Parent $destFile
                    if ($destParent -and -not (Test-Path $destParent)) {
                        New-Item -ItemType Directory -Path $destParent -Force | Out-Null
                    }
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

function Write-Sha256Sidecar {
    param([string]$TargetPath)

    $fileName = Split-Path -Leaf $TargetPath
    $hash = (Get-FileHash -Path $TargetPath -Algorithm SHA256).Hash.ToLower()
    $shaPath = "$TargetPath.sha256"
    "$hash  $fileName" | Set-Content -Path $shaPath -Encoding ascii
    return $shaPath
}

function Copy-LegalFilesToStage {
    param([string]$StageDir)

    Copy-Item -Path $LicenseFile -Destination (Join-Path $StageDir "LICENSE") -Force
    Copy-Item -Path $ThirdPartyNoticesFile -Destination (Join-Path $StageDir "THIRD_PARTY_NOTICES.txt") -Force
}

function Assert-NoPersonalMacrosInStage {
    param([string]$StageDir)

    $leaked = @(
        Get-ChildItem -Path $StageDir -Recurse -File -Force -ErrorAction SilentlyContinue |
            Where-Object {
                $n = $_.Name.ToLower()
                $full = $_.FullName.ToLower()
                $n.EndsWith(".macker.json") -or
                $n.EndsWith(".macker") -or
                $n.EndsWith(".mackerpack.zip") -or
                $n -eq "config.json" -or
                $n -eq "library_meta.json" -or
                $n -eq "stats.json" -or
                $n.EndsWith(".corrupt.bak") -or
                $n.EndsWith(".log") -or
                $n -eq ".macker_initialized" -or
                ($full -match '[\\/]backups([\\/]|$)')
            }
    )
    if ($leaked.Count -gt 0) {
        $names = ($leaked | ForEach-Object { $_.FullName }) -join ", "
        throw "Detectado(s) arquivo(s) pessoal(is) no staging de release: $names"
    }
}

function New-CleanReleaseZip {
    param(
        [string]$SourceDir,
        [string]$ZipPath
    )

    Assert-NoPersonalMacrosInStage -StageDir $SourceDir
    $parent = Split-Path -Parent $ZipPath
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $SourceDir,
        $ZipPath,
        [System.IO.Compression.CompressionLevel]::Optimal,
        $false
    )
    [void](Write-Sha256Sidecar -TargetPath $ZipPath)
    $zipName = Split-Path -Leaf $ZipPath
    Write-Host "Pacote Release limpo gerado: dist\$zipName (SHA-256 salvo, sem macros pessoais)" -ForegroundColor Green
}

function Trim-QtOneDir {
    param([string]$MackerDir)

    $qtDir = Join-Path $MackerDir "_internal\PySide6"
    if (-not (Test-Path $qtDir)) {
        return
    }
    # Allowlist inviolável: Qt6Core.dll, Qt6Gui.dll, Qt6Widgets.dll, pyside6.abi3.dll,
    # shiboken6.abi3.dll, MSVC CRT, plugins/platforms/qwindows.dll,
    # plugins/imageformats/qico.dll, plugins/styles/qmodernwindowsstyle.dll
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
    $imgFmtDir = Join-Path $qtDir "plugins\imageformats"
    if (Test-Path $imgFmtDir) {
        foreach ($unusedFmt in @("qgif.dll", "qjpeg.dll", "qwebp.dll", "qtiff.dll", "qsvg.dll", "qwbmp.dll", "qtga.dll", "qicns.dll", "qpdf.dll")) {
            $f = Join-Path $imgFmtDir $unusedFmt
            if (Test-Path $f) {
                Remove-Item $f -Force -ErrorAction SilentlyContinue
            }
        }
    }
    $platDir = Join-Path $qtDir "plugins\platforms"
    if (Test-Path $platDir) {
        foreach ($unusedPlat in @("qminimal.dll", "qdirect2d.dll")) {
            $f = Join-Path $platDir $unusedPlat
            if (Test-Path $f) {
                Remove-Item $f -Force -ErrorAction SilentlyContinue
            }
        }
    }
    foreach ($unusedDll in @("opengl32sw.dll", "Qt6Pdf.dll", "Qt6Network.dll", "Qt6Svg.dll", "Qt6Qml.dll", "Qt6Quick.dll")) {
        $d = Join-Path $qtDir $unusedDll
        if (Test-Path $d) {
            Remove-Item $d -Force -ErrorAction SilentlyContinue
        }
    }
}

function Invoke-PyInstallerBuild {
    param(
        [bool]$AsOneFile,
        [string]$OutputDistDir
    )

    New-Item -ItemType Directory -Path $OutputDistDir -Force | Out-Null
    $workSubDir = if ($AsOneFile) { "pyi_onefile" } else { "pyi_onedir" }
    $pyiArgs = @(
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--noupx",
        "--name", "Macker",
        "--specpath", $BuildRoot,
        "--distpath", $OutputDistDir,
        "--workpath", (Join-Path $BuildRoot $workSubDir),
        "--icon", $IconPath,
        "--version-file", $VersionFile,
        "--add-data", "$IconPath;assets",
        "--add-data", "$DocIconPath;assets",
        "--paths", (Join-Path $ProjectRoot "src"),
        # Exclui módulos pesados do PySide6 não utilizados pelo Macker (incl. QtNetwork!)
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
        "--exclude-module", "PySide6.QtOpenGLWidgets",
        # Exclusões seguras de stdlib/dev não usados em runtime
        "--exclude-module", "tkinter",
        "--exclude-module", "unittest",
        "--exclude-module", "pydoc",
        "--exclude-module", "doctest",
        "--exclude-module", "pytest",
        "--exclude-module", "mypy",
        "--exclude-module", "ruff",
        "--exclude-module", "xmlrpc",
        "--exclude-module", "http.server"
    )
    if ($AsOneFile) {
        $pyiArgs += "--onefile"
    } else {
        $pyiArgs += "--onedir"
    }
    $pyiArgs += (Join-Path $ProjectRoot "src\macker\main.py")
    & $Python @pyiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller falhou com código $LASTEXITCODE"
    }
}

function Invoke-NuitkaBuild {
    param(
        [bool]$AsOneFile,
        [string]$OutputDistDir
    )

    New-Item -ItemType Directory -Path $OutputDistDir -Force | Out-Null
    $env:PYTHONPATH = Join-Path $ProjectRoot "src"
    $NuitkaOutDir = Join-Path $BuildRoot "nuitka_work"
    New-Item -ItemType Directory -Path $NuitkaOutDir -Force | Out-Null

    $nuitkaArgs = @(
        "-m", "nuitka",
        "--standalone",
        "--windows-console-mode=disable",
        "--enable-plugin=pyside6",
        "--include-qt-plugins=platforms,styles,imageformats",
        "--windows-icon-from-ico=$IconPath",
        "--include-data-file=$IconPath=assets/macker.ico",
        "--include-data-file=$DocIconPath=assets/macker_doc.ico",
        "--product-name=Macker",
        "--file-description=Macker - Macro Recorder & Auto Clicker",
        "--file-version=$Version4",
        "--product-version=$Version4",
        "--output-dir=$NuitkaOutDir",
        "--output-filename=Macker.exe",
        "--include-package=macker",
        "--nofollow-import-to=PySide6.QtWebEngineCore",
        "--nofollow-import-to=PySide6.QtWebEngineWidgets",
        "--nofollow-import-to=PySide6.QtWebEngineQuick",
        "--nofollow-import-to=PySide6.QtPdf",
        "--nofollow-import-to=PySide6.QtPdfWidgets",
        "--nofollow-import-to=PySide6.Qt3DCore",
        "--nofollow-import-to=PySide6.Qt3DRender",
        "--nofollow-import-to=PySide6.QtMultimedia",
        "--nofollow-import-to=PySide6.QtMultimediaWidgets",
        "--nofollow-import-to=PySide6.QtQuick",
        "--nofollow-import-to=PySide6.QtQml",
        "--nofollow-import-to=PySide6.QtCharts",
        "--nofollow-import-to=PySide6.QtSql",
        "--nofollow-import-to=PySide6.QtNetwork",
        "--nofollow-import-to=PySide6.QtSvg",
        "--nofollow-import-to=PySide6.QtOpenGL",
        "--nofollow-import-to=PySide6.QtOpenGLWidgets",
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=pydoc",
        "--nofollow-import-to=doctest",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=mypy",
        "--nofollow-import-to=ruff",
        "--nofollow-import-to=xmlrpc",
        "--nofollow-import-to=http.server"
    )
    if ($AsOneFile) {
        $nuitkaArgs += "--onefile"
    }
    $nuitkaArgs += (Join-Path $ProjectRoot "src\macker\main.py")

    & $Python @nuitkaArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Nuitka falhou com código $LASTEXITCODE"
    }

    if ($AsOneFile) {
        $built = Join-Path $NuitkaOutDir "Macker.exe"
        if (-not (Test-Path $built)) {
            throw "Executável não encontrado após Nuitka: $built"
        }
        Copy-Item -Path $built -Destination (Join-Path $OutputDistDir "Macker.exe") -Force
    } else {
        $nuitkaDist = Get-ChildItem -Path $NuitkaOutDir -Directory -Filter "*.dist" -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $nuitkaDist) {
            throw "Diretório .dist do Nuitka não encontrado em $NuitkaOutDir"
        }
        $targetDir = Join-Path $OutputDistDir "Macker"
        if (Test-Path $targetDir) {
            Remove-Item -Path $targetDir -Recurse -Force
        }
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
        foreach ($entry in (Get-ChildItem -Path $nuitkaDist.FullName -Force)) {
            Copy-Item -Path $entry.FullName -Destination $targetDir -Recurse -Force
        }
    }
}

function Invoke-AppBundleBuild {
    param(
        [string]$BuildMode,
        [bool]$AsOneFile,
        [string]$OutputDistDir
    )

    if ($BuildMode -eq "nuitka") {
        Invoke-NuitkaBuild -AsOneFile $AsOneFile -OutputDistDir $OutputDistDir
    } else {
        Invoke-PyInstallerBuild -AsOneFile $AsOneFile -OutputDistDir $OutputDistDir
    }
}

Push-Location $ProjectRoot
$MacrosBackup = $null
$ReleaseStage = $null
$InstallerStage = $null
$PortableStage = $null
$RestoreSucceeded = $false
try {
    $verInfo = Get-SynchronizedVersion -PyExe $Python -PyProjectPath $PyProjectFile -VersionInfoPath $VersionFile
    $Version = $verInfo.Version
    $Version4 = $verInfo.Version4

    $requiredAssets = @($IconPath, $DocIconPath, $SidebarBmpPath, $HeaderBmpPath)
    $missingAsset = $requiredAssets | Where-Object { -not (Test-Path $_) }
    if ($missingAsset) {
        Write-Host "Gerando assets em assets\..." -ForegroundColor Cyan
        & $Python (Join-Path $ProjectRoot "scripts\generate_assets.py")
        if ($LASTEXITCODE -ne 0) {
            throw "Falha ao gerar assets em assets\"
        }
    }

    $AppDir = Join-Path $ProjectRoot "app"
    $AppMacrosDir = Join-Path $AppDir "macros"
    $AppExe = Join-Path $AppDir "Macker.exe"
    $DistMacrosDir = Join-Path $DistDir "Macker\macros"
    $NeedLocalBackup = (-not $Installer) -or $Portable
    if ($NeedLocalBackup) {
        $TargetBackupSource = if ($Portable -or $UseOneFile) { $AppMacrosDir } else { $DistMacrosDir }
        $MacrosBackup = Backup-TargetMacros -SourceDir $TargetBackupSource -BackupParentDir $BuildRoot
    }
    if (-not $MacrosBackup) {
        $RestoreSucceeded = $true
    }

    New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null
    New-Item -ItemType Directory -Path $DistDir -Force | Out-Null

    if ($Installer -or $Portable) {
        if ($Installer) {
            $IsccPath = Find-InnoSetupCompiler
            Write-Host "Compilando bundle --onedir limpo ($Mode) para o Instalador v$Version..." -ForegroundColor Cyan
            $OneDirOut = Join-Path $BuildRoot "dist_onedir"
            if (Test-Path $OneDirOut) {
                Remove-Item -Path $OneDirOut -Recurse -Force
            }
            Invoke-AppBundleBuild -BuildMode $Mode -AsOneFile $false -OutputDistDir $OneDirOut
            $OneDirBundle = Join-Path $OneDirOut "Macker"
            if (-not (Test-Path (Join-Path $OneDirBundle "Macker.exe"))) {
                throw "Bundle --onedir não encontrado em $OneDirBundle"
            }
            Trim-QtOneDir -MackerDir $OneDirBundle

            $InstallerStage = Join-Path $BuildRoot ("_installer_stage_" + [guid]::NewGuid().ToString("N"))
            New-Item -ItemType Directory -Path $InstallerStage -Force | Out-Null
            foreach ($entry in (Get-ChildItem -Path $OneDirBundle -Force)) {
                $entryName = $entry.Name.ToLower()
                if ($entryName -eq "macros" -or $entryName -eq "backups") { continue }
                Copy-Item -Path $entry.FullName -Destination $InstallerStage -Recurse -Force
            }
            Copy-LegalFilesToStage -StageDir $InstallerStage
            Assert-NoPersonalMacrosInStage -StageDir $InstallerStage

            Write-Host "Compilando instalador Inno Setup 6: Macker-Setup-v$Version-win64.exe..." -ForegroundColor Cyan
            & $IsccPath `
                "/DRootDir=$ProjectRoot" `
                "/DAppVersion=$Version" `
                "/DSourceDir=$InstallerStage" `
                "/DAssetsDir=$AssetsDir" `
                "/DOutputDir=$DistDir" `
                $InstallerScript
            if ($LASTEXITCODE -ne 0) {
                throw "ISCC.exe falhou com código $LASTEXITCODE"
            }
            $SetupExe = Join-Path $DistDir "Macker-Setup-v$Version-win64.exe"
            if (-not (Test-Path $SetupExe)) {
                throw "Instalador não encontrado após compilação: $SetupExe"
            }
            [void](Write-Sha256Sidecar -TargetPath $SetupExe)
            Write-Host "Instalador gerado: dist\Macker-Setup-v$Version-win64.exe (SHA-256 salvo)" -ForegroundColor Green
        }

        if ($Portable) {
            Write-Host "Compilando executável --onefile ($Mode) para app\Macker.exe e pacote Portátil v$Version..." -ForegroundColor Cyan
            Invoke-AppBundleBuild -BuildMode $Mode -AsOneFile $true -OutputDistDir $DistDir
            $BuiltExe = Join-Path $DistDir "Macker.exe"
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
            [void](Invoke-MacroConsolidation `
                -TargetMacrosDir $AppMacrosDir `
                -ProjectRootDir $ProjectRoot `
                -IncludeAppDataLegacy ([bool]$ConsolidateLegacy) `
                -WriteInitMarker $true)

            $PortableStage = Join-Path $BuildRoot ("_portable_stage_" + [guid]::NewGuid().ToString("N"))
            New-Item -ItemType Directory -Path $PortableStage -Force | Out-Null
            New-Item -ItemType Directory -Path (Join-Path $PortableStage "macros") -Force | Out-Null
            Copy-Item -Path $AppExe -Destination (Join-Path $PortableStage "Macker.exe") -Force
            "portable" | Set-Content -Path (Join-Path $PortableStage "portable.flag") -Encoding ascii
            Copy-LegalFilesToStage -StageDir $PortableStage

            $PortableZip = Join-Path $DistDir "Macker-Portable-v$Version-win64.zip"
            New-CleanReleaseZip -SourceDir $PortableStage -ZipPath $PortableZip
        }
    }
    elseif ($Mode -eq "pyinstaller") {
        Write-Host "Gerando Macker.exe v$Version com PyInstaller (ícone próprio, metadados Windows, sem UPX)..." -ForegroundColor Cyan
        Invoke-PyInstallerBuild -AsOneFile $UseOneFile -OutputDistDir $DistDir

        if ($UseOneFile) {
            $BuiltExe = Join-Path $DistDir "Macker.exe"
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

            Write-Host "Build único concluído: app\Macker.exe ($consolidated macro(s) *.macker.json/*.macker consolidada(s) em app\macros\)" -ForegroundColor Green

            if ($Zip) {
                $ReleaseStage = Join-Path $BuildRoot ("_release_stage_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $ReleaseStage -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $ReleaseStage "macros") -Force | Out-Null
                Copy-Item -Path $AppExe -Destination (Join-Path $ReleaseStage "Macker.exe") -Force
                Copy-LegalFilesToStage -StageDir $ReleaseStage
                New-CleanReleaseZip -SourceDir $ReleaseStage -ZipPath (Join-Path $DistDir "Macker-v$Version-win64.zip")
            }
        } else {
            Trim-QtOneDir -MackerDir (Join-Path $DistDir "Macker")
            New-Item -ItemType Directory -Path $DistMacrosDir -Force | Out-Null
            Write-Host "Build concluída: dist\Macker\Macker.exe" -ForegroundColor Green

            if ($Zip) {
                New-CleanReleaseZip -SourceDir (Join-Path $DistDir "Macker") -ZipPath (Join-Path $DistDir "Macker-v$Version-win64.zip")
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
        $NuitkaOutDir = Join-Path $DistDir "nuitka"

        $nuitkaArgs = @(
            "-m", "nuitka",
            "--standalone",
            "--windows-console-mode=disable",
            "--enable-plugin=pyside6",
            "--include-qt-plugins=platforms,styles,imageformats",
            "--windows-icon-from-ico=$IconPath",
            "--include-data-file=$IconPath=assets/macker.ico",
            "--include-data-file=$DocIconPath=assets/macker_doc.ico",
            "--product-name=Macker",
            "--file-description=Macker - Macro Recorder & Auto Clicker",
            "--file-version=$Version4",
            "--product-version=$Version4",
            "--output-dir=dist\nuitka",
            "--output-filename=Macker.exe",
            "--include-package=macker",
            "--nofollow-import-to=PySide6.QtWebEngineCore",
            "--nofollow-import-to=PySide6.QtWebEngineWidgets",
            "--nofollow-import-to=PySide6.QtWebEngineQuick",
            "--nofollow-import-to=PySide6.QtPdf",
            "--nofollow-import-to=PySide6.QtPdfWidgets",
            "--nofollow-import-to=PySide6.Qt3DCore",
            "--nofollow-import-to=PySide6.Qt3DRender",
            "--nofollow-import-to=PySide6.QtMultimedia",
            "--nofollow-import-to=PySide6.QtMultimediaWidgets",
            "--nofollow-import-to=PySide6.QtQuick",
            "--nofollow-import-to=PySide6.QtQml",
            "--nofollow-import-to=PySide6.QtCharts",
            "--nofollow-import-to=PySide6.QtSql",
            "--nofollow-import-to=PySide6.QtNetwork",
            "--nofollow-import-to=PySide6.QtSvg",
            "--nofollow-import-to=PySide6.QtOpenGL",
            "--nofollow-import-to=PySide6.QtOpenGLWidgets",
            "--nofollow-import-to=tkinter",
            "--nofollow-import-to=unittest",
            "--nofollow-import-to=pydoc",
            "--nofollow-import-to=doctest",
            "--nofollow-import-to=pytest",
            "--nofollow-import-to=mypy",
            "--nofollow-import-to=ruff",
            "--nofollow-import-to=xmlrpc",
            "--nofollow-import-to=http.server"
        )
        if ($UseOneFile) {
            $nuitkaArgs += "--onefile"
        }
        $nuitkaArgs += (Join-Path $ProjectRoot "src\macker\main.py")

        & $Python @nuitkaArgs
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

            Write-Host "Build Nuitka concluído em app\Macker.exe ($consolidated macro(s) *.macker.json/*.macker consolidada(s) em app\macros\)" -ForegroundColor Green

            if ($Zip) {
                $ReleaseStage = Join-Path $BuildRoot ("_release_stage_" + [guid]::NewGuid().ToString("N"))
                New-Item -ItemType Directory -Path $ReleaseStage -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $ReleaseStage "macros") -Force | Out-Null
                Copy-Item -Path $AppExe -Destination (Join-Path $ReleaseStage "Macker.exe") -Force
                Copy-LegalFilesToStage -StageDir $ReleaseStage
                New-CleanReleaseZip -SourceDir $ReleaseStage -ZipPath (Join-Path $DistDir "Macker-v$Version-win64.zip")
            }
        } else {
            $NuitkaDistDir = Get-ChildItem -Path $NuitkaOutDir -Directory -Filter "*.dist" -ErrorAction SilentlyContinue | Select-Object -First 1
            if (-not $NuitkaDistDir) {
                throw "Diretório .dist do Nuitka não encontrado em $NuitkaOutDir"
            }
            $DistTarget = Join-Path $DistDir "Macker"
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
                New-CleanReleaseZip -SourceDir $DistTarget -ZipPath (Join-Path $DistDir "Macker-v$Version-win64.zip")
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
    foreach ($tmpDir in @($ReleaseStage, $InstallerStage, $PortableStage)) {
        if ($tmpDir -and (Test-Path $tmpDir)) {
            Remove-Item -Path $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    Pop-Location
}
