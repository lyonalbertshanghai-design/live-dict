"""可选的 AI 补充：语境义项匹配 + 整句翻译、未收录术语解释。

- 后台线程流式调用 claude-haiku-5-5，通过 Qt 信号把增量文本送回界面
- API 密钥只从环境变量 ANTHROPIC_API_KEY 读取，不写入任何地方
- 成功的结果写入本地缓存，相同输入不重复请求
- 设置环境变量 LIVEDICT_AI_MOCK=1 时不联网，返回模拟内容（用于测试界面）
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .cache import AICache
from .i18n import english_name, tr

MODEL = "claude-haiku-5-5"


def _sdk():
    """延迟导入 Anthropic SDK。开机刚登录时 Windows 智能应用控制可能暂时拦截它依赖的未签名组件（jiter），
    放在用到 AI 时才导入，词典本体就不会因此启动失败；导入失败的模块不会被缓存，下次用 AI 时会重试。"""
    import anthropic
    return anthropic


SDK_BLOCKED = "AI 组件暂时无法加载（可能被 Windows 智能应用控制拦截），稍后会自动重试。离线词典不受影响。"
PROMPT_VERSION = "5"

# 提示词用英文写，输出用固定的英文标签（SENSE / NAME / WHAT / FIELD / EXAMPLE），内容用目标语言；
# 界面再把标签翻成当前界面语言显示。目标语言放在用户消息里，所以不同语言的缓存互不混淆。
CONTEXT_SYSTEM = """You are the context assistant inside a pop-up dictionary. The user message gives: the target language; a text (in any language); optionally one target word from the text; and that word's dictionary senses, each starting with a code such as n.2 or v.1.

Reply in exactly this format and nothing else:
Line 1: SENSE: <code>
  The code of the sense that best matches how the target word is used in this text. Write "SENSE: none" if there is no target word or no sense fits.
From line 2: a fluent, natural translation of the whole text into the target language. Keep proper nouns, product names and code identifiers in their original form. If the text is already in the target language, translate it into English instead.
This is a reading aid: translate faithfully even if the text is vulgar or sensitive. Do not omit, soften or comment."""

EXPLAIN_SYSTEM = """You are the term-explanation assistant inside a pop-up dictionary. The user gives a word, term or abbreviation that the dictionary does not contain (it may be in any language), sometimes with the sentence it appeared in, and the language to answer in.

Answer in the requested language, in exactly these four lines, each starting with its English label. No markdown, nothing else:
NAME: the full form or original word | its name in the answer language
WHAT: one or two sentences on what it is or means
FIELD: the main field or situation where it is used
EXAMPLE: one short, concrete example

