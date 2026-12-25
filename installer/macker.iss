; Script Inno Setup 6 para o instalador nativo Windows do Macker v3.4.3

#ifndef RootDir
  #define RootDir ".."
#endif
#ifndef AppVersion
  #define AppVersion "3.4.3"
#endif
#ifndef SourceDir
  #define SourceDir "..\build\installer_stage"
#endif
#ifndef AssetsDir
  #define AssetsDir "..\assets"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
; Note: Inno Setup escapes '{' as '{{' (not '}'), evaluating this AppId to
; {8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1 in the Registry. Kept unchanged
; to preserve in-place upgrades for v3.0.0-v3.4.2 installations.
AppId={{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}
AppName=Macker
AppVersion={#AppVersion}
AppVerName=Macker {#AppVersion}
AppPublisher=Macker
AppPublisherURL=https://github.com/brunogmanhaes-cell/Macker
DefaultDirName={autopf}\Macker
DefaultGroupName=Macker
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\MackerSingleInstanceMutex
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupIconFile={#AssetsDir}\macker.ico
UninstallDisplayIcon={app}\Macker.exe
UninstallDisplayName=Macker {#AppVersion}
WizardImageFile={#AssetsDir}\installer_sidebar.bmp
WizardSmallImageFile={#AssetsDir}\installer_header.bmp
LicenseFile={#RootDir}\LICENSE
OutputDir={#OutputDir}
OutputBaseFilename=Macker-Setup-v{#AppVersion}-win64

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"; InfoBeforeFile: "NOTICE_PTBR.txt"
Name: "english"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "NOTICE_ENUS.txt"

[CustomMessages]
brazilianportuguese.TaskDesktopIcon=Criar atalho na Área de Trabalho
brazilianportuguese.GroupAdditionalIcons=Atalhos adicionais:
brazilianportuguese.TaskAssocMacker=Associar arquivos de macro (.macker) ao Macker (abrir com duplo clique)
brazilianportuguese.GroupWindowsIntegration=Integração com o Windows:
brazilianportuguese.TaskContextJson=Adicionar 'Abrir com Macker' ao menu de contexto de arquivos .json (sem alterar seu editor padrão)
brazilianportuguese.IconUninstall=Desinstalar Macker
brazilianportuguese.MacroFileType=Macro do Macker
brazilianportuguese.ContextOpenWithMacker=Abrir com Macker
brazilianportuguese.RunLaunchMacker=Executar o Macker agora
brazilianportuguese.UninstallPurgePrompt=Deseja remover também suas macros, configurações e logs pessoais salvos em:%n%1%n%nEscolha "Não" (recomendado) para manter seus arquivos em futuras reinstalações.
brazilianportuguese.UninstallAdminNote=Observação: no modo para todos os usuários, apenas os dados do perfil atual (%APPDATA%) são verificados.
english.TaskDesktopIcon=Create a desktop shortcut
english.GroupAdditionalIcons=Additional shortcuts:
english.TaskAssocMacker=Associate macro files (.macker) with Macker (open on double-click)
english.GroupWindowsIntegration=Windows integration:
english.TaskContextJson=Add 'Open with Macker' to the .json context menu (without changing your default editor)
english.IconUninstall=Uninstall Macker
english.MacroFileType=Macker Macro
english.ContextOpenWithMacker=Open with Macker
english.RunLaunchMacker=Launch Macker now
english.UninstallPurgePrompt=Do you also want to remove your personal macros, settings, and logs saved in:%n%1%n%nChoose "No" (recommended) to keep your files for future reinstalls.
english.UninstallAdminNote=Note: in all-users mode, only the current user profile data (%APPDATA%) is checked.

[Tasks]
Name: "desktopicon"; Description: "{cm:TaskDesktopIcon}"; GroupDescription: "{cm:GroupAdditionalIcons}"; Flags: checkedonce
Name: "assoc_macker"; Description: "{cm:TaskAssocMacker}"; GroupDescription: "{cm:GroupWindowsIntegration}"; Flags: checkedonce
Name: "context_json"; Description: "{cm:TaskContextJson}"; GroupDescription: "{cm:GroupWindowsIntegration}"; Flags: checkedonce

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#AssetsDir}\macker_doc.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "{#RootDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#RootDir}\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Macker\Macker"; Filename: "{app}\Macker.exe"; Comment: "Macker — Macro Recorder & Auto Clicker"
Name: "{autoprograms}\Macker\{cm:IconUninstall}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Macker"; Filename: "{app}\Macker.exe"; Tasks: desktopicon; Comment: "Macker — Macro Recorder & Auto Clicker"

[Registry]
; Associação nativa dedicada para arquivos .macker (respeita HKCU/HKLM via Root: HKA)
Root: HKA; Subkey: "Software\Classes\.macker"; ValueType: string; ValueName: ""; ValueData: "Macker.MacroFile"; Flags: uninsdeletevalue; Tasks: assoc_macker
Root: HKA; Subkey: "Software\Classes\Macker.MacroFile"; ValueType: string; ValueName: ""; ValueData: "{cm:MacroFileType}"; Flags: uninsdeletekey; Tasks: assoc_macker
Root: HKA; Subkey: "Software\Classes\Macker.MacroFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\macker_doc.ico,0"; Tasks: assoc_macker
Root: HKA; Subkey: "Software\Classes\Macker.MacroFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Macker.exe"" ""%1"""; Tasks: assoc_macker

; Menu de contexto não-intrusivo para .json / .macker.json legados (JAMAIS altera o handler padrão de .json)
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.json\shell\OpenWithMacker"; ValueType: string; ValueName: ""; ValueData: "{cm:ContextOpenWithMacker}"; Flags: uninsdeletekey; Tasks: context_json
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.json\shell\OpenWithMacker"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\Macker.exe,0"; Tasks: context_json
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.json\shell\OpenWithMacker\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Macker.exe"" ""%1"""; Tasks: context_json

[Run]
Filename: "{app}\Macker.exe"; Description: "{cm:RunLaunchMacker}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\installed.manifest"

[Code]
function HasCommandLineParam(const ParamName: string): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
  begin
    if CompareText(ParamStr(I), ParamName) = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

procedure WriteInstalledManifest();
var
  ManifestPath: string;
  ScopeName: string;
  Payload: string;
begin
  if IsAdminInstallMode() then
    ScopeName := 'admin'
  else
    ScopeName := 'user';

  ManifestPath := ExpandConstant('{app}\installed.manifest');
  Payload := '{' + #13#10 +
             '  "version": "{#AppVersion}",' + #13#10 +
             '  "mode": "installed",' + #13#10 +
             '  "scope": "' + ScopeName + '"' + #13#10 +
             '}' + #13#10;
  SaveStringToFile(ManifestPath, Payload, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    WriteInstalledManifest();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ManifestPath: string;
  UserDataDir: string;
  ShouldPurge: Boolean;
  PromptText: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    ManifestPath := ExpandConstant('{app}\installed.manifest');
    if FileExists(ManifestPath) then
      DeleteFile(ManifestPath);
    RemoveDir(ExpandConstant('{app}'));

    UserDataDir := ExpandConstant('{userappdata}\Macker');
    if DirExists(UserDataDir) then
    begin
      ShouldPurge := False;
      if UninstallSilent() then
      begin
        ShouldPurge := HasCommandLineParam('/PURGEDATA');
      end
      else
      begin
        PromptText := FmtMessage(CustomMessage('UninstallPurgePrompt'), [UserDataDir]);
        if IsAdminInstallMode() then
          PromptText := PromptText + #13#10 + #13#10 + CustomMessage('UninstallAdminNote');
        ShouldPurge := MsgBox(
          PromptText,
          mbConfirmation,
          MB_YESNO or MB_DEFBUTTON2
        ) = IDYES;
      end;

      if ShouldPurge then
        DelTree(UserDataDir, True, True, True);
    end;
  end;
end;
