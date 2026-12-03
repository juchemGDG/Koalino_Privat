# -*- mode: python ; coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(SPECPATH, ".."))
from koalino.config import APP_VERSION

from PyInstaller.utils.hooks import collect_all, collect_submodules

block_cipher = None

# mpremote/esptool werden nur per Subprozess ("App -m mpremote ...") genutzt und
# daher von der statischen Analyse NICHT gefunden. Ohne explizites Einsammeln
# fehlen sie im Bundle ("No module named mpremote"). Komplett mitnehmen.
tool_datas, tool_binaries, tool_hiddenimports = [], [], []
for _pkg in ("mpremote", "esptool", "serial", "serial.tools"):
    _d, _b, _h = collect_all(_pkg)
    tool_datas += _d
    tool_binaries += _b
    tool_hiddenimports += _h

# Pygments lädt Lexer-Module dynamisch per importlib – von PyInstallers
# statischer Analyse nicht erkennbar (Arbeitsblatt-Vorschau: worksheet_renderer.py).
tool_hiddenimports += collect_submodules("pygments.lexers")

# In PyInstaller-Specs ist __file__ nicht zuverlässig verfügbar.
cwd = os.getcwd()
if os.path.exists(os.path.join(cwd, 'release', 'launcher.py')):
    project_root = cwd
    spec_dir = os.path.join(cwd, 'release')
elif os.path.exists(os.path.join(cwd, 'launcher.py')):
    spec_dir = cwd
    project_root = os.path.abspath(os.path.join(cwd, '..'))
else:
    project_root = cwd
    spec_dir = os.path.join(cwd, 'release')

entry_script = os.path.join(spec_dir, 'launcher.py')

logo_path = os.path.join(project_root, 'koalino', 'logo.png')
datas = []
if os.path.exists(logo_path):
    datas.append((logo_path, 'koalino'))

# Offline-Assets (Blockly, StatPlot-Kopie, nitbw-Bibliotheken, Hilfe …) mitnehmen.
assets_dir = os.path.join(project_root, 'koalino', 'assets')
if os.path.isdir(assets_dir):
    datas.append((assets_dir, os.path.join('koalino', 'assets')))

# Standalone-Blockly-Firmware (boot.py, main.py, www/) mitnehmen, damit die
# Menü-Aktion „iPad-Blockly aufs Board spielen“ auch im gepackten Programm
# die Dateien findet (analog _ipad_firmware_dir()).
firmware_dir = os.path.join(project_root, 'firmware')
if os.path.isdir(firmware_dir):
    datas.append((firmware_dir, 'firmware'))

icon_file = None
if sys.platform == 'win32' and os.path.exists(logo_path):
    from PIL import Image
    ico_path = os.path.join(spec_dir, 'Koalino.ico')
    if not os.path.exists(ico_path):
        img = Image.open(logo_path).convert('RGBA')
        img.save(ico_path, format='ICO',
                 sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
    if os.path.exists(ico_path):
        icon_file = ico_path
elif sys.platform == 'darwin' and os.path.exists(logo_path):
    import subprocess, tempfile
    icns_path = os.path.join(spec_dir, 'Koalino.icns')
    if not os.path.exists(icns_path):
        iconset_dir = os.path.join(tempfile.mkdtemp(), 'Koalino.iconset')
        os.makedirs(iconset_dir)
        for size in [16, 32, 128, 256, 512]:
            subprocess.run(['sips', '-z', str(size), str(size), logo_path,
                            '--out', os.path.join(iconset_dir, f'icon_{size}x{size}.png')],
                           capture_output=True)
            double = size * 2
            subprocess.run(['sips', '-z', str(double), str(double), logo_path,
                            '--out', os.path.join(iconset_dir, f'icon_{size}x{size}@2x.png')],
                           capture_output=True)
        subprocess.run(['iconutil', '-c', 'icns', iconset_dir, '-o', icns_path], check=True)
    if os.path.exists(icns_path):
        icon_file = icns_path

a = Analysis(
    [entry_script],
    pathex=[project_root],
    binaries=tool_binaries,
    datas=datas + tool_datas,
    hiddenimports=[
        'PyQt6.QtWebEngineWidgets',
        'PyQt6.QtWebEngineCore',
        'PyQt6.Qsci',
        'PyQt6.QtPrintSupport',   # PDF-Export des Fehlerprotokolls
        'PyQt6.QtBluetooth',      # Boards über Bluetooth (ble_board, ble_dialog)
        'PyQt6.QtSerialPort',     # Port-Scan unter Windows (main_window._scan_ports_qt)
        'mpremote',
        'mpremote.main',
        'esptool',
        # truststore lädt seine Backends (_windows/_macos/_openssl) erst zur
        # Laufzeit plattformabhängig nach – statisch findet PyInstaller sie nicht.
        'truststore',
        'truststore._windows',
        'truststore._macos',
        'truststore._openssl',
    ] + tool_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 'cryptography' wird nur von espsecure (ESP-Secure-Boot-Signierung) benötigt,
    # das Koalino nicht verwendet. Ihr Rust-Binärteil (_rust.abi3.so) wird von
    # mehreren Virenscannern fälschlich als 'OSX/CrossC2' gemeldet (Fehlalarm).
    # Ausschluss entfernt die Datei und damit den Fehlalarm – ohne Funktionsverlust.
    #
    # 'pyte' und 'koalino.terminal_panel' gehören nur zum Claude-Terminal, das
    # es nur mit KOALINO_DEV_TOOLS=1 gibt (Entwickler-Werkzeug, siehe
    # release/README.md); im Release-Build wird es nicht mitgeliefert.
    excludes=['cryptography', 'espsecure', 'espefuse', 'pyte', 'koalino.terminal_panel'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Koalino',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Koalino',
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='Koalino.app',
        icon=icon_file,
        bundle_identifier='de.koalino.app',
        info_plist={
            'CFBundleName': 'Koalino',
            'CFBundleDisplayName': 'Koalino',
            'CFBundleShortVersionString': APP_VERSION,
            'CFBundleVersion': APP_VERSION,
            # Ohne diesen Text beendet macOS die App beim ersten Bluetooth-Zugriff.
            'NSBluetoothAlwaysUsageDescription':
                'Koalino verbindet sich über Bluetooth mit Controllern, um sie zu programmieren.',
        },
    )