If it is an ordinary word, WHAT gives its common meaning. If you cannot determine the meaning, say so in WHAT instead of guessing.
Terms are often abbreviations or jargon from academic papers and technical documents (for example a metric in a results table). Use the context and the document title, when given, to choose the meaning used in that field, and put the full form in NAME. If the context does not settle it, give the most likely meaning for that field and mention the main alternative in WHAT.
This is a dictionary: explain vulgar, offensive or sensitive words factually and objectively, as a dictionary would."""


class AISignals(QObject):
    chunk = Signal(int, str)        # job_id, 增量文本
    done = Signal(int, str)         # job_id, 附加提示（可为空）
    failed = Signal(int, str)       # job_id, 中文错误信息


def friendly_error(e: Exception) -> str:
    if isinstance(e, ImportError):                 # 只有导入失败才是“组件被拦截”，网络错误不算
        return tr(SDK_BLOCKED)
    try:
        anthropic = _sdk()
    except Exception:  # noqa: BLE001
        return tr(SDK_BLOCKED)
    # 从具体到宽泛；不包含任何密钥信息
    if isinstance(e, anthropic.AuthenticationError):
        return tr("API 密钥无效（401），请检查环境变量 ANTHROPIC_API_KEY。")
    if isinstance(e, anthropic.PermissionDeniedError):
        return tr("当前密钥无权使用该模型（403）。")
    if isinstance(e, anthropic.NotFoundError):
        return tr("找不到模型 {model}（404）。", model=MODEL)
    if isinstance(e, anthropic.RateLimitError):
        return tr("请求过于频繁或额度不足（429），请稍后再试。")
    if isinstance(e, anthropic.BadRequestError):
        return tr("请求参数错误（400）：{msg}", msg=getattr(e, "message", "")[:120])
    if isinstance(e, anthropic.InternalServerError):
        return tr("Anthropic 服务暂时不可用，请稍后再试。")
    if isinstance(e, anthropic.APIStatusError):
        return tr("API 返回错误（HTTP {code}）。", code=e.status_code)
    if isinstance(e, anthropic.APITimeoutError):
        return tr("AI 请求超时，请检查网络。离线词典不受影响。")
    if isinstance(e, anthropic.APIConnectionError):
        return tr("无法连接到 AI 服务（可能没有网络）。离线词典不受影响。")
    return tr("AI 出现未知错误：{name}", name=type(e).__name__)


_shell_key = {"value": None, "at": 0.0, "busy": False}
_shell_lock = threading.Lock()
SHELL_KEY_TTL = 300


def _read_login_shell_key() -> str:
    """macOS：从登录 shell 读 ANTHROPIC_API_KEY（~/.zshrc 等里 export 的值）。
    从“应用程序”、登录项或 launchd 启动的程序拿不到 shell 里设置的环境变量，所以要这样读；不写入任何地方。"""
    shell = os.environ.get("SHELL") or "/bin/zsh"
    try:
        out = subprocess.run([shell, "-ilc", 'printf "__LDK__%s__LDK__" "$ANTHROPIC_API_KEY"'],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"__LDK__(.*?)__LDK__", out.stdout, re.S)       # 登录脚本可能还会打印别的东西
    return m.group(1).strip() if m else ""


def _refresh_shell_key() -> None:
    value = _read_login_shell_key()
    with _shell_lock:
        _shell_key.update(value=value, at=time.time(), busy=False)


def _shell_key_value(block: bool) -> str:
    """缓存 5 分钟。block=False（界面线程）时不等待：先用缓存，同时在后台刷新。"""
    with _shell_lock:
        fresh = _shell_key["value"] is not None and time.time() - _shell_key["at"] < SHELL_KEY_TTL
        if fresh:
            return _shell_key["value"]
        if not block:
            if not _shell_key["busy"]:
                _shell_key["busy"] = True
                threading.Thread(target=_refresh_shell_key, daemon=True).start()
            return _shell_key["value"] or ""
    _refresh_shell_key()
    return _shell_key["value"] or ""


def _saved_key(block: bool = True) -> str:
    """环境变量 ANTHROPIC_API_KEY 当前保存的值。
    Windows：注册表里的用户/系统环境变量。用 setx 换了密钥后，已经在运行的程序（以及看门狗重启的进程）
    环境里还是旧值；从这里读才能立刻生效。macOS：登录 shell 里的值。"""
    if sys.platform == "darwin":
        return _shell_key_value(block)
    if sys.platform != "win32":
        return ""
    import winreg
    for hive, path in ((winreg.HKEY_CURRENT_USER, "Environment"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(hive, path) as k:
                v, _ = winreg.QueryValueEx(k, "ANTHROPIC_API_KEY")
            if isinstance(v, str) and v.strip():
                return v.strip()
        except OSError:
            continue
    return ""


def api_key(block: bool = True) -> str:
    """只来自环境变量 ANTHROPIC_API_KEY：优先取已保存的最新值，其次本进程环境；不写入任何地方。"""
    return _saved_key(block) or os.environ.get("ANTHROPIC_API_KEY", "").strip()


def has_key() -> bool:
    return bool(os.environ.get("LIVEDICT_AI_MOCK")) or bool(api_key(block=False))


class AIClient:
    def __init__(self, cache: AICache | None = None):
        self.signals = AISignals()
        self.cache = cache
        self._lock = threading.Lock()
        self._next = 0
        self._live: set[int] = set()
        self._client = None
        self._client_key = ""
        self._mock = bool(os.environ.get("LIVEDICT_AI_MOCK"))
        self.usage: dict[int, tuple[int, int]] = {}      # job_id → (输入 token, 输出 token)，供测试和统计

    def cancel_all(self) -> None:
        """让所有进行中的请求失效：它们后续的输出会被丢弃，连接随即关闭。"""
        with self._lock:
            self._live.clear()

    def _alive(self, job: int) -> bool:
        return job in self._live

    def _get_client(self):
        key = api_key()
        if not key:
            return None
        if self._client is None or key != self._client_key:      # 密钥换了就重建连接
            self._client = _sdk().Anthropic(api_key=key, timeout=20.0, max_retries=1)
            self._client_key = key
        return self._client

    # ---------- 对外接口 ----------
    def context(self, sentence: str, word: str, senses: list[str], target: str = "zh-Hans") -> int:
        user = (f"Target language: {english_name(target)}\nText: {sentence}\nTarget word: {word or 'none'}\n"
                "Senses:\n" + ("\n".join(senses) if senses else "(none)"))
        return self._request("context", CONTEXT_SYSTEM, user)

    def explain(self, term: str, sentence: str = "", target: str = "zh-Hans", title: str = "") -> int:
        user = (f"Answer language: {english_name(target)}\nTerm: {term}"
                + (f"\nContext where it appeared: {sentence}" if sentence else "")
                + (f"\nDocument title: {title}" if title else ""))
        return self._request("explain", EXPLAIN_SYSTEM, user)

    def _request(self, kind: str, system: str, user: str) -> int:
        with self._lock:
            self._next += 1
            job = self._next
            self._live.add(job)
        key = AICache.make_key(kind, MODEL, PROMPT_VERSION, user)
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            def emit():
                if self._alive(job):
                    self.signals.chunk.emit(job, cached)
                    self.signals.done.emit(job, "")
            QTimer.singleShot(0, emit)
            return job
        target = self._run_mock if self._mock else self._run_api
        threading.Thread(target=target, args=(job, kind, system, user, key), daemon=True).start()
        return job

    # ---------- 真实 API ----------
    def _run_api(self, job, kind, system, user, key):
        sig = self.signals
        try:
            client = self._get_client()
        except Exception:  # noqa: BLE001 —— SDK 被拦截或损坏：只影响 AI
            sig.failed.emit(job, tr(SDK_BLOCKED))
            return
        if client is None:
            sig.failed.emit(job, tr("未设置环境变量 ANTHROPIC_API_KEY，AI 不可用。离线词典不受影响。"))
            return
        buf = []
        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=2048,
                system=system,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": user}],
            ) as stream:
                for piece in stream.text_stream:
                    if not self._alive(job):
                        return
                    buf.append(piece)
                    sig.chunk.emit(job, piece)
                final = stream.get_final_message()
            self.usage[job] = (final.usage.input_tokens, final.usage.output_tokens)
            note = ""
            if final.stop_reason == "refusal":
                note = tr("模型拒绝回答这段内容。")
            elif final.stop_reason == "max_tokens":
                note = tr("输出过长，已截断。")
            elif self.cache and buf:
                self.cache.put(key, kind, user, "".join(buf))
            if self._alive(job):
                sig.done.emit(job, note)
        except Exception as e:  # noqa: BLE001 —— 任何错误都不能让程序崩溃
            if self._alive(job):
                sig.failed.emit(job, friendly_error(e))

    # ---------- 模拟模式 ----------
    def _run_mock(self, job, kind, system, user, key):
        time.sleep(0.3)
        if os.environ.get("LIVEDICT_AI_MOCK") == "error":
            self.signals.failed.emit(job, tr("无法连接到 AI 服务（可能没有网络）。离线词典不受影响。"))
            return
        lang = next((ln.split(":", 1)[1].strip() for ln in user.splitlines()
                     if ln.startswith(("Target language:", "Answer language:"))), "?")
        if kind == "context":
            sense = "none"
            for line in user.splitlines():
                if line[:1].isalpha() and "." in line[:5] and not line.startswith(("Target", "Text")):
                    sense = line.split(" ", 1)[0]
                    break
            out = f"SENSE: {sense}\n(mock {lang}) 这是一句用来测试语境区流式显示的模拟译文。"
        else:
            term = next((ln[5:].strip() for ln in user.splitlines() if ln.startswith("Term:")), "?")
            out = (f"NAME: {term} full name | mock name ({lang})\nWHAT: (mock) a concept used to test the UI.\n"
                   "FIELD: (mock) software, machine learning\nEXAMPLE: (mock) run a command in a terminal.")
        for i in range(0, len(out), 3):
            if not self._alive(job):
                return
            self.signals.chunk.emit(job, out[i:i + 3])
            time.sleep(0.02)
        self.signals.done.emit(job, "")
