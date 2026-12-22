@echo off
REM Gera o instalador dist\Instalador\ConfiguradorModem-1.11.0-Setup.exe
REM (Inno Setup 6). Passos: 1) PyInstaller com o .spec, 2) ISCC com o .iss.
REM So use no Windows, com Python 3.10 ou mais novo instalado.
REM
REM Opcoes conferidas em https://pyinstaller.org/en/v6.11.1/spec-files.html :
REM com um arquivo .spec, so valem opcoes de build (--clean, --noconfirm).
REM Nao use --onedir/--onefile/--name/--icon aqui: o modo e o nome ja estao no .spec
REM (o PyInstaller rejeita makespec options quando um .spec e dado).
cd /d "%~dp0"
python --version >nul 2>&1
if errorlevel 1 (
  echo Python nao encontrado. Instale o Python 3 em python.org e marque "Add python.exe to PATH".
  pause
  exit /b 1
)
python -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Nao consegui instalar as dependencias. Verifique a internet e rode de novo.
  pause
  exit /b 1
)
python -m pip install --disable-pip-version-check "pyinstaller>=6.0"
if errorlevel 1 (
  echo Nao consegui instalar o PyInstaller.
  pause
  exit /b 1
)
pyinstaller --clean --noconfirm ConfiguradorModem.spec
if errorlevel 1 (
  echo A geracao do executavel falhou. Copie o erro acima e envie para analise.
  pause
  exit /b 1
)
if not exist "dist\ConfiguradorModem\ConfiguradorModem.exe" (
  echo O executavel nao foi gerado em dist\ConfiguradorModem\ConfiguradorModem.exe
  pause
  exit /b 1
)
REM --- Procura o compilador do Inno Setup 6 (ISCC) ---
set "ISCC="
where ISCC.exe >nul 2>&1
if not errorlevel 1 set "ISCC=ISCC.exe"
if not defined ISCC if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo.
  echo O executavel foi gerado, mas o Inno Setup 6 nao foi encontrado.
  echo Baixe e instale em https://jrsoftware.org/isdl.php
  echo Depois rode este arquivo de novo do comeco.
  echo O executavel avulso esta em dist\ConfiguradorModem\ConfiguradorModem.exe
  pause
  exit /b 1
)
"%ISCC%" ConfiguradorModem.iss
if errorlevel 1 (
  echo A compilacao do instalador falhou. Copie o erro acima e envie para analise.
  pause
  exit /b 1
)
echo.
echo Pronto! O instalador esta em dist\Instalador\ConfiguradorModem-1.11.0-Setup.exe
echo E so dar dois cliques nele para instalar o programa.
pause
