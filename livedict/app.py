"""程序入口：监听剪贴板 → 过滤 → 离线查词 → 弹窗显示；AI（可选）补充语境翻译和未收录术语解释。"""
from __future__ import annotations

import argparse
import faulthandler
import os
import re
import signal
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QMimeData, QProcess, QSettings, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import autostart
from . import textfilter as tf
from .aiview import ContextSection, ExplainSection
from .bridge import Bridge, ensure_token
from .cache import AICache, default_dir
from .dictdb import Dictionary
from .history import HistoryStore, HistoryWindow
from .hotkey import GlobalHotkey
from .i18n import (LANGS, is_chinese, native_name, set_ui, system_target, system_ui, tr,
                   ui as ui_lang)
from .langid import cjk_len, classify, is_short_term, script_of
from .llm import AIClient, has_key
from .popup import Popup
from .segment import Segmenter
from .selbutton import SelButton
from .selection import SelectionWatcher, foreground_title
from .theme import MONO_LIST, SANS_LIST, THEMES
from .tts import Speaker

DEBOUNCE_MS = 150
TRANSLATE_MAX = 1200          # 右键翻译最多发送的字符数
EXT_DIR_NAME = "browser-extension"
# 全大写（可带数字）的 2–8 个字符：论文里的缩写（SR、SPL、VLM、HM3D、LLMs）——总是附 AI 解释
ABBREV = re.compile(r"[A-Z0-9][A-Z0-9\-]{0,6}[A-Z0-9]s?")
CTX_WINDOW = 500          # 发给 AI 的上下文：缩写前后各约 500 个字符
RARE_RANK = 5000        # COCA 词频排名在此之后的词，算句中“生词”
MAX_SENTENCE_WORDS = 6
STOPWORDS = set("""a an the and or but if then else of to in on at by for with from as is are was were be been
being it its this that these those i you he she we they them his her our your their not no do does did done
have has had can could will would shall should may might must about into over under than so such very just
also only more most other some any all each every what which who whom whose when where why how there here""".split())
SECRET_NOTE = "疑似密钥或密码，未发送给 AI（离线词典照常查询）。"
MAC_PERMISSION = ("请在“系统设置 → 隐私与安全性 → 辅助功能”里允许 LiveDict（或运行它的终端 / Python），"
                  "双击取词、划选翻译和快捷键才能使用。")      # 显示时经过 tr()

if getattr(sys, "frozen", False):          # 打包后：词库放在 LiveDict.exe 旁边的 data 目录
    ROOT = os.path.dirname(sys.executable)
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, "data", "dict.db")


def _make_icon(color="#e0a45b") -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#1f2026"))
    p.setPen(QColor(color))
    p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setFont(QFont(MONO_LIST[0], 28, QFont.Bold))
    p.drawText(pm.rect(), 0x84, "D")
    p.end()
    return QIcon(pm)


