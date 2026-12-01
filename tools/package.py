"""打包：生成图标 → PyInstaller（单目录、无控制台）→ 复制词库和许可说明 → 报告体积。

用法：python tools/package.py
产物：dist/LiveDict/LiveDict.exe（双击运行），整个 dist/LiveDict 目录可以拷到别处使用。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist", "LiveDict")

# 用不到的 Qt 模块，排除以减小体积
EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuickWidgets", "PySide6.QtQuick3D", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvgWidgets", "PySide6.QtXml", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtSpatialAudio", "PySide6.QtHttpServer",
    "tkinter", "unittest", "pydoc", "matplotlib", "numpy", "PIL",
]


def make_icon(path: str) -> None:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    sys.path.insert(0, ROOT)
    from livedict.app import _make_icon
    icon = _make_icon()
    icon.pixmap(256, 256).save(path, "ICO")


def dir_size(path: str) -> int:
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)


def main() -> int:
    db = os.path.join(ROOT, "data", "dict.db")
    if not os.path.exists(db):
        print("缺少 data/dict.db，请先运行 python tools/build_dict.py")
        return 1
    os.makedirs(os.path.join(ROOT, "assets"), exist_ok=True)
    ico = os.path.join(ROOT, "assets", "icon.ico")
    make_icon(ico)

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
           "--name", "LiveDict", "--icon", ico,
           "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"),
           "--specpath", os.path.join(ROOT, "build")]
    for m in EXCLUDES:
        cmd += ["--exclude-module", m]
    # 双击取词用的 UI Automation 接口：先在本机生成 comtypes 绑定，再一起打包
    subprocess.run([sys.executable, "-c", "import comtypes.client as c; c.GetModule('UIAutomationCore.dll')"],
                   check=True)
    cmd += ["--collect-submodules", "comtypes.gen", "--hidden-import", "comtypes.gen.UIAutomationClient"]
    cmd.append(os.path.join(ROOT, "run.pyw"))
    print("运行 PyInstaller…")
    subprocess.run(cmd, check=True)

    # 删除用不到的大文件：软件 OpenGL 渲染器、PDF 和 QML/Quick（本程序只用 Widgets）
    internal = os.path.join(DIST, "_internal", "PySide6")
    for rel in ["opengl32sw.dll", "Qt6Pdf.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlModels.dll",
                "Qt6QmlMeta.dll", "Qt6QmlWorkerScript.dll", "Qt6VirtualKeyboard.dll",
                os.path.join("plugins", "imageformats", "qpdf.dll"),
                os.path.join("plugins", "platforminputcontexts", "qtvirtualkeyboardplugin.dll")]:
        p = os.path.join(internal, rel)
        if os.path.exists(p):
            os.remove(p)
            print("  已删除", rel)

    os.makedirs(os.path.join(DIST, "data"), exist_ok=True)
    shutil.copy2(db, os.path.join(DIST, "data", "dict.db"))
    for f in ("THIRD_PARTY_NOTICES.txt", "README.md"):
        shutil.copy2(os.path.join(ROOT, f), os.path.join(DIST, f))
    # 浏览器扩展（右键翻译）；token.txt 不复制，由程序启动时写入
    ext_dst = os.path.join(DIST, "browser-extension")
    tok = os.path.join(ext_dst, "token.txt")
    keep = open(tok, encoding="utf-8").read() if os.path.exists(tok) else None
    shutil.rmtree(ext_dst, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "browser-extension"), ext_dst,
                    ignore=shutil.ignore_patterns("token.txt"))
    if keep:
        open(tok, "w", encoding="utf-8").write(keep)

    total = dir_size(DIST)
    internal = dir_size(os.path.join(DIST, "_internal"))
    print(f"\n完成：{DIST}")
    print(f"  程序（_internal + exe）：{(total - os.path.getsize(os.path.join(DIST, 'data', 'dict.db'))) / 1e6:.1f} MB"
          f"（其中 _internal {internal / 1e6:.1f} MB）")
    print(f"  词库 data/dict.db：{os.path.getsize(os.path.join(DIST, 'data', 'dict.db')) / 1e6:.1f} MB")
    print(f"  合计：{total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
