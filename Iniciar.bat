@echo off
REM Inicia o Configurador Grafico do Modem sem instalar nada.
REM So instala as dependencias se alguma ainda nao estiver instalada.
cd /d "%~dp0"
python --version >nul 2>&1
if errorlevel 1 (
  echo Python nao encontrado. Instale o Python 3 em python.org e marque "Add python.exe to PATH".
  pause
  exit /b 1
)
if not exist app.py (
  echo app.py nao encontrado nesta pasta.
  pause
  exit /b 1
)
REM qrcode (QR Code do Wi-Fi) e tplinkrouterc6u (Archer novo, opcional:
REM sem ela o resto funciona, so o Archer novo pede a instalacao).
python -c "import qrcode, tplinkrouterc6u" 2>nul
if errorlevel 1 (
  echo Instalando dependencias uma unica vez...
  python -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo Nao consegui instalar as dependencias. Verifique a internet e rode de novo.
    pause
    exit /b 1
  )
)
python app.py
if errorlevel 1 (
  echo O programa fechou com erro. Copie a mensagem acima e envie para analise.
  pause
)
