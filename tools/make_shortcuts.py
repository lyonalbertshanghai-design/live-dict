"""Create (or remove) a "LiveDict" launcher.

    python tools/make_shortcuts.py            # create
    python tools/make_shortcuts.py --remove   # remove

Windows: shortcuts on the desktop and in the Start menu that run `pythonw.exe run.pyw --show` with the Python
that runs this script. pythonw.exe is signed by the Python Software Foundation, so Windows Smart App Control
does not block it.

macOS: ~/Applications/LiveDict.app (open it from Launchpad / Spotlight / the Dock). It starts `python3 run.pyw
--show`, so macOS asks for the Accessibility permission for "LiveDict", and autostart (tray menu) also starts
LiveDict through this app. Making the app again counts as a new app for macOS: the permission has to be given again.

Either way the launcher starts LiveDict and shows its window, or, if LiveDict is already running, just shows the
window.
"""
from __future__ import annotations

import os
import plistlib
import shutil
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
# The macOS app is an AppleScript applet: a real signed-on-this-Mac app built with tools every Mac has. It stays
# open while the dictionary runs, so that
# - macOS attributes the Accessibility permission of the Python process to "LiveDict", and
# - opening LiveDict again (Spotlight, Launchpad) reaches "on reopen", which shows the window.
MAC_APPLET = """use framework "Foundation"
use scripting additions
property dictPid : ""

on isAlive(p)
    if p is "" then return false
    try
        do shell script "kill -0 " & p
        return true
    on error
        return false
    end try
end isAlive

on startDict(flag)
    set p to do shell script "cd " & {root} & " && { nohup " & {python} & " " & {run} & flag & " >/dev/null 2>&1 & echo $!; }"
    if not isAlive(dictPid) then set dictPid to p
end startDict

on run
    set dictPid to ""
    set launchArgs to (current application's NSProcessInfo's processInfo()'s arguments()) as list
    if launchArgs contains "--background" then
        startDict("")
    else
        startDict(" --show")
    end if
end run

on reopen
    startDict(" --show")
end reopen

on idle
    if not isAlive(dictPid) then quit
    return 3
end idle
"""


def _icon(fmt: str, path: str) -> str:
    """Save the tray icon as .ico (Windows) or .icns (macOS); returns the path or "" if Qt can't write it."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from livedict.app import _make_icon
    return path if _make_icon().pixmap(512, 512).save(path, fmt) else ""


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def _applescript_quote(s: str) -> str:
    """A shell-quoted path as an AppleScript string literal."""
    return '"' + _sh_quote(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------- macOS ----------------
def make_mac_app() -> str:
    from livedict.autostart import MAC_LABEL, mac_app_path
    app = mac_app_path()
    resources = os.path.join(app, "Contents", "Resources")
    plist = os.path.join(app, "Contents", "Info.plist")
    shutil.rmtree(app, ignore_errors=True)
    os.makedirs(os.path.dirname(app), exist_ok=True)
    source = MAC_APPLET
    for name, path in (("{root}", ROOT), ("{python}", sys.executable), ("{run}", os.path.join(ROOT, "run.pyw"))):
        source = source.replace(name, _applescript_quote(path))
    subprocess.run(["osacompile", "-s", "-o", app, "-"], input=source, text=True, check=True)      # -s: stay open
    with open(plist, "rb") as f:
        info = plistlib.load(f)
    info.update({"CFBundleName": "LiveDict", "CFBundleDisplayName": "LiveDict", "CFBundleIdentifier": MAC_LABEL,
                 "CFBundleVersion": "1.0", "CFBundleShortVersionString": "1.0", "LSUIElement": True})
    if _icon("ICNS", os.path.join(resources, "LiveDict.icns")):
        info["CFBundleIconFile"] = "LiveDict"
        info.pop("CFBundleIconName", None)                  # would point to the default applet icon
        for name in ("applet.icns", "Assets.car"):
            if os.path.exists(os.path.join(resources, name)):
                os.remove(os.path.join(resources, name))
    with open(plist, "wb") as f:
        plistlib.dump(info, f)
    os.chmod(os.path.join(resources, "Scripts", "main.scpt"), 0o444)     # or the applet saves its variables into itself
    subprocess.run(["codesign", "--force", "--sign", "-", app], check=True, capture_output=True)   # sign again after the edits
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
