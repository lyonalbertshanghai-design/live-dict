"""macOS helpers built on PyObjC (only imported on macOS).

- the app runs as a menu-bar ("accessory") app: no Dock icon
- the Accessibility permission (System Settings → Privacy & Security → Accessibility) is needed to read
  selected text in other apps and to receive global key presses
"""
from __future__ import annotations

try:
    from AppKit import NSApplication, NSRunningApplication, NSWorkspace
    try:
        from ApplicationServices import (AXIsProcessTrusted, AXIsProcessTrustedWithOptions,
                                         AXUIElementCopyAttributeValue, AXUIElementCreateSystemWide,
                                         AXUIElementGetPid)
    except ImportError:                       # older PyObjC layouts
        from HIServices import (AXIsProcessTrusted, AXIsProcessTrustedWithOptions, AXUIElementCopyAttributeValue,
                                AXUIElementCreateSystemWide, AXUIElementGetPid)
    HAVE_OBJC = True
except ImportError:                           # PyObjC not installed: the app still runs, without these features
    HAVE_OBJC = False

NSApplicationActivationPolicyAccessory = 1


def make_accessory_app() -> None:
    """Menu-bar app without a Dock icon (call after QApplication is created)."""
    if HAVE_OBJC:
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)


def activate_app() -> None:
    """Bring LiveDict to the front so its search box can take keyboard input."""
    if HAVE_OBJC:
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)


def is_trusted(prompt: bool = False) -> bool:
    """Accessibility permission granted? prompt=True shows the system dialog that leads to the setting."""
    if not HAVE_OBJC:
        return False
    if prompt:
        return bool(AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True}))
    return bool(AXIsProcessTrusted())


class FrontApp:
    __slots__ = ("pid", "bundle", "name")

    def __init__(self, pid: int, bundle: str, name: str):
        self.pid, self.bundle, self.name = pid, bundle, name


def _focused_pid() -> int | None:
    """The app that has keyboard focus, asked live from the Accessibility server. NSWorkspace's
    frontmostApplication is only refreshed by the main thread's Cocoa run loop and can be stale."""
    try:
        err, app_el = AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), "AXFocusedApplication", None)
        if err != 0 or app_el is None:
            return None
        err, pid = AXUIElementGetPid(app_el, None)
        return int(pid) if err == 0 else None
    except Exception:  # noqa: BLE001
        return None


def bundle_of(pid: int) -> str:
    """Bundle id (lowercase) of a running app, "" if unknown."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if HAVE_OBJC else None
    return str(app.bundleIdentifier() or "").lower() if app is not None else ""


def frontmost_app() -> FrontApp | None:
    if not HAVE_OBJC:
        return None
    pid = _focused_pid()
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else None
    if app is None:
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None
    return FrontApp(int(app.processIdentifier()), str(app.bundleIdentifier() or "").lower(),
                    str(app.localizedName() or ""))
