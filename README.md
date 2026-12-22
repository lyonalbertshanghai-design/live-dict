# LiveDict

[![CI](https://github.com/lyonalbertshanghai-design/live-dict/actions/workflows/ci.yml/badge.svg)](https://github.com/lyonalbertshanghai-design/live-dict/actions/workflows/ci.yml)

**An offline pop-up English dictionary for Windows and macOS (beta), with optional AI translation into 20 languages.**
Double-click any English word in almost any app and its dictionary entry pops up in the corner of the screen.
Select a sentence and click **译** to translate it.

[中文说明](#中文说明)

<p align="center">
  <img src="docs/demo.gif" alt="Select a sentence, click the 译 button, and the translation pops up" width="820">
</p>

<p align="center">
  <img src="docs/entry.png" alt="Offline dictionary entry for 'ephemeral'" width="400">
  &nbsp;
  <img src="docs/explain.png" alt="AI explanation for a term the dictionary does not know (LoRA)" width="400">
</p>
<p align="center"><sub>Left: an offline entry. Right: a term the dictionary doesn't know, explained by AI.
Images are rendered by <code>tools/make_demo.py</code>; the AI text is real model output.</sub></p>

## Features

- **Double-click lookup, everywhere** — browsers, PDF readers, Word, email, the Claude desktop app, terminals.
  Text is read through Windows UI Automation / the macOS Accessibility API, so the clipboard is not touched and no keys are sent.
- **Full offline dictionary** (~94,000 common words, 778,000 entries in total) built from ECDICT, Wiktionary,
  Open English WordNet and Tatoeba: UK/US phonetics, senses grouped by part of speech with Chinese and English side by side,
  examples, inflections, phrases, synonyms/antonyms you can click, exam tags and word frequency.
  Lemmatization (*paradigms* → *paradigm*, *ran* → *run*), spelling suggestions, search box with completion.
  Lookups take a few milliseconds.
- **Pronunciation** — real human recordings from Wiktionary (UK/US, ~39,000 words; downloaded once, then cached),
  falling back to the system's English voice.
- **Sentence translation (optional, uses AI)** — drag-select or triple-click English and a small **译** button appears;
  or press **Ctrl+Alt+T** in any app; or right-click → *用实时词典翻译* in Edge/Chrome with the bundled extension.
  Shows the original text, the translation, and the rare words in it.
- **In-context meaning (optional, uses AI)** — for a word inside a sentence, AI picks the matching dictionary sense and highlights it.
- **Terms the dictionary doesn't know** (*kubernetes*, *LoRA*) and words in other languages are explained by AI, clearly labelled.
- **Paper abbreviations** (*SR*, *SPL*, *VLM*, *HM3D*): double-clicking an all-caps abbreviation always gets an AI explanation that uses
  the surrounding paragraph and the document title, so *SR* in a navigation paper comes out as *Success Rate*, not *senior*.
- Handles pages whose text has no real spaces (papers converted from PDF): `spanning1,156tasks` → `spanning 1,156 tasks`.
- **Multilingual** — choose what to translate into (tray → *Translate into*: Chinese, English, Japanese, Korean, Spanish,
  French, German, Portuguese, Russian, Arabic, Hindi, … 20 languages). Text in *any* language can be translated or explained by AI.
  The offline dictionary is English: Chinese users see Chinese and English side by side, everyone else sees English definitions.
- Interface in English or Chinese (follows the system language; tray → *Interface language*).
- Dark and light themes, history window, global hotkeys, autostart.

## AI is optional and uses *your own* API key

Everything except sentence translation, in-context meaning and term explanations works fully offline and is free.

The AI features call **Claude Haiku 5.5** through the Anthropic API with **your own key** — this project never ships a key.
Set it as an environment variable (never in a file):

```powershell
setx ANTHROPIC_API_KEY "sk-ant-..."     # Windows: takes effect on the next AI request, no restart needed
```

```bash
echo 'export ANTHROPIC_API_KEY="sk-ant-..."' >> ~/.zshrc    # macOS: LiveDict reads it from your login shell
```

Get a key at <https://console.anthropic.com>. Typical cost with Claude Haiku 5.5 ($0.10 / $0.50 per million input/output tokens):

| Action | Approx. cost |
|---|---|
| Explain one unknown term | ~$0.0002 |
| Pick the sense of a word in a sentence | ~$0.0001–0.0003 |
| Translate a paragraph (~170 words) | ~$0.0003–0.0005 |

So $1 covers a few thousand translations. Results are cached locally, so the same text is never paid for twice.
Turn AI off from the tray menu (*启用 AI（联网）*) to stay completely offline. You can also set a monthly spend limit in the Anthropic Console.

**What is sent where**
- To Anthropic (only when AI is on): the selected word/sentence (up to 1,200 characters) and, for in-context meaning, the dictionary senses of that word.
  When explaining a term you double-clicked, also up to ~1,000 characters of the paragraph around it and the window title (usually the paper's title).
  Selections that look like API keys, passwords or tokens are never sent.
- To upload.wikimedia.org (only when AI is on, i.e. not in offline mode): requests for pronunciation recordings of words you play.
- The browser extension only talks to the dictionary on `127.0.0.1`, using a random token that web pages cannot read.
- History, the AI cache and the log stay on your computer: `%APPDATA%\LiveDict\` on Windows,
  `~/Library/Application Support/LiveDict/` on macOS.

## Install on Windows (10/11, Python 3.10+)

```powershell
git clone https://github.com/lyonalbertshanghai-design/live-dict.git
cd live-dict
pip install -r requirements.txt
python tools/download_data.py     # one time: downloads ~615 MB of dictionary sources into data/raw/
python tools/build_dict.py        # one time: builds data/dict.db (~275 MB, 1–2 minutes)
python tools/make_shortcuts.py    # optional: 'LiveDict' shortcuts on the desktop and in the Start menu
pythonw run.pyw                   # start (no console window); a tray icon appears
```

After building, `data/raw/` can be deleted. Quit from the tray icon's menu → *退出* (*Quit*).

**Opening it:** click the *LiveDict* shortcut (desktop or Start menu: press Win, type LiveDict). If it is already
running, the shortcut just brings up the dictionary window; if not, it starts it and shows the window.

`run.pyw` starts a small watchdog that runs the dictionary and restarts it automatically if it ever exits
unexpectedly (it gives up after 8 crashes in 10 minutes). Quitting from the tray really quits.
When started from a terminal or editor, the watchdog first detaches from that program's job object, so closing
the terminal does not take LiveDict down with it. Errors and crash tracebacks are written to `%APPDATA%\LiveDict\livedict.log`.
To start with Windows: tray menu → *开机自启* (writes `HKCU\...\Run\LiveDict`; uncheck to remove).

### Browser extension (optional, for right-click translation)

1. Open `edge://extensions` (or `chrome://extensions`) and turn on **Developer mode**.
2. Click **Load unpacked** and choose the `browser-extension` folder of this repository.

Works on web pages and on PDFs opened in the browser. The dictionary must be running.

### Packaged .exe (optional)

```powershell
pip install pyinstaller
python tools/package.py           # output in dist\LiveDict\ (~375 MB including the dictionary)
```

Note: with Windows 11 **Smart App Control** turned on, an unsigned `LiveDict.exe` is blocked silently.
Running from source with `pythonw run.pyw` is not affected (pythonw.exe is signed), which is why it is the recommended way.

## Install on macOS (beta, Python 3.10+)

```bash
git clone https://github.com/lyonalbertshanghai-design/live-dict.git
cd live-dict
sh tools/install_mac.sh
```

The script makes a private Python environment (`.venv`), downloads and builds the dictionary (one time, ~615 MB),
creates `~/Applications/LiveDict.app` and opens it. It can be run again at any time; finished steps are skipped.
The Python that comes with macOS (3.9) is too old: if you have no newer one, the script tells you where to get it.

LiveDict runs in the **menu bar** (no Dock icon). The first time, macOS asks for the **Accessibility** permission:
click *Open System Settings* and switch on **LiveDict** (**Privacy & Security → Accessibility**). Without it the offline
dictionary and the search window still work, but double-click lookup, the **译** button and the shortcuts can't see
other apps. If you start it from Terminal instead (`.venv/bin/python run.pyw --show`), the permission belongs to Terminal.

**Opening it:** Spotlight or Launchpad → *LiveDict*. If it is already running, this brings up the dictionary window.
Start at login: menu bar icon → *开机自启* (writes `~/Library/LaunchAgents/com.github.livedict.plist`).

On macOS the shortcuts are **⌃⌥D** (dictionary window) and **⌃⌥T** (translate the selection); simulated copying uses
**⌘C**. Pronunciation uses the built-in voices (British and American English) and `afplay` for the recordings.

If you move the folder, run `.venv/bin/python tools/make_shortcuts.py` to make the app again. macOS then sees a new app:
remove the old LiveDict from the Accessibility list and allow it again. To uninstall: quit LiveDict, then delete
`~/Applications/LiveDict.app`, the folder, and `~/Library/Application Support/LiveDict`.

Every push is tested on GitHub's macOS machines (Apple silicon) with real mouse clicks and key presses: the install
script, opening the app and opening it again, the permission request, ⌃⌥D, and double-clicking words in TextEdit and in a
Chrome page. Not tested yet: Intel Macs, Safari, Edge, Preview and other PDF readers, and AI requests from a Mac. If
something doesn't work, please open an issue and attach `~/Library/Application Support/LiveDict/livedict.log`.

## Usage

| Action | What happens |
|---|---|
| Double-click an English word | Dictionary entry pops up (bottom-right, stays until closed) |
| Drag-select / triple-click a sentence → click **译** | Translation page |
| Select text → **Ctrl+Alt+T** (Mac: ⌃⌥T) | Translation page (any app, e.g. email) |
| Right-click selection in Edge/Chrome → *用实时词典翻译* | Translation page |
| **Ctrl+Alt+D** (Mac: ⌃⌥D) | Show/hide the dictionary window with the search box |
| Click a phrase / synonym / suggestion | Jump to that entry; **Alt+←** goes back |
| 🔊 | Play pronunciation; on the translation page, read the whole text aloud |

Copy-to-lookup is off by default (it fires too often in editors and terminals) and can be enabled from the tray menu.
Simulated Ctrl+C is used only as a fallback in PDF readers, browsers, mail and Office apps that don't expose their selection —
never in terminals or code editors, and your clipboard is restored right after.

## Tests

```powershell
python tests/test_textfilter.py              # unit tests for text filtering
python tests/smoke_platform.py               # whole app on a tiny fixture dictionary (Windows + macOS, run by CI)
python tests/mac_app_check.py                # macOS: the installed app with real clicks and key presses (run by CI)
python tests/check_dict.py                   # sample entries and lookup times
python tests/smoke_ui.py <out_dir> dark      # UI screenshots (temporarily uses the clipboard)
python tests/smoke_ai.py <out_dir> dark ok   # AI sections with a mocked AI (no network)
python tests/smoke_history.py <out_dir>      # history window and hotkey
python tests/live_api_check.py               # real API call - costs a fraction of a cent
```

## Project layout

- `run.pyw`, `livedict/supervisor.py` — watchdog that keeps the dictionary running
- `livedict/selection_win.py`, `livedict/selection_mac.py` — double-click / drag-select detection and reading the
  selection (Windows: mouse hook + UI Automation; macOS: NSEvent + Accessibility API)
- `livedict/hotkey_win.py`, `livedict/hotkey_mac.py`, `livedict/mac_util.py` — global shortcuts, macOS helpers
- `livedict/app.py` — entry point, tray menu, wiring, error log
- `livedict/selbutton.py` — the floating **译** button
- `livedict/popup.py`, `livedict/entryview.py`, `livedict/aiview.py`, `livedict/theme.py` — the pop-up window
- `livedict/dictdb.py` — lookup, lemmatization, completion, spelling suggestions
- `livedict/segment.py` — re-inserts spaces into glued text
- `livedict/llm.py`, `livedict/cache.py` — Claude API calls (streaming) and the local result cache
- `livedict/i18n.py`, `livedict/langid.py` — interface strings / target languages, and rough language detection
- `livedict/tts.py` — recordings and system voice
- `livedict/bridge.py`, `browser-extension/` — right-click translation from the browser (localhost only)
- `tools/download_data.py`, `tools/build_dict.py`, `tools/package.py` — data download, dictionary build, packaging
- `tools/make_shortcuts.py` — creates the desktop / Start menu shortcuts (Windows) or LiveDict.app (macOS)
- `tools/install_mac.sh` — one-command install on macOS
- `tools/make_demo.py` — renders the README images offscreen (`docs/`)

## Data sources and licenses

The code is MIT-licensed (see `LICENSE`). The dictionary data is downloaded by you and keeps its own licenses —
see `THIRD_PARTY_NOTICES.txt`:

| Source | Used for | License |
|---|---|---|
| [ECDICT](https://github.com/skywind3000/ECDICT) | Chinese meanings, phonetics, inflections, exam tags, COCA/BNC frequency | MIT |
| [Wiktionary](https://en.wiktionary.org) via [kaikki.org](https://kaikki.org) | Senses, examples, phrases, UK/US IPA, recordings | CC BY-SA 4.0 |
| [Open English WordNet 2025](https://github.com/globalwordnet/english-wordnet) | English definitions, synonyms/antonyms | CC BY 4.0 |
| [Tatoeba](https://tatoeba.org) via [manythings.org](https://www.manythings.org/anki/) | English–Chinese example sentences | CC BY 2.0 FR |

---

## 中文说明

Windows 和 Mac（测试版）上的离线英语词典（中文用户看中英对照），翻译功能可选，由 AI 提供，可以翻译成 20 种语言。在几乎任何程序里双击英文单词，屏幕右下角就会弹出词条；划选一句话后点“译”就能翻译。

- **多语言**：托盘菜单“翻译成”可选 20 种语言（中文、英语、日语、韩语、西班牙语、法语、德语、俄语、阿拉伯语等）；任何语言的文字都能用 AI 翻译或解释。界面有中文和英文两种，默认跟随系统语言。
- **离线词典**：收录约 9.4 万常用词（总计 77.8 万条），每条有英美音标和真人发音、中英对照的义项、例句、词形变化、短语、同义词和反义词、考试标签和词频；支持词形还原、拼写建议和搜索补全。
- **取词方式**：双击单词；划选或三击句子后点“译”；选中后按 Ctrl+Alt+T；或在 Edge/Chrome 里右键选择“用实时词典翻译”（需要安装 `browser-extension` 扩展）。
- **论文缩写**：双击 SR、SPL、VLM 这类全大写缩写时，AI 会结合所在段落和文档标题解释它在这篇论文里的意思（会把这段上下文和窗口标题一起发给 AI）。
- **AI 是可选的**：整句翻译、语境义项匹配、生词解释这三项需要联网，用的是**你自己的** Anthropic API 密钥（环境变量 `ANTHROPIC_API_KEY`，本项目不附带任何密钥）。费用很低，翻译一段话约 0.0003–0.0005 美元，1 美元能翻译几千次；同样的内容会缓存在本地，不会重复收费。在托盘菜单里关闭 AI 就完全离线、免费。
- **怎么打开**：点桌面或开始菜单里的“LiveDict”（按 Win 键输入 LiveDict）。已经在运行时，点它只会弹出查词窗口。快捷方式用 `python tools/make_shortcuts.py` 创建。
- **一直可用**：`run.pyw` 会启动一个看门狗，词典意外退出时自动重启；托盘里选“退出”才真正退出。错误记录在 `%APPDATA%\LiveDict\livedict.log`。
- **Mac 版（测试版）**：下载本仓库后运行 `sh tools/install_mac.sh`，会自动装好依赖、生成词库并创建 `LiveDict.app`。它在菜单栏运行；第一次打开时按系统提示，在“系统设置 → 隐私与安全性 → 辅助功能”里打开 LiveDict。之后从聚焦搜索或启动台打开，快捷键是 ⌃⌥D / ⌃⌥T。每次更新都会在 GitHub 的 Mac 上用真实的点击和按键测试（安装、打开、TextEdit 和 Chrome 里双击查词）；Intel 芯片的 Mac、Safari、Edge、PDF 阅读器和 AI 请求还没在 Mac 上测过，有问题欢迎提 issue。
- **安装（Windows）**：见上面的 *Install on Windows*。依次运行 `download_data.py`（下载约 615 MB 原始数据）、`build_dict.py`（生成约 275 MB 的词库），最后运行 `pythonw run.pyw`。
- **注意**：Windows 11 开启“智能应用控制”后，会拦截未签名的 `LiveDict.exe`，所以推荐从源码运行。
