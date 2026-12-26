# Third-Party Licenses

Binary distributions of **DeskWah** (built with PyInstaller in `onefile` mode)
bundle the following third-party components:

## Qt for Python (PySide6) and Qt 6

- **License**: GNU Lesser General Public License v3.0 (LGPL-3.0)
- **Website**: https://www.qt.io/ / https://doc.qt.io/qtforpython-6/
- **Compliance note**:
  - DeskWah is distributed under the MIT License with complete source code and
    PyInstaller build scripts (`pyproject.toml`, `uv.lock`, and
    `packaging/deskwah.spec`), allowing end users to replace or modify the
    bundled LGPL-3.0 PySide6 / Qt libraries and rebuild `DeskWah.exe` from
    source (`uv run pyinstaller --noconfirm packaging/deskwah.spec`) in
    accordance with LGPL-3.0.
  - Full LGPL-3.0 license text: https://www.gnu.org/licenses/lgpl-3.0.html
  - Qt source code is available from the Qt Project:
    https://download.qt.io/official_releases/qt/

## CPython

- **License**: Python Software Foundation License Version 2 (PSF-2.0)
- **Website**: https://www.python.org/
- **License text**: https://docs.python.org/3/license.html

## PyInstaller Bootloader

- **License**: GPL-2.0-or-later with Bootloader Exception (allowing bundling of
  applications under other licenses)
- **Website**: https://pyinstaller.org/
