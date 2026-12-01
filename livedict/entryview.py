"""把一个词条渲染成原生 Qt 控件：词头、音标、标签、词形、按词性分组的义项、搭配、同义反义、双语例句。"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from .flowlayout import FlowBox
from .theme import ICON_SPEAK, MONO, pos_colors

SENSES_SHOWN = 4      # 每个词性默认显示的义项数，其余点“更多”展开
DOMAIN = {"计": "计算机", "医": "医学", "经": "经济", "法": "法律", "化": "化学", "电": "电学",
          "物": "物理", "数": "数学", "机": "机械", "建": "建筑", "地": "地理", "生": "生物",
          "农": "农业", "军": "军事", "体": "体育", "天": "天文", "化工": "化工", "网络": "网络",
          "测": "测绘", "矿": "矿业", "船": "船舶", "航": "航空", "海": "海洋", "动": "动物",
          "植": "植物", "地质": "地质", "气": "气象", "心": "心理", "语": "语言", "统": "统计"}
SENSE_TAGS = {"computing": "计算机", "mathematics": "数学", "physics": "物理", "chemistry": "化学",
              "biology": "生物", "medicine": "医学", "law": "法律", "economics": "经济",
              "finance": "金融", "statistics": "统计", "linguistics": "语言学", "grammar": "语法",
              "programming": "编程", "software": "软件", "networking": "网络", "music": "音乐",
              "sports": "体育", "military": "军事", "business": "商务", "engineering": "工程",
              "electrical-engineering": "电气工程", "electronics": "电子", "telecommunications": "通信",
              "informal": "非正式", "formal": "正式", "slang": "俚语", "colloquial": "口语",
              "figuratively": "比喻", "derogatory": "贬义", "humorous": "幽默", "dated": "较旧",
              "transitive": "及物", "intransitive": "不及物", "US": "美式", "UK": "英式",
              "British": "英式", "ergative": "作格", "idiomatic": "习语", "literary": "文学"}
SENSE_TAGS_SKIP = {"form-of", "alt-of", "not-comparable", "comparable", "countable", "uncountable",
                   "usually", "plural", "singular", "in-plural", "no-plural", "also", "often",
                   "sciences", "human-sciences", "natural-sciences", "applied-sciences",
                   "formal-sciences", "social-sciences", "lifestyle", "communications"}


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def ecdict_phonetic(p: str) -> str:
    # ECDICT 的老式音标：'leitnsi → /ˈleitnsi/，ә → ə
    return "/" + p.replace("'", "ˈ").replace(",", "ˌ").replace("ә", "ə") + "/"


class EntryView(QWidget):
    wordClicked = Signal(str)
    speak = Signal(str, str)        # 文本, "uk" / "us"
    contentChanged = Signal()       # 展开义项等导致高度变化

    def __init__(self, theme: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("entry")
        self.t = theme
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 4, 0)
        self.lay.setSpacing(6)
        self.tts_ok = True
        self.uk_voice = False
        self._senses: dict[str, QLabel] = {}      # "n.2" → 义项控件，用于语境高亮
        self._expanders: dict[str, object] = {}   # 词性 → 展开“更多义项”的函数

    def add(self, w):
        self.lay.addWidget(w)
        return w

    def add_hr(self):
        self._hr()

    def note(self, text: str):
        """一行灰色提示文字（不加入布局，由调用方放置）。"""
        return self._label(text, "muted")

    def highlight_sense(self, code: str) -> bool:
        code = code.strip()
        if code not in self._senses:
            pos = re.match(r"^([a-z]+\.)", code)
            if pos and pos.group(1) in self._expanders:
                self._expanders.pop(pos.group(1))()
        lb = self._senses.get(code)
        if lb is None:
            return False
        lb.setStyleSheet(f"background:{self.t['match_bg']}; border-radius:6px; padding:2px 4px;")
        lb.setToolTip("语境中的意思")
        return True

    def sense_list(self, entry: dict, per_pos: int = 30) -> list[str]:
        """给 AI 的义项列表：编号与界面一致（n.1、v.2 …）。"""
        out = []
        for pos, senses in entry.get("groups", []):
            for i, s in enumerate(senses[:per_pos], 1):
                zh = "；".join(s.get("zh", []))
                out.append(f"{pos}{i} {s['en'][:90]}" + (f"（{zh}）" if zh else ""))
        if not out:   # 只有中文释义的词条
            for p, _, txt in entry.get("zh", []):
                if p and txt:
                    out.append(f"{p}1 {txt[:80]}")
        return out

    # ---------- 基础 ----------
    def clear(self):
        self._senses.clear()
        self._expanders.clear()
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                self._drop(w)
            elif it.layout() is not None:
                self._clear_layout(it.layout())
                it.layout().setParent(None)

    def _clear_layout(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                self._drop(it.widget())
            elif it.layout():
                self._clear_layout(it.layout())

    @staticmethod
    def _drop(w):
        # 先脱离父控件，避免旧控件在延迟删除前还参与 realize()/绘制
        w.hide()
        w.setParent(None)
        w.deleteLater()

    def realize(self):
        """新加入的子控件由 Qt 异步显示；在计算高度前同步显示它们。"""
        for w in self.findChildren(QWidget):
            # 只显示“还没被显示过”的控件；主动 hide() 过的（如折叠内容）保持隐藏
            if w.isHidden() and not w.testAttribute(Qt.WA_WState_ExplicitShowHide):
                w.show()
        self.lay.invalidate()
        self.lay.activate()

    def _label(self, text, name=None, rich=False, wrap=True, sel=True):
        lb = QLabel(text)
        if name:
            lb.setObjectName(name)
        lb.setTextFormat(Qt.RichText if rich else Qt.PlainText)
        lb.setWordWrap(wrap)
        if sel:
            lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return lb

    def _hr(self):
        f = QFrame()
        f.setObjectName("hr")
        self.lay.addWidget(f)

    def _section(self, title):
        self.lay.addWidget(self._label(title, "section", sel=False))

    def _chip(self, text, word, kind="chip", tip=None):
        b = QPushButton(text)
        b.setObjectName(kind)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip or f"查询 {word}")
        b.clicked.connect(lambda: self.wordClicked.emit(word))
        return b

    def _flow(self, widgets):
        box = FlowBox(5, 5)
        for w in widgets:
            box.flow.addWidget(w)
        self.lay.addWidget(box)
        return box

    # ---------- 状态页 ----------
    def show_message(self, title: str, msg: str, kind: str = "muted"):
        self.clear()
        if title:
            self.lay.addWidget(self._label(title, "head"))
        self.lay.addWidget(self._label(msg, "error" if kind == "error" else "muted"))

    def show_not_found(self, query: str, suggestions: list[str], hint: str = "", clear: bool = True):
        if clear:
            self.clear()
        self.lay.addWidget(self._label(query, "head"))
        self.lay.addWidget(self._label("词库未收录", "muted", sel=False))
        if suggestions:
            self._section("你是不是要找")
            self._flow([self._chip(s, s) for s in suggestions])
        if hint:
            self.lay.addWidget(self._label(hint, "muted"))

    def add_sentence_words(self, sentence: str, words: list[str], current: str, full: bool = False,
                           between=None):
        """句子模式：在词条上方显示原句和句中生词。full=True 显示完整原文；between 放在原文和生词之间。"""
        t = self.t
        s = esc(sentence if full or len(sentence) <= 160 else sentence[:157] + "…")
        if current:
            s = re.sub(rf"(?i)\b({re.escape(esc(current))})\b",
                       rf"<span style='color:{t['accent']}'>\1</span>", s, count=1)
        row = QHBoxLayout()
        row.setSpacing(6)
        sp = self._speak_btn(sentence, "us")
        sp.setToolTip("朗读原文（系统英文语音）" if self.tts_ok else sp.toolTip())
        row.addWidget(sp, 0, Qt.AlignTop)
        row.addWidget(self._label(f"<span style='color:{t['text2']}'>{s}</span>", rich=True), 1)
        self.lay.addLayout(row)
        if between is not None:
            self.lay.addWidget(between)
        chips = []
        for w in words:
            c = self._chip(w, w, "chip")
            if w == current:
                c.setStyleSheet(f"border-color:{t['accent']}; color:{t['accent']};")
            chips.append(c)
        if chips:
            self._section("句中生词")
            self._flow(chips)

    # ---------- 词条 ----------
    def show_entry(self, res, clear=True):
        if clear:
            self.clear()
        e = res.entry
        t = self.t

        # 词头
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self._label(e["w"], "head", wrap=False))
        note = None
        if res.via:
            note = self._label(f"← 还原自 {res.via}", "muted", sel=False, wrap=False)
        elif res.weak:
            note = self._label("大小写不一致，可能不是你要找的", "muted", sel=False, wrap=False)
        if note:
            head.addWidget(note, 0, Qt.AlignBottom)
        head.addStretch(1)
        self.lay.addLayout(head)
        if res.also:
            b = QPushButton(f"也是 {res.also} 的变形 →")
            b.setObjectName("link")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda: self.wordClicked.emit(res.also))
            self.lay.addWidget(b, 0, Qt.AlignLeft)
        if res.suggestions:
            row = [self._label("你是不是要找", "muted", sel=False, wrap=False)]
            row += [self._chip(s, s) for s in res.suggestions]
            self._flow(row)

        # 音标与发音
        ph = e.get("ph", {})
        prow = QHBoxLayout()
        prow.setSpacing(4)
        shown = False
        for key, label in (("uk", "英"), ("us", "美")):
            if ph.get(key):
                prow.addWidget(self._label(f"{label} {ph[key]}", "mono", wrap=False))
                prow.addWidget(self._speak_btn(e["w"], key, e.get("au")))
                prow.addSpacing(10)
                shown = True
        if not shown and ph.get("x"):
            prow.addWidget(self._label(ecdict_phonetic(ph["x"]), "mono", wrap=False))
            prow.addWidget(self._speak_btn(e["w"], "us", e.get("au")))
            shown = True
        if not shown:
            prow.addWidget(self._speak_btn(e["w"], "us", e.get("au")))
        prow.addStretch(1)
        self.lay.addLayout(prow)

        # 考试与词频标签
        tags = [self._tag(x) for x in e.get("tags", [])]
        if e.get("oxford"):
            tags.append(self._tag("牛津3000"))
        if e.get("collins"):
            tags.append(self._tag("柯林斯 " + "★" * e["collins"], neutral=True))
        if e.get("frq"):
            tags.append(self._tag(f"COCA #{e['frq']:,}", neutral=True))
        elif e.get("bnc"):
            tags.append(self._tag(f"BNC #{e['bnc']:,}", neutral=True))
        if tags:
            self._flow(tags)

        # 词形变化
        forms = [(k, v) for k, v in e.get("forms", []) if v and v.lower() != e["w"].lower()]
        if forms:
            parts = " · ".join(f"{esc(k)} <span style='color:{t['text2']}'>{esc(v)}</span>" for k, v in forms)
            self.lay.addWidget(self._label(f"<span style='color:{t['muted']}'>{parts}</span>", rich=True))

        self._hr()

        # 按词性分组的义项
        zh = e.get("zh", [])
        any_group = False
        for pos, senses in e.get("groups", []):
            lines = [(orig, txt) for p, orig, txt in zh if p == pos and txt]
            if not senses and not lines:
                continue
            any_group = True
            self._pos_group(pos, lines, senses)
        # 没有词性的中文释义：领域释义（[计] 等）和其他
        domain = [(orig, txt) for p, orig, txt in zh if not p and txt]
        if domain:
            box = QVBoxLayout()
            box.setSpacing(2)
            for orig, txt in sorted(domain, key=lambda x: x[0] == "网络"):
                name = DOMAIN.get(orig, orig) if orig else ""
                color = t["muted"] if orig == "网络" else t["text"]
                tag = (f"<span style='color:{t['accent']}; font-size:11px'>{esc(name)}</span>&nbsp; "
                       if name else "")
                box.addWidget(self._label(f"{tag}<span style='color:{color}'>{esc(txt)}</span>", rich=True))
            self.lay.addLayout(box)
            any_group = True
        if not any_group and e.get("en_def"):
            self.lay.addWidget(self._label(e["en_def"], "muted"))

        # 搭配与短语
        if e.get("phr"):
            self._section("搭配与短语")
            self._flow([self._chip(f"{p}  {z}" if z else p, p) for p, z in e["phr"]])
        # 同义、反义
        if e.get("syn") or e.get("ant"):
            self._section("同义 · 反义")
            self._flow([self._chip(s, s, "syn", f"同义词，查询 {s}") for s in e.get("syn", [])] +
                       [self._chip(s, s, "ant", f"反义词，查询 {s}") for s in e.get("ant", [])])
        # 双语例句
        if e.get("sent"):
            self._section("双语例句")
            for en, zh_s in e["sent"]:
                hl = re.sub(rf"(?i)\b({re.escape(esc(e['w']))}\w*)",
                            rf"<span style='color:{t['accent']}'>\1</span>", esc(en))
                self.lay.addWidget(self._label(
                    f"<span style='color:{t['text2']}'>{hl}</span><br>"
                    f"<span style='color:{t['muted']}'>{esc(zh_s)}</span>", rich=True))

    def _tag(self, text, neutral=False):
        lb = QLabel(text)
        lb.setObjectName("ntag" if neutral else "tag")
        return lb

    def _speak_btn(self, word, accent, audio=None):
        b = QPushButton(ICON_SPEAK)
        b.setObjectName("speak")
        b.setCursor(Qt.PointingHandCursor)
        name = "英式" if accent == "uk" else "美式"
        if (audio or {}).get(accent):
            tip = f"{name}真人发音（Wiktionary 录音，首次播放需联网，之后离线可用）"
        elif not self.tts_ok:
            tip = "未安装英文语音：设置 → 时间和语言 → 语音 → 添加语音 → English (United States)"
        elif accent == "uk" and not self.uk_voice:
            tip = "没有英式录音和英式语音，用美式语音朗读"
        else:
            tip = f"{name}发音（系统语音）"
        b.setToolTip(tip)
        b.clicked.connect(lambda: self.speak.emit(word, accent))
        return b

    def _pos_group(self, pos, zh_lines, senses):
        t = self.t
        bg, fg = pos_colors(t, pos)
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        tag = QLabel(pos)
        tag.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:4px; padding:0 6px;"
                          f"font-family:{MONO}; font-size:11px;")
        hdr.addWidget(tag, 0, Qt.AlignTop)
        if zh_lines:
            txt = "<br>".join(
                (f"<span style='color:{t['muted']}; font-size:11px'>{esc(o)}</span> " if o not in ("n.", "a.", "ad.", "") and len(zh_lines) > 1 else "")
                + esc(x) for o, x in zh_lines)
            lb = self._label(txt, "zh", rich=True)
            hdr.addWidget(lb, 1)
        else:
            hdr.addStretch(1)
        self.lay.addLayout(hdr)

        grid_box = QWidget()
        grid = QGridLayout(grid_box)
        grid.setContentsMargins(0, 2, 0, 4)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnMinimumWidth(0, 16)
        grid.setColumnStretch(1, 1)
        self.lay.addWidget(grid_box)

        def add_rows(items, start):
            for i, s in enumerate(items, start):
                num = self._label(str(i), "num", wrap=False, sel=False)
                grid.addWidget(num, i, 0, Qt.AlignTop | Qt.AlignRight)
                lb = self._label(self._sense_html(s), rich=True)
                grid.addWidget(lb, i, 1)
                self._senses[f"{pos}{i}"] = lb

        add_rows(senses[:SENSES_SHOWN], 1)
        rest = senses[SENSES_SHOWN:]
        if rest:
            more = QPushButton(f"更多 {len(rest)} 条义项")
            more.setObjectName("link")
            more.setCursor(Qt.PointingHandCursor)

            def expand():
                if more.property("keepHidden"):
                    return
                self._expanders.pop(pos, None)
                more.setProperty("keepHidden", True)
                more.hide()
                add_rows(rest, SENSES_SHOWN + 1)
                self.realize()
                self.contentChanged.emit()
            more.clicked.connect(expand)
            self._expanders[pos] = expand
            self.lay.addWidget(more, 0, Qt.AlignLeft)

    def _sense_html(self, s):
        t = self.t
        parts = []
        if s.get("zh"):
            parts.append(f"<span style='color:{t['text']}; font-size:14px'>{esc('；'.join(s['zh']))}</span>")
        tags = [SENSE_TAGS.get(x, x) for x in s.get("tag", []) if x not in SENSE_TAGS_SKIP][:2]
        tag_html = (f"<span style='color:{t['accent']}; font-size:11px'>{esc(' · '.join(tags))}</span>&nbsp; "
                    if tags else "")
        en_color = t["text2"] if s.get("zh") else t["text"]
        parts.append(f"{tag_html}<span style='color:{en_color}; font-size:12px'>{esc(s['en'])}</span>")
        for ex in s.get("ex", [])[:2]:
            parts.append(f"<span style='color:{t['muted']}; font-size:12px'><i>{esc(ex)}</i></span>")
        return "<br>".join(parts)
