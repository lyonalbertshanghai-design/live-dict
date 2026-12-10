"""Create (or remove) "LiveDict" shortcuts on the desktop and in the Start menu.

    python tools/make_shortcuts.py            # create
    python tools/make_shortcuts.py --remove   # remove

The shortcut runs `pythonw.exe run.pyw --show` with the Python that runs this script: it starts LiveDict and
shows its window, or, if LiveDict is already running, just shows the window. pythonw.exe is signed by the
Python Software Foundation, so Windows Smart App Control does not block it.
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PS_CREATE = r"""
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  $lnk = $ws.CreateShortcut((Join-Path $dir 'LiveDict.lnk'))
  $lnk.TargetPath = $env:LD_TARGET
  $lnk.Arguments = $env:LD_ARGS
  $lnk.WorkingDirectory = $env:LD_DIR
  $lnk.IconLocation = $env:LD_ICON
  $lnk.Description = 'LiveDict - pop-up dictionary (double-click any English word)'
  $lnk.Save()
  Write-Output (Join-Path $dir 'LiveDict.lnk')
}
"""
PS_REMOVE = r"""
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  $p = Join-Path $dir 'LiveDict.lnk'
  if (Test-Path $p) { Remove-Item $p; Write-Output "removed $p" }
}
"""


def make_icon() -> str:
    """Save the tray icon as an .ico file in %APPDATA%\\LiveDict (stable location for the shortcut)."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from livedict.app import _make_icon
    from livedict.cache import default_dir
    path = os.path.join(default_dir(), "livedict.ico")
    _make_icon().pixmap(256, 256).save(path, "ICO")
    return path


def main() -> int:
    if "--remove" in sys.argv:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", PS_REMOVE], capture_output=True, text=True)
        print(out.stdout.strip() or "no shortcuts found")
        return out.returncode
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    env = dict(os.environ, LD_TARGET=pythonw, LD_ARGS=f'"{os.path.join(ROOT, "run.pyw")}" --show',
               LD_DIR=ROOT, LD_ICON=make_icon())
    out = subprocess.run(["powershell", "-NoProfile", "-Command", PS_CREATE], capture_output=True, text=True, env=env)
    if out.returncode:
        print(out.stderr.strip())
        return out.returncode
    for line in out.stdout.splitlines():
        if line.strip():
            print("created", line.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