class LiveDict:
    def __init__(self, app: QApplication, db_path: str):
        self.app = app
        self.settings = QSettings("LiveDict", "LiveDict")
        self.theme = THEMES.get(self.settings.value("theme", "dark"), THEMES["dark"])
        # 复制触发查词：默认关闭（编辑器/终端里频繁复制会反复弹词条）；主要靠双击取词和 Ctrl+Alt+D
        self.listening = self.settings.value("clip_lookup", False, type=bool)
        self.ai_on = self.settings.value("ai_on", has_key(), type=bool)
        # Mac：密钥要在后台从登录 shell 读（约 1 秒），启动这一刻还不知道有没有；读到后再默认打开 AI
        self._ai_auto_tries = 20 if sys.platform == "darwin" and not self.settings.contains("ai_on") else 0
        self.ctx_expanded = self.settings.value("context_expanded", False, type=bool)
        # 翻译目标语言（AI 翻译、解释用的语言）；默认跟随系统语言
        self.target = self.settings.value("target_lang", "") or system_target()
        self.dict = Dictionary(db_path)
        # 丢了空格的文字（PDF 转网页的论文等）重新分词；词频表在后台预载
        self.seg = Segmenter(str(db_path))
        threading.Thread(target=self.seg._load, daemon=True).start()
        self.speaker = Speaker(os.path.join(default_dir(), "audio"))
        self.ai = AIClient(AICache())
        self.ai.signals.chunk.connect(self._ai_chunk)
        self.ai.signals.done.connect(self._ai_done)
        self.ai.signals.failed.connect(self._ai_failed)
        self._jobs: dict[int, object] = {}      # job_id → 对应的区块（ContextSection / ExplainSection）

        self.popup = Popup(self.theme)
        self.popup.set_auto_hide(self.settings.value("auto_hide", False, type=bool))
        self.popup.view.tts_ok = self.speaker.available
        self.popup.view.uk_voice = self.speaker.has_uk_voice
        self.popup.view.show_zh = is_chinese(self.target)
        self.speaker.notice.connect(self._footer_note)
        self.popup.complete_fn = self.dict.complete
        self.popup.searchRequested.connect(self._on_search)
        self.popup.backRequested.connect(self._rerender)
        self._tr_map: dict[str, str] = {}     # 历史里的“译：…”标题 → 原文
        self.popup.speakRequested.connect(self._speak)
        self._fit_timer = QTimer(singleShot=True, interval=30)
        self._fit_timer.timeout.connect(self.popup._fit_keep_scroll)

        self._current_not_found = ""           # 当前页面中未收录、由 AI 解释的词
        self._sentence = ""                    # 当前句子模式的原句
        self._sentence_words: list[str] = []
        self._last_clip: str | None = None
        self._debounce = QTimer(singleShot=True, interval=DEBOUNCE_MS)
        self._debounce.timeout.connect(self._handle_clipboard)
        app.clipboard().dataChanged.connect(self._debounce.start)
        self.history = HistoryStore()
        self.history_win: HistoryWindow | None = None
        # 双击取词：鼠标双击英文后，通过 UI Automation 读取选中文字（不模拟复制）
        self.dblclick = self.settings.value("dblclick", True, type=bool)
        self.selection = SelectionWatcher()
        self.selection.enabled = self.dblclick
        self.selection.selected.connect(self._handle_selection)
        self._ctx_para = ""                  # 最近一次双击所在的段落和窗口标题，用于解释缩写
        self._ctx_title = ""
        self.selection.needCopy.connect(self._copy_fallback)
        self.selection.translateText.connect(self._hotkey_translate)
        # 划选/三击英文后鼠标旁出现“译”按钮
        self.sel_btn_on = self.settings.value("sel_button", True, type=bool)
        self.selection.sel_button = self.sel_btn_on
        self.selbtn = SelButton(self.theme)
        self._offer_text = ""
        self._offer_at = 0.0
        self.selbtn.clicked.connect(self._selbtn_click)
        self.selbtn.hidden.connect(lambda: setattr(self.selection, "button_shown", False))
        self.selection.offerTranslate.connect(self._offer)
        self.selection.mouseDown.connect(self.selbtn.maybe_hide)
        self._suppress_clip = False
        self._build_tray()

        # 全局快捷键 Ctrl+Alt+D：显示/隐藏查词窗口
        self.hotkey = GlobalHotkey(app)
        self.hotkey.activated.connect(self.popup.toggle)
        app.aboutToQuit.connect(self.hotkey.unregister)
        # Ctrl+Alt+T：翻译当前选中的文字（任何程序，例如邮件）
        self.hotkey_tr = GlobalHotkey(app, key="T", hotkey_id=0xD1C8)
        self.hotkey_tr.activated.connect(self.selection.request_translate)
        app.aboutToQuit.connect(self.hotkey_tr.unregister)
        if sys.platform == "darwin":
            # Mac 上双击取词、划选和快捷键都要“辅助功能”权限；没有权限时提示去哪里打开
            if not self.selection.uia_ok:
                self.tray.showMessage(tr("实时词典"), tr(MAC_PERMISSION))
            print(f"macOS: Accessibility permission = {self.selection.uia_ok}", file=sys.stderr)      # 进日志，方便排查
            if not self.hotkey.ok:                      # 授权后不用重启：检测到权限就重新注册快捷键
                self._trust_timer = QTimer(app, interval=2000)
                self._trust_timer.timeout.connect(self._check_mac_permission)
                self._trust_timer.start()
        else:
            if not self.hotkey_tr.ok:
                self.tray.showMessage(tr("实时词典"), tr("快捷键 Ctrl+Alt+T 已被其他程序占用，选中翻译可改用浏览器右键菜单。"))
            if not self.hotkey.ok:
                self.tray.showMessage(tr("实时词典"), tr("快捷键 Ctrl+Alt+D 已被其他程序占用，可用托盘菜单打开查词窗口。"))

        if self._ai_auto_tries and not self.ai_on:
            QTimer.singleShot(500, self._ai_autodetect)

        # 浏览器扩展：右键菜单“用实时词典翻译”
        self.bridge = Bridge(ensure_token(self.settings, Path(ROOT) / EXT_DIR_NAME), app)
        self.bridge.translate.connect(self._external_translate)

    # ---------- 托盘 ----------
    def _build_tray(self):
        self.tray = QSystemTrayIcon(_make_icon(), self.app)
        menu = QMenu()
        self.act_listen = QAction(tr("复制时查词"), menu, checkable=True, checked=self.listening)
        self.act_listen.toggled.connect(self._set_listening)
        menu.addAction(self.act_listen)
        self.act_dbl = QAction(tr("双击取词"), menu, checkable=True, checked=self.dblclick)
        self.act_dbl.toggled.connect(self._set_dblclick)
        menu.addAction(self.act_dbl)
        self.act_selbtn = QAction(tr("划选句子后显示“译”按钮"), menu, checkable=True, checked=self.sel_btn_on)
        self.act_selbtn.toggled.connect(self._set_sel_button)
        menu.addAction(self.act_selbtn)
        self.act_ai = QAction(tr("启用 AI（联网）"), menu, checkable=True, checked=self.ai_on)
        self.act_ai.toggled.connect(self._set_ai)
        menu.addAction(self.act_ai)
        self.act_autohide = QAction(tr("无操作 8 秒后自动收起"), menu, checkable=True,
                                    checked=self.popup.auto_hide)
        self.act_autohide.toggled.connect(self._set_auto_hide)
        menu.addAction(self.act_autohide)
        menu.addAction(tr("查词…（Ctrl+Alt+D）"), lambda: self.popup.toggle())
        menu.addAction(tr("翻译选中文字：Ctrl+Alt+T")).setEnabled(False)
        menu.addAction(tr("查看历史"), self._show_history)
        # 翻译目标语言
        lang_menu = menu.addMenu(tr("翻译成"))
        lang_grp = QActionGroup(lang_menu)
        for code, native, eng in LANGS:
            a = QAction(native if native == eng else f"{native}  ({eng})", lang_menu, checkable=True,
                        checked=code == self.target)
            a.triggered.connect(lambda _=False, c=code: self._set_target(c))
            lang_grp.addAction(a)
            lang_menu.addAction(a)
        # 界面语言（两种语言都写上，换成看不懂的语言后也找得到）
        ui_menu = menu.addMenu("界面语言 / Interface language")
        ui_grp = QActionGroup(ui_menu)
        pref = self.settings.value("ui_lang", "auto")
        for key, label in (("auto", tr("跟随系统")), ("zh", "中文"), ("en", "English")):
            a = QAction(label, ui_menu, checkable=True, checked=pref == key)
            a.triggered.connect(lambda _=False, k=key: self._set_ui_lang(k))
            ui_grp.addAction(a)
            ui_menu.addAction(a)
        theme_menu = menu.addMenu(tr("主题"))
        grp = QActionGroup(theme_menu)
        for key, label in (("dark", tr("深色")), ("light", tr("浅色"))):
            a = QAction(label, theme_menu, checkable=True, checked=self.theme["name"] == key)
            a.triggered.connect(lambda _=False, k=key: self._set_theme(k))
            grp.addAction(a)
            theme_menu.addAction(a)
        self.act_autostart = QAction(tr("开机自启"), menu, checkable=True, checked=autostart.is_enabled())
        self.act_autostart.toggled.connect(self._set_autostart)
        menu.addAction(self.act_autostart)
        menu.addSeparator()
        menu.addAction(tr("退出"), self.app.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.popup.toggle() if r == QSystemTrayIcon.Trigger else None)
        self._update_tray_tip()
        self.tray.show()
        self._tray_menu = menu

    def _update_tray_tip(self):
        parts = [tr("实时词典"), tr("复制查词开") if self.listening else tr("双击取词"),
                 tr("AI 开") if self.ai_on else tr("完全离线"), "→ " + native_name(self.target)]
        self.tray.setToolTip(" · ".join(parts))

    def _set_listening(self, on: bool):
        self.listening = on
        self.settings.setValue("clip_lookup", on)
        self._update_tray_tip()

    def _set_dblclick(self, on: bool):
        self.dblclick = on
        self.selection.enabled = on
        self.settings.setValue("dblclick", on)

    def _set_target(self, code: str):
        """换翻译目标语言：之后的 AI 翻译/解释都用这种语言；非中文时词条隐藏中文。"""
        self.target = code
        self.settings.setValue("target_lang", code)
        self.popup.view.show_zh = is_chinese(code)
        self.ai.cancel_all()
        self._update_tray_tip()
        if self.popup._history and self.popup.isVisible():
            self._rerender(self.popup._history[-1])

    def _set_ui_lang(self, pref: str):
        """换界面语言：保存后重启程序（所有窗口和菜单都按新语言重建）。"""
        self.settings.setValue("ui_lang", pref)
        self.settings.sync()
        if (system_ui() if pref == "auto" else pref) == ui_lang():
            return
        set_ui(system_ui() if pref == "auto" else pref)
        self.tray.showMessage(tr("实时词典"), tr("界面语言已切换，正在重启…"))
        if os.environ.get("LIVEDICT_SUPERVISED"):
            QTimer.singleShot(300, lambda: self.app.exit(3))     # 看门狗收到 3 会立刻重启
            return
        if getattr(sys, "frozen", False):
            args = sys.argv[1:]
        else:
            args = [os.path.abspath(sys.argv[0])] + sys.argv[1:]
        args = [a for a in args if a != "--restarted"] + ["--restarted"]
        QProcess.startDetached(sys.executable, args)    # 新进程会等这个进程退出、释放单实例锁
        QTimer.singleShot(300, self.app.quit)

    def _lang_of(self, text: str) -> str:
        """en / target / foreign / none。拉丁字母的短词（kubernetes、LoRA）照旧走英文词典，查不到再 AI 解释。"""
        kind = classify(text, self.target, self.seg)
        if kind == "foreign" and script_of(text) == "latin" and is_short_term(text):
            return "en"
        return kind

    def _set_sel_button(self, on: bool):
        self.sel_btn_on = on
        self.selection.sel_button = on
        self.settings.setValue("sel_button", on)
        if not on:
            self.selbtn.hide()

    def _offer(self, text: str):
        """划选/三击结束：像英文句子（至少 3 个英文词、代码符号不多）才显示“译”按钮。"""
        import time
        if text:
            text = self.seg.fix(text)
            kind = self._lang_of(text)
            if kind == "en":
                if len(tf.sentence_tokens(text)) < 3 or tf.code_ratio(text) > 0.3:
                    return                              # 太短（双击查词就够）或多半是代码、命令
            elif kind == "foreign":
                # 其他语言：只有 AI 能翻译；至少两个词或两个汉字/假名/谚文
                if not self._ai_ready() or tf.code_ratio(text) > 0.3:
                    return
                if cjk_len(text) < 2 and len(text.split()) < 2:
                    return
            else:
                return                                  # 已经是目标语言，或者没有文字
            if text == self._offer_text and time.monotonic() - self._offer_at < 8:
                return                                  # 同一段选区（例如拖动滚动条时）不重复弹
        self._offer_text, self._offer_at = text, time.monotonic()
        self.selection.button_shown = True
        self.selbtn.offer()

    def _external_translate(self, text: str):
        """右键菜单、“译”按钮、快捷键：没有双击时的段落上下文，清掉上一次的。"""
        self._ctx_para = self._ctx_title = ""
        self.translate_text(text)

    def _selbtn_click(self):
        self._ctx_para = self._ctx_title = ""
        if self._offer_text:
            self.translate_text(self._offer_text)
        else:
            self._copy_fallback("tr")                   # PDF 阅读器：前台仍是阅读器，模拟一次复制

    def _set_auto_hide(self, on: bool):
        self.settings.setValue("auto_hide", on)
        self.popup.set_auto_hide(on)

    def _set_autostart(self, on: bool):
        try:
            autostart.set_enabled(on)
        except OSError as e:
            self.tray.showMessage(tr("实时词典"), tr("无法修改开机自启设置：{err}", err=e.strerror or e))
            self.act_autostart.blockSignals(True)
            self.act_autostart.setChecked(autostart.is_enabled())
            self.act_autostart.blockSignals(False)

    def _set_ai(self, on: bool):
        self.ai_on = on
        self.settings.setValue("ai_on", on)
        if not on:
            self.ai.cancel_all()
        self._update_tray_tip()

    def _ai_autodetect(self):
        """Mac：用户没有手动开关过 AI 时，读到密钥就打开（不写入设置，和 Windows 上的默认行为一致）。"""
        if self.settings.contains("ai_on") or self.ai_on:
            return
        if has_key():
            self.ai_on = True
            self.act_ai.blockSignals(True)
            self.act_ai.setChecked(True)
            self.act_ai.blockSignals(False)
            self._update_tray_tip()
            return
        self._ai_auto_tries -= 1
        if self._ai_auto_tries > 0:
            QTimer.singleShot(500, self._ai_autodetect)

    def _check_mac_permission(self):
        """Mac：授权之前注册的键盘监听收不到按键，拿到“辅助功能”权限后要重新注册。"""
        from .mac_util import is_trusted
        if not is_trusted():
            return
        self._trust_timer.stop()
        self.selection.uia_ok = True
        self.hotkey.register()
        self.hotkey_tr.register()
        print("macOS: Accessibility permission granted, shortcuts registered", file=sys.stderr)

    def _show_history(self):
        if self.history_win is None:
            self.history_win = HistoryWindow(self.history, self.theme)
            self.history_win.wordActivated.connect(self._on_search)
        self.history_win.show()
        self.history_win.raise_()
        self.history_win.activateWindow()

    def _record(self, word: str, brief: str, sentence: str = ""):
        if sentence and tf.is_sensitive(sentence):
            sentence = ""          # 含疑似密钥的句子不写入历史
        try:
            self.history.add(word, brief, sentence)
        except Exception:  # noqa: BLE001 —— 历史写入失败不影响查词
            pass

    def _set_theme(self, key: str):
        self.theme = THEMES[key]
        self.settings.setValue("theme", key)
        self.popup.apply_theme(self.theme)
        self.selbtn.apply_theme(self.theme)
        if self.history_win is not None:
            self.history_win.apply_theme(self.theme)
        if self.popup._history:
            self._rerender(self.popup._history[-1])

    def _speak(self, text: str, accent: str):
        """单词：真人录音优先（“完全离线”时不联网下载）；句子：系统英文语音。"""
        if len(text.split()) <= 3:
            e = self.dict.lookup(text).entry
            audio = e.get("au") if e and e["w"].lower() == text.lower() else None
            ok = self.speaker.speak_word(text, accent, audio, online=self.ai_on)
        else:
            ok = self.speaker.say(text, accent)
        if not ok:
            self._footer_note(tr("未安装英文语音：设置 → 时间和语言 → 语音 → 添加语音 → English (United States)"))

    def _footer_note(self, msg: str):
        self.popup.footer.setText(msg)
        self.popup.footer.show()

    # ---------- AI ----------
    def _ai_hint(self) -> str:
        if not self.ai_on:
            return tr("AI 已关闭（托盘菜单 → 启用 AI 可解释未收录的术语）。")
        if not has_key():
            return tr("未设置环境变量 ANTHROPIC_API_KEY，AI 不可用。")
        return ""

    def _ai_ready(self) -> bool:
        return self.ai_on and has_key()

    def _term_context(self, term: str) -> tuple[str, str]:
        """双击时读到的段落（截取缩写前后一段）和窗口标题；疑似密钥的内容不发。"""
        para, title = self._ctx_para, self._ctx_title
        i = para.find(term)
        if i < 0:
            para = ""
        elif len(para) > 2 * CTX_WINDOW:
            para = para[max(0, i - CTX_WINDOW): i + len(term) + CTX_WINDOW]
        para = " ".join(para.split())
        if para and tf.is_sensitive(para):
            para = ""
        if title and tf.is_sensitive(title):
            title = ""
        return para, title

    def _start_explain(self, sec: ExplainSection, term: str, sentence: str):
        if tf.is_sensitive(term) or (sentence and tf.is_sensitive(sentence)):
            sec.set_status(tr(SECRET_NOTE))
            return
        para, title = self._term_context(term)
        self._jobs[self.ai.explain(term, sentence or para, self.target, title)] = sec

    def _start_context(self, sec: ContextSection, word: str, entry: dict | None):
        if tf.is_sensitive(sec.sentence):
            sec.set_status(tr(SECRET_NOTE))
            return
        sec.reset()
        senses = self.popup.view.sense_list(entry) if entry else []
        self._jobs[self.ai.context(sec.sentence, word if entry else "", senses, self.target)] = sec

    def _ai_chunk(self, job: int, piece: str):
        sec = self._jobs.get(job)
        if sec is not None:
            sec.append(piece)
            self._fit_timer.start()

    def _ai_done(self, job: int, note: str):
        sec = self._jobs.pop(job, None)
        if sec is not None:
            sec.finish(note)
            self._fit_timer.start()
            self.popup._arm_auto_hide()
            if isinstance(sec, ExplainSection) and sec.name_line() and self._current_not_found == sec.term:
                self._record(sec.term, "AI：" + sec.name_line()[:40])

    def _ai_failed(self, job: int, msg: str):
        sec = self._jobs.pop(job, None)
        if sec is not None:
            sec.set_status(msg, error=True)
            self._fit_timer.start()

    # ---------- 查询 ----------
    def _rerender(self, q: str):
        """后退、换主题时重画历史里的一页（不再写入历史）。"""
        if q in self._tr_map:
            self.translate_text(self._tr_map[q], push=False)
        else:
            self._sentence, self._sentence_words = "", []
            self.show_query(q, push=False)

    def translate_text(self, raw: str, push: bool = True):
        """右键菜单发来的选中文字：单词/短语直接查词，句子或段落显示整句翻译。"""
        text = self.seg.fix(tf.normalize(raw))
        kind = self._lang_of(text) if text.strip() else "none"
        if kind == "none":
            return
        if is_short_term(text):
            # 一个词或短语：英文查词典（查不到时 AI 解释）；其他语言直接 AI 解释
            self._sentence, self._sentence_words = "", []
            self.show_query(text, push=push)
            return
        if len(text) > TRANSLATE_MAX:
            cut = max(text.rfind(". ", 0, TRANSLATE_MAX), text.rfind("? ", 0, TRANSLATE_MAX))
            text = text[:cut + 1] if cut > TRANSLATE_MAX // 2 else text[:TRANSLATE_MAX] + "…"
        title = tr("译：{text}", text=text[:30] + "…" if len(text) > 30 else text)
        self._tr_map[title] = text
        if len(self._tr_map) > 60:
            self._tr_map.pop(next(iter(self._tr_map)))
        self._sentence, self._sentence_words = text, self._rare_words(text) if kind == "en" else []
        self.show_query("", push=push, sentence=text, translate_title=title)

    def show_window(self):
        """弹出查词窗口（光标在搜索框）。"""
        self.popup._fit()
        self.popup.present(focus_search=True)

    def _on_search(self, q: str):
        self._ctx_para = self._ctx_title = ""          # 在词典里点的、搜的词没有原文上下文
        if q in self._tr_map:
            self.translate_text(self._tr_map[q])
            return
        if self._sentence and q in self._sentence_words:
            self.show_query(q, sentence=self._sentence)     # 句中生词之间切换，保留语境
        else:
            self._sentence, self._sentence_words = "", []
            self.show_query(q)

    def show_query(self, q: str, push: bool = True, sentence: str = "", translate_title: str = ""):
        """显示一个查询结果。sentence 非空时为句子模式：上方显示原句、生词和语境区。
        translate_title 非空时为整句翻译页：原文下面直接是展开的 AI 翻译，再下面是句中生词。"""
        self.ai.cancel_all()
        self._jobs.clear()
        res = self.dict.lookup(q) if q else None
        title = translate_title or (res.query if res else "") or q
        t0 = self.popup.begin(title, push_history=push and bool(q or translate_title))
        view = self.popup.view
        view.clear()
        ai_ready = self._ai_ready()
        ctx = None
        if sentence:
            if ai_ready:
                ctx = ContextSection(self.theme, sentence, bool(translate_title) or self.ctx_expanded or not q,
                                     label=tr("AI 翻译") if translate_title else "")
                ctx.toggled.connect(lambda on, c=ctx, r=res, w=q: self._ctx_toggled(c, on, w, r))
                ctx.senseMatched.connect(self._sense_matched)
                ctx.resized.connect(self._fit_timer.start)
            current = res.entry["w"] if res and res.entry else q
            if translate_title:
                between = ctx if ctx is not None else view.note(
                    tr("整句翻译需要 AI。") + (self._ai_hint() or ""))
                view.add_sentence_words(sentence, self._sentence_words, current, full=True, between=between)
            else:
                view.add_sentence_words(sentence, self._sentence_words, current)
                if ctx is not None:
                    view.add(ctx)
            view.add_hr()
        explain = None
        if res and res.entry:
            abbrev = (ABBREV.fullmatch(q) and sum(c.isupper() for c in q) >= 2
                      and not (0 < (res.entry.get("frq") or 0) <= 3000))      # OK、US、TV 这类常用词不用 AI
            if (res.weak or abbrev) and ai_ready:
                explain = view.add(ExplainSection(self.theme, q))
                view.add_hr()
            view.show_entry(res, clear=False)
        elif q:
            view.show_not_found(title, res.suggestions if res else [], "" if ai_ready else self._ai_hint(),
                                clear=False)
            if ai_ready:
                view.add_hr()
                explain = view.add(ExplainSection(self.theme, title))
        if explain is not None:
            explain.resized.connect(self._fit_timer.start)
        # 写入历史（后退、换主题时的重绘不算一次查询）
        self._current_not_found = ""
        if push and q:
            if res and res.entry:
                e = res.entry
                en_brief = next((s["en"] for _, g in e.get("groups", []) for s in g), "")
                zh_brief = next((f"{p} {t}" for p, _, t in e.get("zh", []) if t), "")
                brief = (zh_brief or en_brief) if is_chinese(self.target) else (en_brief or zh_brief)
                self._record(e["w"], brief[:60], sentence)
            else:
                self._current_not_found = title
                self._record(title, tr("词库未收录"), sentence)
        self.popup.end(t0, tr("ECDICT · Wiktionary · OEWN · Tatoeba   查词 {ms} ms · 渲染 {{render}} ms",
                              ms=f"{res.ms if res else 0:.1f}") + ("" if ai_ready else tr(" · 离线")))
        # 界面先出来，再发 AI 请求
        if explain is not None:
            self._start_explain(explain, title, sentence)
        if ctx is not None and ctx.expanded:
            self._start_context(ctx, q, res.entry if res else None)

    def _ctx_toggled(self, ctx: ContextSection, on: bool, word: str, res):
        if word:      # 只有生词的句子页始终展开，不改变记住的偏好
            self.ctx_expanded = on
            self.settings.setValue("context_expanded", on)
        if on and not ctx.body.text() and ctx not in self._jobs.values():
            self._start_context(ctx, word, res.entry if res else None)

    def _sense_matched(self, code: str):
        if self.popup.view.highlight_sense(code):
            self._fit_timer.start()

    def _hotkey_translate(self, text: str):
        if text.strip():
            self._external_translate(text)
        else:
            self.tray.showMessage(tr("实时词典"), tr("没有取到选中的文字。先选中一段文字，再按 Ctrl+Alt+T。"))

    def _copy_fallback(self, kind: str = "dbl"):
        """不支持 UI Automation 的程序：模拟一次复制取词，读完立即恢复原剪贴板。
        kind="dbl" 来自双击（只在 PDF 阅读器里），"tr" 来自 Ctrl+Alt+T（白名单程序）。"""
        if self._suppress_clip or (kind == "dbl" and not self.dblclick):
            return
        cb = self.app.clipboard()
        saved = QMimeData()
        md = cb.mimeData()
        if md is not None:
            for fmt in md.formats():
                saved.setData(fmt, md.data(fmt))
        self._suppress_clip = True
        seq0 = SelectionWatcher.clipboard_seq()
        SelectionWatcher.send_ctrl_c()
        state = {"tries": 0}

        def poll():
            state["tries"] += 1
            if SelectionWatcher.clipboard_seq() != seq0:
                text = cb.text()
                cb.setMimeData(saved)              # 恢复用户原来的剪贴板
                QTimer.singleShot(400, self._end_suppress)
                if text.strip():
                    if kind == "tr":
                        self.translate_text(text)
                    else:
                        self._ctx_para, self._ctx_title = "", foreground_title()   # PDF：读不到段落，用文档标题
                        self._handle_text(tf.normalize(text))
            elif state["tries"] < 25:              # 最多等 0.5 秒
                QTimer.singleShot(20, poll)
            else:
                self._end_suppress()
                if kind == "tr":
                    self._hotkey_translate("")
        QTimer.singleShot(20, poll)

    def _end_suppress(self):
        self._suppress_clip = False

    def _handle_clipboard(self):
        if not self.listening or self._suppress_clip:
            return
        md = self.app.clipboard().mimeData()
        if md is None or not md.hasText():
            return
        text = tf.normalize(md.text())
        if text == self._last_clip:
            return
        self._last_clip = text
        self._handle_text(text)

    def _handle_selection(self, raw: str, para: str = "", title: str = ""):
        """双击取到的选中文字（不经过剪贴板），以及它所在的段落和窗口标题。"""
        if self.dblclick:
            self._ctx_para, self._ctx_title = para, title
            self._handle_text(tf.normalize(raw))

    def _handle_text(self, text: str):
        text = self.seg.fix(text)
        kind = self._lang_of(text)
        if kind in ("none", "target"):
            return                      # 没有文字，或已经是你的语言
        if kind == "foreign":
            if self._ai_ready():
                self.translate_text(text)   # 其他语言：短的 AI 解释，长的 AI 翻译
            return
        if tf.should_ignore(text):
            return
        prep = tf.prepare(text)
        text = prep.text
        if len(text.split()) <= 4:
            # 网址、路径、代码、密钥等不是要查的词，直接忽略（不弹窗）
            if tf.looks_like_code(text) or not tf.is_wordlike(text):
                return
            self._sentence, self._sentence_words = "", []
            self.show_query(text)
        else:
            self._show_sentence(text)

    def _show_sentence(self, text: str):
        """句子：挑出句中较生僻的词，显示最生僻那个的词条；AI 开启时附语境区。"""
        words = self._rare_words(text, ranked=True)
        if not words and not self._ai_ready():
            return      # 离线且没有生词：不打扰
        self._sentence = text
        self._sentence_words = [w for _, i, w in sorted(words, key=lambda x: x[1])]
        first = words[0][2] if words else ""
        self.show_query(first, push=bool(first), sentence=text)

    def _rare_words(self, text: str, ranked: bool = False):
        """句中较生僻的词（COCA 5000 名以后），最多 MAX_SENTENCE_WORDS 个。
        ranked=True 时返回 [(rank, 位置, 词)] 按生僻程度排序，否则按句中顺序返回词列表。"""
        cands = []
        seen = set()
        for i, tok in enumerate(tf.sentence_tokens(text)):
            low = tok.lower()
            if low in seen or low in STOPWORDS or len(low) < 3:
                continue
            seen.add(low)
            if tok[0].isupper() and not tok.isupper():
                continue                      # 首字母大写多半是人名、产品名（Claude、Python）
            r = self.dict.lookup(tok)
            if r.entry is None:
                rank = 10_000_000
            else:
                e = r.entry
                rank = e.get("frq") or e.get("bnc") or 10_000_000
            if rank > RARE_RANK:
                cands.append((rank, i, r.entry["w"] if r.entry else tok))
        top = sorted(cands, key=lambda x: (-x[0], x[1]))[:MAX_SENTENCE_WORDS]
        if ranked:
            return top
        return [w for _, _, w in sorted(top, key=lambda x: x[1])]


