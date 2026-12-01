"""Render the README demo images offscreen: docs/demo.gif, docs/entry.png, docs/explain.png.

    python tools/make_demo.py

Nothing is shown on screen and the screen is never captured: Qt runs with the "offscreen" platform,
the real LiveDict widgets are rendered into images, and a mock web page is drawn next to them.
No API calls are made — the AI text below is real model output recorded earlier, put into a
temporary cache so the normal code path displays it. The GIF is written by a tiny built-in encoder
(no Pillow needed).
"""
from __future__ import annotations

import os
import struct
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
# the offscreen platform has no font database of its own on Windows: point it at the system fonts
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="livedict-demo-")      # temporary cache + history
os.environ.pop("LIVEDICT_AI_MOCK", None)
os.environ.setdefault("ANTHROPIC_API_KEY", "demo-no-network")         # only makes the AI sections render
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPolygon, QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

app = QApplication([])
app.setFont(QFont(["Segoe UI", "Microsoft YaHei UI"]))

import livedict.app as appmod  # noqa: E402
from livedict import llm  # noqa: E402
from livedict.cache import AICache  # noqa: E402
from livedict.i18n import english_name  # noqa: E402


# ---- stand-ins: no global mouse hook, no hotkeys, no tray icon, no localhost port ----
class _NoSelection(QObject):
    selected = Signal(str)
    translateText = Signal(str)
    needCopy = Signal(str)
    offerTranslate = Signal(str)
    mouseDown = Signal()

    def __init__(self, *a, **k):
        super().__init__()
        self.enabled = self.sel_button = self.button_shown = False
        self.uia_ok = False

    def request_translate(self):
        pass


class _NoHotkey(QObject):
    activated = Signal()

    def __init__(self, *a, **k):
        super().__init__()
        self.ok = True

    def unregister(self):
        pass


class _NoBridge(QObject):
    translate = Signal(str)

    def __init__(self, *a, **k):
        super().__init__()
        self.ok = False


appmod.SelectionWatcher = _NoSelection
appmod.GlobalHotkey = _NoHotkey
appmod.Bridge = _NoBridge
appmod.ensure_token = lambda *a, **k: ""
appmod.QSystemTrayIcon.show = lambda self: None

SENTENCE = "You can run multiple agents in parallel on the same codebase."
# Real claude-haiku-5-5 outputs recorded by tests/live_api_check.py
TRANSLATION = "SENSE: none\n你可以在同一个代码库上并行运行多个智能体（agent）。"
LORA = ("NAME: Low-Rank Adaptation | 低秩自适应\n"
        "WHAT: LoRA是一种参数高效的微调方法，它冻结预训练模型的原有权重，只在部分层旁边训练一对低秩矩阵（即适配器），"
        "从而用很少的可训练参数让大模型适应新任务。\n"
        "FIELD: 机器学习，尤其是大语言模型和扩散模型的微调与部署。\n"
        "EXAMPLE: 在句子“We fine-tuned the model with LoRA adapters”中，指研究人员没有重新训练整个模型，"
        "而是只训练了少量LoRA适配器参数来完成微调。")

target = "zh-Hans"
cache = AICache()
ctx_user = (f"Target language: {english_name(target)}\nText: {SENTENCE}\nTarget word: none\nSenses:\n(none)")
cache.put(AICache.make_key("context", llm.MODEL, llm.PROMPT_VERSION, ctx_user), "context", ctx_user, TRANSLATION)
ex_user = f"Answer language: {english_name(target)}\nTerm: LoRA"
cache.put(AICache.make_key("explain", llm.MODEL, llm.PROMPT_VERSION, ex_user), "explain", ex_user, LORA)

ld = appmod.LiveDict(app, appmod.DEFAULT_DB)
ld.settings = type("S", (), {"value": lambda *a, **k: k.get("defaultValue", a[2] if len(a) > 2 else None),
                             "setValue": lambda *a: None, "sync": lambda *a: None})()   # never write settings
ld.target = target
ld.popup.view.show_zh = True
ld.ai_on = True
ld.dict.wait_ready()
ld.seg._load()
OUT = os.path.join(ROOT, "docs")
os.makedirs(OUT, exist_ok=True)


def show(q):
    ld.popup.search.clearFocus()        # otherwise the search box keeps the previous text and a caret
    ld.popup.setFocus()
    ld.show_query(q)


def settle():
    for _ in range(20):
        app.processEvents()


def card_image() -> QImage:
    settle()
    ld.popup._fit()
    settle()
    return ld.popup.card.grab().toImage()


