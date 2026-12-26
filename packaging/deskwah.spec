# PyInstaller spec for DeskWah Episode Zero (onefile, no console, LGPL-3.0 compliant).
#
# Build from the repository root:
#     uv run pyinstaller --noconfirm packaging/deskwah.spec
# Result: dist/DeskWah.exe
# Verify:
#     Start-Process -Wait -PassThru .\dist\DeskWah.exe -ArgumentList "--self-test", "report.txt"

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
PACKAGE = SRC / "deskwah"
ASSETS = PACKAGE / "assets"

VERSION = re.search(
    r'__version__ = "([^"]+)"',
    (PACKAGE / "__init__.py").read_text(encoding="utf-8"),
).group(1)
NUMBERS = tuple(int(part) for part in VERSION.split(".")) + (0,) * (4 - len(VERSION.split(".")))

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo([
            StringTable("040904B0", [
                StringStruct("FileDescription", "DeskWah (Unofficial Fan Project)"),
                StringStruct("ProductName", "DeskWah"),
                StringStruct("InternalName", "DeskWah"),
                StringStruct("OriginalFilename", "DeskWah.exe"),
                StringStruct("FileVersion", VERSION),
                StringStruct("ProductVersion", VERSION),
                StringStruct("LegalCopyright", "MIT License (see LICENSE and NOTICE.md)"),
            ])
        ]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    [str(PACKAGE / "__main__.py")],
    pathex=[str(SRC)],
    datas=[
        (str(ASSETS / "deskwah.ico"), "deskwah/assets"),
        (str(ROOT / "LICENSE"), "."),
        (str(ROOT / "NOTICE.md"), "."),
        (str(ROOT / "THIRD_PARTY_LICENSES.md"), "."),
    ],
    hiddenimports=collect_submodules("deskwah", filter=lambda name: name != "deskwah.__main__"),
    excludes=[
        "tkinter",
        "unittest",
        "pytest",
        "pytestqt",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQml",
        "PySide6.QtSql",
        "PySide6.QtOpenGL",
        "PySide6.QtOpenGLWidgets",
        "PySide6.QtSvg",
        "PySide6.QtSvgWidgets",
        "PySide6.Qt3DCore",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtGraphs",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DeskWah",
    icon=str(ASSETS / "deskwah.ico"),
    version=version_info,
    console=False,
    upx=False,
)