_log_file = None


def setup_logging() -> None:
    """错误和崩溃写进 %APPDATA%\\LiveDict\\livedict.log（pythonw 没有控制台，否则错误无处可看）。"""
    global _log_file
    path = os.path.join(default_dir(), "livedict.log")
    try:
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:     # 只保留最近的一份
            os.replace(path, path + ".1")
        _log_file = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    _log_file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [dictionary {os.getpid()}] started\n")
    faulthandler.enable(file=_log_file, all_threads=True)     # 原生崩溃（访问违例等）也留下 Python 调用栈

    def hook(t, v, tb):
        _log_file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [dictionary {os.getpid()}] uncaught exception:\n")
        traceback.print_exception(t, v, tb, file=_log_file)
    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
    try:
        console = sys.stderr is not None and sys.stderr.isatty()
    except (AttributeError, ValueError):
        console = False
    if not console:                   # pythonw / 从 Mac 应用或开机自启启动：没有控制台，其余输出也收进日志
        sys.stderr = _log_file


def main() -> int:
    setup_logging()
    ap = argparse.ArgumentParser(description="LiveDict")
    ap.add_argument("--db", default=DEFAULT_DB, help="path to the dictionary database")
    ap.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--show", action="store_true", help="show the dictionary window after starting")
    args = ap.parse_args()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("LiveDict")
    app.setFont(QFont(SANS_LIST))
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if sys.platform == "darwin":
        from .mac_util import make_accessory_app
        make_accessory_app()          # 菜单栏程序：不在程序坞里显示图标
    pref = QSettings("LiveDict", "LiveDict").value("ui_lang", "auto")
    set_ui(system_ui() if pref == "auto" else pref)

    if not os.path.exists(args.db):
        msg = tr("找不到词库 {path}。\n源码运行时请先执行 python tools/download_data.py 和 python tools/build_dict.py。",
                 path=args.db)
        print(msg, file=sys.stderr)
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, tr("实时词典"), msg)       # 打包后没有命令行，用对话框提示
        return 1
    # 只允许运行一个实例，避免快捷键冲突和重复监听
    from PySide6.QtCore import QLockFile
    lock = QLockFile(os.path.join(tempfile.gettempdir(), "livedict.lock"))
    if not lock.tryLock(10000 if args.restarted else 100):    # 切换界面语言重启时，等旧进程退出
        if args.show:                                           # 已经有一个在运行：让它显示窗口
            from .supervisor import notify_show
            notify_show()
        return 0
    _ld = LiveDict(app, args.db)  # noqa: F841
    # 再次打开 LiveDict（快捷方式、开始菜单）时，已运行的这个实例收到请求，弹出查词窗口
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer("LiveDict.show")
    show_server = QLocalServer(app)
    show_server.listen("LiveDict.show")

    def on_show_request():
        while show_server.hasPendingConnections():
            conn = show_server.nextPendingConnection()
            conn.disconnected.connect(conn.deleteLater)
            conn.disconnectFromServer()
        _ld.show_window()
    show_server.newConnection.connect(on_show_request)
    if args.show:
        QTimer.singleShot(400, _ld.show_window)
    selftest = os.environ.get("LIVEDICT_SELFTEST")
    if selftest:
        # 自检（用于验证打包结果）：查一个词、渲染、写出结果后退出
        def run_selftest():
            import time
            _ld.dict.wait_ready(5)
            for _ in range(30):
                if _ld.selection.uia_ok is not None:
                    break
                time.sleep(0.1)
            _ld.show_query("paradigms", push=False)
            e = _ld.dict.lookup("paradigms").entry
            with open(selftest, "w", encoding="utf-8") as f:
                f.write(f"word={e and e['w']}\nfooter={_ld.popup.footer.text()}\n"
                        f"suggest={_ld.dict.lookup('recieve').suggestions[:3]}\n"
                        f"tts={_ld.speaker.available}\nhotkey={_ld.hotkey.ok}\n"
                        f"uia={_ld.selection.uia_ok}\nauto_hide={_ld.popup.auto_hide}\n")
            app.quit()
        QTimer.singleShot(500, run_selftest)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