# ---- static screenshots ----
show("ephemeral")
card_image().save(os.path.join(OUT, "entry.png"))
show("LoRA")
card_image().save(os.path.join(OUT, "explain.png"))

# ---- the translation page, then partial versions for the "streaming" frames ----
ld.popup.search.clearFocus()
ld.translate_text(SENTENCE)
full_card = card_image()
ctx = next(w for w in ld.popup.view.findChildren(appmod.ContextSection))
final_text = ctx.body.text()
stream_cards = []
for frac in (0.0, 0.3, 0.6, 1.0):
    ctx.body.setText(final_text[: int(len(final_text) * frac)])
    ctx.body.setVisible(frac > 0)
    settle()
    stream_cards.append(ld.popup.card.grab().toImage())
btn_img = ld.selbtn.btn.grab().toImage()

# ---- the mock web page ----
PAGE_W, PAGE_H = 520, 300
BEFORE = "Agents can work on separate tasks at the same time. "
AFTER = " Each agent gets its own worktree, so their edits never collide."


TEXT_X, TEXT_Y, TEXT_W = 24, 64, PAGE_W - 48


def make_doc(sel_chars: int) -> QTextDocument:
    sel, rest = SENTENCE[:sel_chars], SENTENCE[sel_chars:]
    doc = QTextDocument()
    doc.setDefaultFont(QFont("Georgia", 14))
    doc.setDocumentMargin(0)
    doc.setTextWidth(TEXT_W)
    doc.setHtml(f"<div style='color:#1f2328; line-height:150%'>"
                f"{BEFORE}<span style='background:#b4d7ff'>{sel}</span>{rest}{AFTER}</div>")
    return doc


def char_point(doc: QTextDocument, pos: int) -> QPoint:
    """Page coordinates of the caret position before character `pos` (middle of its line)."""
    doc.size()                                      # forces the layout; block layouts are empty before this
    block = doc.findBlock(pos)
    layout = block.layout()
    rel = pos - block.position()
    line = layout.lineForTextPosition(rel)
    if not line.isValid():
        raise RuntimeError(f"no text line for position {pos}")
    top = doc.documentLayout().blockBoundingRect(block).top()
    x = line.cursorToX(rel)
    x = x[0] if isinstance(x, tuple) else x
    return QPoint(TEXT_X + int(x), TEXT_Y + int(top + line.y() + line.height() / 2))


