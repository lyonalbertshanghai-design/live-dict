"""Create (or remove) a "LiveDict" launcher.

    python tools/make_shortcuts.py            # create
    python tools/make_shortcuts.py --remove   # remove

Windows: shortcuts on the desktop and in the Start menu that run `pythonw.exe run.pyw --show` with the Python
that runs this script. pythonw.exe is signed by the Python Software Foundation, so Windows Smart App Control
does not block it.

macOS: ~/Applications/LiveDict.app (open it from Launchpad / Spotlight / the Dock). It runs `python3 run.pyw
--show` as a child process, so macOS asks for the Accessibility permission for "LiveDict" once, and autostart
(tray menu) also starts LiveDict through this app.

Either way the launcher starts LiveDict and shows its window, or, if LiveDict is already running, just shows the
window.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import stat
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
MAC_SCRIPT = """#!/bin/sh
# LiveDict launcher, made by tools/make_shortcuts.py.
# Python runs as a child of this app (not exec), so macOS attributes the Accessibility permission to LiveDict.
cd {root} || exit 1
if [ "$1" = "--background" ]; then
  {python} {run}            # autostart at login: stay quietly in the menu bar
else
  {python} {run} --show     # opened by the user: show the dictionary window
fi
"""


def _icon(fmt: str, path: str) -> str:
    """Save the tray icon as .ico (Windows) or .icns (macOS); returns the path or "" if Qt can't write it."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from livedict.app import _make_icon
    return path if _make_icon().pixmap(512, 512).save(path, fmt) else ""


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


# ---------------- macOS ----------------
def make_mac_app() -> str:
    from livedict.autostart import mac_app_path
    app = mac_app_path()
    contents = os.path.join(app, "Contents")
    shutil.rmtree(app, ignore_errors=True)
    os.makedirs(os.path.join(contents, "MacOS"))
    os.makedirs(os.path.join(contents, "Resources"))
    exe = os.path.join(contents, "MacOS", "LiveDict")
    with open(exe, "w", encoding="utf-8") as f:
        f.write(MAC_SCRIPT.format(root=_sh_quote(ROOT), python=_sh_quote(sys.executable),
                                  run=_sh_quote(os.path.join(ROOT, "run.pyw"))))
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    info = {"CFBundleName": "LiveDict", "CFBundleDisplayName": "LiveDict", "CFBundleIdentifier": "com.github.livedict",
            "CFBundleExecutable": "LiveDict", "CFBundlePackageType": "APPL", "CFBundleVersion": "1.0",
            "CFBundleShortVersionString": "1.0", "LSUIElement": True, "NSHighResolutionCapable": True}
    if _icon("ICNS", os.path.join(contents, "Resources", "LiveDict.icns")):
        info["CFBundleIconFile"] = "LiveDict"
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump(info, f)
    return app


# ---------------- Windows ----------------
def make_windows_shortcuts() -> list[str]:
    from livedict.cache import default_dir
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    icon = _icon("ICO", os.path.join(default_dir(), "livedict.ico"))
    env = dict(os.environ, LD_TARGET=pythonw, LD_ARGS=f'"{os.path.join(ROOT, "run.pyw")}" --show',
               LD_DIR=ROOT, LD_ICON=icon)
    out = subprocess.run(["powershell", "-NoProfile", "-Command", PS_CREATE], capture_output=True, text=True, env=env)
    if out.returncode:
        raise RuntimeError(out.stderr.strip())
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def main() -> int:
    remove = "--remove" in sys.argv
    if sys.platform == "darwin":
        from livedict.autostart import mac_app_path
        if remove:
            shutil.rmtree(mac_app_path(), ignore_errors=True)
            print("removed", mac_app_path())
        else:
            print("created", make_mac_app())
            print("Open it once from ~/Applications (or Spotlight: LiveDict) and allow it in System Settings →"
                  " Privacy & Security → Accessibility.")
        return 0
    if remove:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", PS_REMOVE], capture_output=True, text=True)
        print(out.stdout.strip() or "no shortcuts found")
        return out.returncode
    for path in make_windows_shortcuts():
        print("created", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
