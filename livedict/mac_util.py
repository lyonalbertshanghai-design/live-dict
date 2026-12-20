"""macOS helpers built on PyObjC (only imported on macOS).

- the app runs as a menu-bar ("accessory") app: no Dock icon
- the Accessibility permission (System Settings → Privacy & Security → Accessibility) is needed to read
  selected text in other apps and to receive global key presses
"""
from __future__ import annotations

try:
    from AppKit import NSApplication, NSWorkspace
    try:
        from ApplicationServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions
    except ImportError:                       # older PyObjC layouts
        from HIServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions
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


def frontmost_app() -> FrontApp | None:
    if not HAVE_OBJC:
        return None
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None
    return FrontApp(int(app.processIdentifier()), str(app.bundleIdentifier() or "").lower(),
                    str(app.localizedName() or ""))