def page_image(sel_chars: int) -> QImage:
    img = QImage(PAGE_W, PAGE_H, QImage.Format_ARGB32)
    img.fill(QColor("#f6f7f9"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#ffffff"))
    p.setPen(QColor("#d0d7de"))
    p.drawRoundedRect(8, 8, PAGE_W - 16, PAGE_H - 16, 10, 10)
    p.setPen(QColor("#57606a"))
    p.setFont(QFont("Segoe UI", 10))
    p.drawText(24, 36, "docs.example.com/parallel-agents")
    p.setPen(QColor("#d8dee4"))
    p.drawLine(16, 48, PAGE_W - 16, 48)
    p.translate(TEXT_X, TEXT_Y)
    make_doc(sel_chars).drawContents(p)
    p.end()
    return img


def draw_cursor(p: QPainter, x: int, y: int, ibeam: bool):
    p.setRenderHint(QPainter.Antialiasing)
    if ibeam:
        p.setPen(QColor("#111111"))
        p.drawLine(x, y - 10, x, y + 10)
        p.drawLine(x - 4, y - 10, x + 4, y - 10)
        p.drawLine(x - 4, y + 10, x + 4, y + 10)
        return
    poly = QPolygon([QPoint(x, y), QPoint(x, y + 18), QPoint(x + 5, y + 13), QPoint(x + 9, y + 21),
                     QPoint(x + 12, y + 20), QPoint(x + 8, y + 12), QPoint(x + 14, y + 12)])
    p.setBrush(QColor("#ffffff"))
    p.setPen(QColor("#111111"))
    p.drawPolygon(poly)


GAP = 24
W = PAGE_W + GAP + full_card.width()
H = max(PAGE_H, full_card.height()) + 16
BG = QColor("#eef0f3")
_doc = make_doc(0)
start = char_point(_doc, len(BEFORE))                 # caret positions on the page (page drawn at y=8)
end = char_point(_doc, len(BEFORE) + len(SENTENCE))


def caret(sel_chars: int) -> QPoint:
    return char_point(_doc, len(BEFORE) + sel_chars)


def frame(sel_chars, cursor, ibeam=True, button=False, hover=False, card=None):
    img = QImage(W, H, QImage.Format_ARGB32)
    img.fill(BG)
    p = QPainter(img)
    p.drawImage(0, 8, page_image(sel_chars))
    if button:
        bx, by = end.x() + 8, end.y() + 8 + 18
        p.drawImage(bx, by, btn_img)
        if hover:
            p.setPen(QColor(255, 255, 255, 0))
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawRoundedRect(bx, by, btn_img.width(), btn_img.height(), 13, 13)
    if card is not None:
        p.drawImage(PAGE_W + GAP, 8, card)
    draw_cursor(p, cursor.x(), cursor.y() + 8, ibeam)      # +8: page offset
    p.end()
    return img


frames = []   # (image, delay in 1/100 s)
frames.append((frame(0, start), 80))
n = len(SENTENCE)
steps = 9
for i in range(1, steps + 1):
    t = i / steps
    k = int(n * t)
    frames.append((frame(k, caret(k)), 9))
frames.append((frame(n, end), 40))
frames.append((frame(n, end, ibeam=False, button=True), 70))
over = QPoint(end.x() + 8 + 22, end.y() + 18 + 6)
frames.append((frame(n, over, ibeam=False, button=True, hover=True), 45))
for i, c in enumerate(stream_cards):
    frames.append((frame(n, over, ibeam=False, card=c), 22 if i < len(stream_cards) - 1 else 320))


# ---- minimal GIF encoder (Qt does the 256-colour quantisation, we do LZW) ----
def lzw(indices: bytes, min_size: int = 8) -> bytes:
    clear, eoi = 1 << min_size, (1 << min_size) + 1
    table = {bytes([i]): i for i in range(clear)}
    nxt, size = eoi + 1, min_size + 1
    out, bitbuf, nbits = bytearray(), 0, 0

    def emit(code):
        nonlocal bitbuf, nbits
        bitbuf |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(bitbuf & 0xFF)
            bitbuf >>= 8
            nbits -= 8

    emit(clear)
    w = b""
    for b in indices:
        wc = w + bytes([b])
        if wc in table:
            w = wc
            continue
        emit(table[w])
        if nxt < 4096:
            table[wc] = nxt
            nxt += 1
            if nxt > (1 << size) and size < 12:
                size += 1
        else:
            emit(clear)
            table = {bytes([i]): i for i in range(clear)}
            nxt, size = eoi + 1, min_size + 1
        w = bytes([b])
    if w:
        emit(table[w])
    emit(eoi)
    if nbits:
        out.append(bitbuf & 0xFF)
    return bytes(out)


def write_gif(path, frames):
    w, h = frames[0][0].width(), frames[0][0].height()
    data = bytearray(b"GIF89a" + struct.pack("<HHBBB", w, h, 0, 0, 0))
    data += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"           # loop forever
    for img, delay in frames:
        q = img.convertToFormat(QImage.Format_RGB32).convertToFormat(
            QImage.Format_Indexed8, Qt.ThresholdDither | Qt.AvoidDither)
        pal = q.colorTable()
        pal += [0] * (256 - len(pal))
        idx = bytearray()
        bpl = q.bytesPerLine()
        buf = bytes(q.constBits())
        for y in range(h):
            idx += buf[y * bpl: y * bpl + w]
        data += b"\x21\xf9\x04" + struct.pack("<BHBB", 0, delay, 0, 0)
        data += b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0x87)     # local colour table, 256 entries
        for c in pal:
            data += bytes([(c >> 16) & 255, (c >> 8) & 255, c & 255])
        data.append(8)
        comp = lzw(bytes(idx))
        for i in range(0, len(comp), 255):
            chunk = comp[i:i + 255]
            data.append(len(chunk))
            data += chunk
        data.append(0)
    data.append(0x3B)
    with open(path, "wb") as f:
        f.write(data)


write_gif(os.path.join(OUT, "demo.gif"), frames)
if os.environ.get("DEMO_FRAMES"):                   # save some frames as PNG for checking
    for i in (0, 5, 11, 12, len(frames) - 1):
        frames[i][0].save(os.path.join(os.environ["DEMO_FRAMES"], f"demo_frame_{i:02d}.png"))
for name in ("demo.gif", "entry.png", "explain.png"):
    p = os.path.join(OUT, name)
    print(f"{name:12} {os.path.getsize(p) / 1024:7.0f} KB")
