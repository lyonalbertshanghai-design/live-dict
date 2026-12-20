"""Interface language and translation target language.

- UI strings are written in Chinese in the source and wrapped in tr(); when the UI language is English,
  tr() looks them up in EN. Placeholders use str.format names: tr("更多 {n} 条义项", n=3).
- The *target* language (what AI translates into) is separate from the UI language.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QLocale

# (code, native name, English name) — the English name is what the AI prompt uses
LANGS = [
    ("zh-Hans", "简体中文", "Simplified Chinese"),
    ("zh-Hant", "繁體中文", "Traditional Chinese"),
    ("en", "English", "English"),
    ("ja", "日本語", "Japanese"),
    ("ko", "한국어", "Korean"),
    ("es", "Español", "Spanish"),
    ("fr", "Français", "French"),
    ("de", "Deutsch", "German"),
    ("pt", "Português", "Portuguese"),
    ("it", "Italiano", "Italian"),
    ("ru", "Русский", "Russian"),
    ("uk", "Українська", "Ukrainian"),
    ("pl", "Polski", "Polish"),
    ("nl", "Nederlands", "Dutch"),
    ("tr", "Türkçe", "Turkish"),
    ("ar", "العربية", "Arabic"),
    ("hi", "हिन्दी", "Hindi"),
    ("vi", "Tiếng Việt", "Vietnamese"),
    ("th", "ไทย", "Thai"),
    ("id", "Bahasa Indonesia", "Indonesian"),
]
_BY_CODE = {c: (n, e) for c, n, e in LANGS}

_ui = "zh"


def set_ui(lang: str) -> None:
    global _ui
    _ui = "en" if lang == "en" else "zh"


def ui() -> str:
    return _ui


def system_ui() -> str:
    """界面语言默认跟随系统：中文系统用中文界面，其他用英文。"""
    return "zh" if QLocale.system().language() == QLocale.Chinese else "en"


def system_target() -> str:
    """翻译目标语言默认跟随系统语言；不在列表里时用英文。"""
    loc = QLocale.system()
    if loc.language() == QLocale.Chinese:
        trad = loc.script() == QLocale.TraditionalHanScript or loc.territory() in (
            QLocale.Taiwan, QLocale.HongKong, QLocale.Macau)
        return "zh-Hant" if trad else "zh-Hans"
    code = loc.name().split("_")[0]
    return code if code in _BY_CODE else "en"


def native_name(code: str) -> str:
    return _BY_CODE.get(code, (code, code))[0]


def english_name(code: str) -> str:
    return _BY_CODE.get(code, (code, code))[1]


def is_chinese(code: str) -> bool:
    return code.startswith("zh")


# macOS 上的快捷键写法：Ctrl+Alt+D → ⌃⌥D，Alt+← → ⌥←
_MAC_KEYS = (("Ctrl+Alt+", "\u2303\u2325"), ("Alt+\u2190", "\u2325\u2190"))


def tr(s: str, **kw) -> str:
    text = EN.get(s, s) if _ui == "en" else s
    text = text.format(**kw) if kw else text
    if sys.platform == "darwin":
        for a, b in _MAC_KEYS:
            text = text.replace(a, b)
    return text


EN = {
    # ---- app / tray ----
    "实时词典": "LiveDict",
    "疑似密钥或密码，未发送给 AI（离线词典照常查询）。":
        "Looks like a key or password - not sent to AI (offline lookup still works).",
    "快捷键 Ctrl+Alt+T 已被其他程序占用，选中翻译可改用浏览器右键菜单。":
        "Ctrl+Alt+T is used by another program; use the browser right-click menu to translate selections.",
    "快捷键 Ctrl+Alt+D 已被其他程序占用，可用托盘菜单打开查词窗口。":
        "Ctrl+Alt+D is used by another program; open the dictionary from the tray menu.",
    "复制时查词": "Look up when copying",
    "双击取词": "Double-click lookup",
    "划选句子后显示“译”按钮": "Show translate button after selecting text",
    "启用 AI（联网）": "Enable AI (online)",
    "无操作 8 秒后自动收起": "Auto-hide after 8 s idle",
    "查词…（Ctrl+Alt+D）": "Look up… (Ctrl+Alt+D)",
    "翻译选中文字：Ctrl+Alt+T": "Translate selection: Ctrl+Alt+T",
    "查看历史": "History",
    "主题": "Theme",
    "深色": "Dark",
    "浅色": "Light",
    "开机自启": "Start with Windows",
    "退出": "Quit",
    "翻译成": "Translate into",
    "界面语言": "Interface language",
    "跟随系统": "System default",
    "复制查词开": "copy lookup on",
    "AI 开": "AI on",
    "完全离线": "fully offline",
    "无法修改开机自启设置：{err}": "Could not change the autostart setting: {err}",
    "未安装英文语音：设置 → 时间和语言 → 语音 → 添加语音 → English (United States)":
        "No English voice installed: Settings → Time & language → Speech → Add voices → English (United States)",
    "AI 已关闭（托盘菜单 → 启用 AI 可解释未收录的术语）。":
        "AI is off (tray menu → Enable AI to explain terms not in the dictionary).",
    "未设置环境变量 ANTHROPIC_API_KEY，AI 不可用。":
        "ANTHROPIC_API_KEY is not set, so AI is unavailable.",
    "译：{text}": "Tr: {text}",
    "AI 翻译": "AI translation",
    "整句翻译需要 AI。": "Translating sentences needs AI. ",
    "词库未收录": "Not in the dictionary",
    "ECDICT · Wiktionary · OEWN · Tatoeba   查词 {ms} ms · 渲染 {{render}} ms":
        "ECDICT · Wiktionary · OEWN · Tatoeba   lookup {ms} ms · render {{render}} ms",
    " · 离线": " · offline",
    "没有取到选中的文字。先选中一段文字，再按 Ctrl+Alt+T。":
        "No selected text found. Select some text first, then press Ctrl+Alt+T.",
    "词库文件路径": "path to the dictionary database",
    "找不到词库 {path}。\n源码运行时请先执行 python tools/download_data.py 和 python tools/build_dict.py。":
        "Dictionary database not found: {path}\nRun python tools/download_data.py and python tools/build_dict.py first.",
    "界面语言已切换，正在重启…": "Interface language changed - restarting…",
    "请在“系统设置 → 隐私与安全性 → 辅助功能”里允许 LiveDict（或运行它的终端 / Python），"
    "双击取词、划选翻译和快捷键才能使用。":
        "Allow LiveDict (or the Terminal / Python that runs it) in System Settings → Privacy & Security → "
        "Accessibility, so double-click lookup, the translate button and the shortcuts can work.",
    # ---- popup ----
    "后退（Alt+←）": "Back (Alt+←)",
    "查词…": "Look up…",
    "钉住（不自动收起）": "Pin (don't auto-hide)",
    "关闭（Esc）": "Close (Esc)",
    # ---- selection button ----
    "用实时词典翻译选中的文字": "Translate the selection with LiveDict",
    # ---- entry view ----
    "语境中的意思": "Meaning in this context",
    "你是不是要找": "Did you mean",
    "朗读原文（系统英文语音）": "Read aloud (system English voice)",
    "句中生词": "Rare words in the text",
    "查询 {w}": "Look up {w}",
    "← 还原自 {w}": "← from {w}",
    "大小写不一致，可能不是你要找的": "Different capitalization - may not be what you meant",
    "也是 {w} 的变形 →": "Also a form of {w} →",
    "英": "UK",
    "美": "US",
    "牛津3000": "Oxford 3000",
    "柯林斯 {stars}": "Collins {stars}",
    "搭配与短语": "Phrases",
    "同义 · 反义": "Synonyms · Antonyms",
    "同义词，查询 {w}": "Synonym - look up {w}",
    "反义词，查询 {w}": "Antonym - look up {w}",
    "双语例句": "Example sentences",
    "例句": "Example sentences",
    "英式": "UK",
    "美式": "US",
    "{name}真人发音（Wiktionary 录音，首次播放需联网，之后离线可用）":
        "{name} recording (Wiktionary; downloaded on first play, then works offline)",
    "没有英式录音和英式语音，用美式语音朗读": "No UK recording or UK voice; the US voice is used",
    "{name}发音（系统语音）": "{name} pronunciation (system voice)",
    "更多 {n} 条义项": "{n} more senses",
    # exam tags and word forms stored in the dictionary data
    "中考": "Zhongkao", "高考": "Gaokao", "考研": "Kaoyan",
    "复数": "plural", "过去式": "past", "过去分词": "past participle", "现在分词": "present participle",
    "三单": "3rd person sg.", "比较级": "comparative", "最高级": "superlative",
    # ---- AI sections ----
    "语境 · AI 翻译": "Context · AI translation",
    "正在翻译…": "Translating…",
    "匹配义项 {code}": "Matches sense {code}",
    "AI 解释": "AI explanation",
    "正在请求 AI 解释…": "Asking AI…",
    "{term} · 由 claude-haiku-5-5 生成，可能有误": "{term} · generated by claude-haiku-5-5, may contain errors",
    "是什么": "What",
    "用在哪": "Used in",
    "例子": "Example",
    # ---- AI errors / notes ----
    "API 密钥无效（401），请检查环境变量 ANTHROPIC_API_KEY。":
        "Invalid API key (401) - check the ANTHROPIC_API_KEY environment variable.",
    "当前密钥无权使用该模型（403）。": "This key is not allowed to use the model (403).",
    "找不到模型 {model}（404）。": "Model {model} not found (404).",
    "请求过于频繁或额度不足（429），请稍后再试。": "Rate limited or out of credit (429) - try again later.",
    "请求参数错误（400）：{msg}": "Bad request (400): {msg}",
    "Anthropic 服务暂时不可用，请稍后再试。": "The Anthropic service is temporarily unavailable - try again later.",
    "API 返回错误（HTTP {code}）。": "The API returned an error (HTTP {code}).",
    "AI 请求超时，请检查网络。离线词典不受影响。": "AI request timed out - check your network. Offline lookup still works.",
    "无法连接到 AI 服务（可能没有网络）。离线词典不受影响。":
        "Cannot reach the AI service (no network?). Offline lookup still works.",
    "AI 出现未知错误：{name}": "Unexpected AI error: {name}",
    "未设置环境变量 ANTHROPIC_API_KEY，AI 不可用。离线词典不受影响。":
        "ANTHROPIC_API_KEY is not set, so AI is unavailable. Offline lookup still works.",
    "模型拒绝回答这段内容。": "The model declined to answer this.",
    "输出过长，已截断。": "Output was too long and was cut off.",
    "AI 组件暂时无法加载（可能被 Windows 智能应用控制拦截），稍后会自动重试。离线词典不受影响。":
        "The AI component could not be loaded right now (Windows Smart App Control may be blocking it); "
        "it will be retried automatically. Offline lookup still works.",
    # ---- pronunciation ----
    "这个词没有英式录音，本机也没有英式语音，已用美式语音朗读。":
        "No UK recording for this word and no UK voice on this PC; used the US voice.",
    "真人录音下载失败，已改用系统语音。": "Could not download the recording; used the system voice.",
    # ---- history ----
    "刚刚": "just now",
    "{n} 分钟前": "{n} min ago",
    "{n} 小时前": "{n} h ago",
    "{n} 天前": "{n} d ago",
    "查词历史 · 实时词典": "History · LiveDict",
    "筛选单词或释义": "Filter words or meanings",
    "清空历史": "Clear history",
    "单击一行在词典窗口中查看。历史只保存在本机。": "Click a row to open it. History stays on this PC.",
    "{n} 条": "{n} entries",
    "确定清空全部查词历史吗？此操作不能撤销。": "Clear the whole lookup history? This cannot be undone.",
    "{when} · 查过 {n} 次": "{when} · looked up {n} times",
}

# Wiktionary sense tags: Chinese labels for the Chinese UI; the English UI shows the tag itself
SENSE_TAGS_ZH = {
    "computing": "计算机", "mathematics": "数学", "physics": "物理", "chemistry": "化学",
    "biology": "生物", "medicine": "医学", "law": "法律", "economics": "经济",
    "finance": "金融", "statistics": "统计", "linguistics": "语言学", "grammar": "语法",
    "programming": "编程", "software": "软件", "networking": "网络", "music": "音乐",
    "sports": "体育", "military": "军事", "business": "商务", "engineering": "工程",
    "electrical-engineering": "电气工程", "electronics": "电子", "telecommunications": "通信",
    "informal": "非正式", "formal": "正式", "slang": "俚语", "colloquial": "口语",
    "figuratively": "比喻", "derogatory": "贬义", "humorous": "幽默", "dated": "较旧",
    "transitive": "及物", "intransitive": "不及物", "US": "美式", "UK": "英式",
    "British": "英式", "ergative": "作格", "idiomatic": "习语", "literary": "文学"}


def sense_tag(tag: str) -> str:
    if _ui == "zh":
        return SENSE_TAGS_ZH.get(tag, tag)
    return tag.replace("-", " ")
