# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [
    ('AI_Ops_Client_v1.0.py', '.'),
    ('cleaner.py', '.'),
    ('assets/app.ico', 'assets'),
    ('assets/logo.png', 'assets'),
    ('webui/index.html', 'webui'),
    ('webui/style.css', 'webui'),
    ('webui/app.js', 'webui'),
    ('webui/logo.png', 'webui'),
]
binaries = []
hiddenimports = [
    'runtime_env',
    'local_vault',
    'client_file_log',
    'server_assets_api',
    'cryptography',
    'ui_i18n',
    'windnd',
    'paramiko',
    'playwright.sync_api',
    'websocket',
    'webview',
]
tmp_ret = collect_all('fastmcp')
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += tmp_ret[2]

a = Analysis(
    ['AI_Ops_Web_Client.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='AI_Ops_Web_v2.2',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/app.ico',
)
