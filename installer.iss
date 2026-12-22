; Instalador do Configurador Gráfico do Modem (Inno Setup 6: https://jrsoftware.org/isinfo.php)
; Antes: rode gerar_executavel.bat para criar dist\ConfiguradorModem\.
; Depois: abra este arquivo no Inno Setup e clique em Compilar (ou: iscc installer.iss).
; O instalador sai em installer_output\.
#define AppName "Configurador Gráfico do Modem"
#define AppVersion "1.6.0"

[Setup]
AppId={{540C52E0-E632-45D7-B9F5-CBFBD6F54EC2}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\ConfiguradorModem
DefaultGroupName={#AppName}
OutputDir=installer_output
OutputBaseFilename=Instalador-ConfiguradorModem-{#AppVersion}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
WizardStyle=modern
UninstallDisplayIcon={app}\ConfiguradorModem.exe
; SetupIconFile=icone.ico   ; descomente quando houver um icone.ico na pasta

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\ConfiguradorModem\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\ConfiguradorModem.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\ConfiguradorModem.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: unchecked

[Run]
Filename: "{app}\ConfiguradorModem.exe"; Description: "Abrir o programa"; Flags: nowait postinstall skipifsilent
