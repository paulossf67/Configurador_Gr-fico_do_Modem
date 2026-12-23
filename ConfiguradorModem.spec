# -*- mode: python ; coding: utf-8 -*-
# Configurador Gráfico do Modem 1.11.0 — PyInstaller 6
# Conferido contra a documentação oficial:
# https://pyinstaller.org/en/v6.11.1/spec-files.html
# Com um arquivo .spec, só valem opções de build na linha de comando
# (--clean, --noconfirm, --distpath, --workpath, --log-level).
# NÃO passe --onedir/--onefile/--name/--icon junto com o .spec:
# essas opções criam um spec e são rejeitadas quando um .spec é dado.
# O modo onedir já está aqui, via COLLECT, e o nome no EXE abaixo.
# Para gerar o .exe, rode no Windows: gerar_executavel.bat
# (ou: pyinstaller --clean --noconfirm ConfiguradorModem.spec)

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('perfis', 'perfis'), ('imagens', 'imagens')],
    # tplinkrouterc6u (Archer novo) é importado dentro dos métodos do
    # driver, então o PyInstaller não o vê sozinho: vai explícito aqui,
    # com as dependências dele (requests, pycryptodome=Crypto, macaddress).
    # Os drivers de marca só entram por import dinâmico (importlib com nome
    # calculado), então o PyInstaller não os vê sozinho: vão explícitos aqui,
    # senão o .exe perde todos os drivers de marca e cai no genérico.
    # keyring também é importado sob try/except (settings_store), então
    # precisa estar aqui para o "Lembrar senha" funcionar no .exe.
    hiddenimports=['qrcode', 'tplinkrouterc6u', 'requests', 'Crypto', 'macaddress',
                   'keyring',
                   'drivers.tplink', 'drivers.tplink_new', 'drivers.dlink',
                   'drivers.technicolor', 'drivers.huawei', 'drivers.zte',
                   'drivers.nokia'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ConfiguradorModem',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # O ícone é uma string com o caminho, não uma lista: o PyInstaller
    # quer um path string aqui (uma lista quebra o build).
    icon='icone.ico',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ConfiguradorModem',
)
