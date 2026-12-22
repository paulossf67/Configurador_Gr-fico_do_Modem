@echo off
REM Gera dist\ConfiguradorModem\ConfiguradorModem.exe (PyInstaller 6, onedir).
REM Só use no Windows, com Python 3.10 ou mais novo instalado.
REM Opções conferidas em https://pyinstaller.org/en/v6.11.1/spec-files.html :
REM com um arquivo .spec, só valem opções de build (--clean, --noconfirm).
REM Não use --onedir/--onefile/--name/--icon aqui: o modo e o nome já estão no .spec.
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
echo.
echo Pronto! O executavel esta em dist\ConfiguradorModem\ConfiguradorModem.exe
echo Copie a pasta dist\ConfiguradorModem inteira para onde quiser usar.
pause
