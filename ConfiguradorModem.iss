; Configurador do Modem 1.10.0 — instalador (Inno Setup 6)
; Para gerar o instalador no Windows: gerar_instalador.bat
; (ele primeiro gera o .exe com o PyInstaller e depois compila este
; script com o ISCC, produzindo dist\Instalador\ConfiguradorModem-1.10.0-Setup.exe)
;
; Flags conferidas na documentação oficial do Inno Setup 6
; (https://documentation.help/Inno-Setup/topic_taskssection.htm):
; em [Tasks] só existem checkablealone, checkedonce, dontinheritcheck,
; exclusive, restart e unchecked. NÃO existe "checked" — nunca escreva
; "Flags: checked" aqui: foi essa flag que quebrou a compilação do
; instalador do dominó em 15/12/2026. Uma tarefa sem Flags fica
; marcada por padrão; com "Flags: unchecked" ela começa desmarcada.

#define MyAppName "Configurador do Modem"
#define MyAppVersion "1.10.0"
#define MyAppPublisher "Paulo Sérgio dos Santos Fontes"
#define MyAppExeName "ConfiguradorModem.exe"

[Setup]
; O AppId identifica o programa no Windows: com o mesmo AppId, uma
; versão nova atualiza a instalada (mesma pasta, mesma entrada em
; "Aplicativos instalados"). NUNCA mude este número.
AppId={{711A9946-54A6-47F7-804C-B643D38D799C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=Copyright (C) 2026 {#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
; Instala sem pedir administrador, na pasta do usuário
; (%LOCALAPPDATA%\Programs). O usuário pode escolher "para todos"
; na tela de instalação se quiser (OverridesAllowed=dialog).
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\Instalador
OutputBaseFilename=ConfiguradorModem-{#MyAppVersion}-Setup
SetupIconFile=icone.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=yes

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "startmenuicon"; Description: "Criar atalho no Menu Iniciar"; GroupDescription: "Atalhos:"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Tudo que o PyInstaller gerou em dist\ConfiguradorModem\
; (o .exe, as bibliotecas e a pasta "perfis").
Source: "dist\ConfiguradorModem\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LEIAME.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenuicon
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent unchecked
