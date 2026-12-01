"""把 ECDICT + Wiktionary(kaikki) + Open English WordNet + Tatoeba 合并成一个 SQLite 词库。

用法：python tools/build_dict.py [--raw data/raw] [--out data/dict.db]
原始文件见 README 的“词库来源”。只读取数据，不执行其中任何内容。
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import sqlite3
import sys
import time
import zipfile
import zlib
from collections import defaultdict

from rapidfuzz import fuzz

csv.field_size_limit(10_000_000)

EC_TAGS = {"zk": "中考", "gk": "高考", "cet4": "CET4", "cet6": "CET6", "ky": "考研",
           "toefl": "TOEFL", "ielts": "IELTS", "gre": "GRE"}
EC_EXCHANGE = {"s": "复数", "p": "过去式", "d": "过去分词", "i": "现在分词",
               "3": "三单", "r": "比较级", "t": "最高级"}
WK_FORM_TAGS = [  # (tag 集合, 中文名)，按优先顺序匹配
    ({"plural"}, "复数"), ({"past", "participle"}, "过去分词"), ({"past"}, "过去式"),
    ({"present", "participle"}, "现在分词"), ({"third-person", "singular"}, "三单"),
    ({"comparative"}, "比较级"), ({"superlative"}, "最高级"),
]
POS_MAP = {  # 统一的词性标签
    "noun": "n.", "verb": "v.", "adj": "adj.", "adv": "adv.", "prep": "prep.",
    "conj": "conj.", "pron": "pron.", "intj": "int.", "det": "det.", "num": "num.",
    "article": "art.", "phrase": "phr.", "prep_phrase": "phr.", "abbrev": "abbr.",
    "name": "专名", "particle": "part.", "contraction": "缩约", "prefix": "前缀",
    "suffix": "后缀", "symbol": "符号",
    # ECDICT
    "n": "n.", "v": "v.", "vt": "v.", "vi": "v.", "a": "adj.", "ad": "adv.",
    "adj": "adj.", "adv": "adv.", "art": "art.", "interj": "int.", "int": "int.",
    "abbr": "abbr.", "num": "num.", "pron": "pron.", "prep": "prep.", "conj": "conj.",
    # OEWN
    "s": "adj.", "r": "adv.",
}
TECH_TAGS = {"computing", "programming", "software", "networking", "mathematics", "statistics",
             "engineering", "electronics", "telecommunications", "physics", "Internet"}
TECH_GLOSS = re.compile(r"\b(computer|computing|program|programs|software|code|server|network|"
                        r"database|algorithm|execute|executable|process|thread|data|file|command)\b", re.I)
SKIP_SENSE_TAGS = {"obsolete", "archaic", "rare", "nonstandard", "misspelling"}
FORM_ZH = re.compile(r"(的过去式|的过去分词|的现在分词|的复数|第三人称单数|的比较级|的最高级|的变形)")
EX_SKIP = re.compile(r"^(Near-)?(synonyms?|antonyms?|hyponyms?|hypernyms?|coordinate terms?|see also)\b", re.I)
WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")
WORD_VAL = re.compile(r'"word": "([^"\\]*)"')


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------- ECDICT ----------------
def load_ecdict(path):
    ec = {}
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            w = r["word"].strip()
            if not w or not (r["translation"] or r["definition"]):
                continue
            ec[w] = r
    return ec


def parse_ec_translation(text):
    """'n. 跑, 赛跑\\nvi. 跑' -> [['n.', 'vt.', '跑, 赛跑'], ...] 形如 [统一词性, 原标签, 文本]。"""
    out = []
    for line in text.replace("\\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^([a-z]{1,6})\.\s*(.*)$", line)
        if m and m.group(1) in POS_MAP:
            out.append([POS_MAP[m.group(1)], m.group(1) + ".", m.group(2)])
        else:
            m2 = re.match(r"^\[([^\]]+)\]\s*(.*)$", line)
            if m2:
                out.append(["", m2.group(1), m2.group(2)])   # [计] [网络] 等领域标签
            else:
                out.append(["", "", line])
    return out


def parse_exchange(s):
    d = {}
    for part in (s or "").split("/"):
        if ":" in part:
            k, v = part.split(":", 1)
            d[k] = v
    return d


# ---------------- OEWN ----------------
def load_oewn(path):
    z = zipfile.ZipFile(path)
    entries, synsets = {}, {}
    for name in z.namelist():
        data = json.loads(z.read(name))
        if name.startswith("entries-"):
            entries.update(data)
        elif name.endswith(".json"):
            synsets.update(data)
    return entries, synsets


def _ex_text(e):
    return e if isinstance(e, str) else (e.get("text") or "")


def oewn_sense_word(sense_id):
    return sense_id.split("%", 1)[0].replace("_", " ")


# ---------------- Wiktionary ----------------
def simplify_zh(word):
    # "範式 /范式" -> "范式"
    return word.split("/")[-1].strip() if "/" in word else word.strip()


_HAN = re.compile(r"[一-鿿]")


def is_zh_lang(t):
    return (t.get("lang") in ("Chinese Mandarin", "Chinese") and t.get("word")
            and _HAN.search(t["word"]) is not None)


def pick_sounds(sounds):
    uk = us = None
    for s in sounds or []:
        ipa = s.get("ipa")
        if not ipa:
            continue
        tags = set(s.get("tags", []))
        if not uk and tags & {"UK", "Received-Pronunciation", "British"}:
            uk = ipa
        if not us and tags & {"US", "General-American"}:
            us = ipa
    return uk, us


COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"


def pick_audio(sounds):
    """真人录音（Wikimedia Commons）：返回 {"uk": 相对路径, "us": 相对路径}，只存 COMMONS 之后的部分。"""
    out = {}
    for s in sounds or []:
        url = s.get("mp3_url") or ""
        if not url.startswith(COMMONS):
            continue
        tags = {t.lower() for t in s.get("tags", [])}
        name = (s.get("audio") or "").lower()
        if tags & {"uk", "received-pronunciation", "british", "england", "southern-england"}                 or name.startswith(("en-uk-", "en-gb-")):
            key = "uk"
        elif tags & {"us", "general-american", "california", "new-york", "canada"} or name.startswith("en-us-"):
            key = "us"
        else:
            continue                                # 澳式、印度等口音不放进英/美按钮
        out.setdefault(key, url[len(COMMONS):])
    return out


def compact_wk(d):
    """把一条 kaikki 词条压缩成需要的字段。"""
    pos = POS_MAP.get(d.get("pos", ""), d.get("pos", ""))
    senses = []
    entry_tr = [t for t in d.get("translations", []) if is_zh_lang(t)]
    for s in d.get("senses", []):
        tags = set(s.get("tags", []))
        gl = s.get("glosses") or []
        if not gl:
            continue
        form_of = bool(s.get("form_of") or s.get("alt_of")) or "form-of" in tags
        if tags & SKIP_SENSE_TAGS:
            continue
        exs = []
        for e in s.get("examples", []):
            t = (e.get("text") or "").strip()
            if not t or EX_SKIP.match(t) or len(t) > 180:
                continue
            # 跳过 1900 年以前的古旧引文
            y = re.match(r"\s*(\d{4})", e.get("ref") or "")
            if y and int(y.group(1)) < 1900:
                continue
            exs.append((0 if e.get("type") == "example" else 1, len(t), t))
        exs = [t for _, _, t in sorted(exs)[:2]]
        zh = []
        for t in s.get("translations", []):
            if is_zh_lang(t):
                w = simplify_zh(t["word"])
                if w not in zh:
                    zh.append(w)
        label = [x for x in s.get("tags", []) if x not in ("form-of", "alt-of")][:3]
        cats = " ".join(c.get("name", "") for c in s.get("categories", []) if isinstance(c, dict))
        topics = list(s.get("topics") or [])
        if "computing" not in topics and re.search(r"\b(Computing|Programming|Software)\b", cats):
            topics.append("computing")
        s = dict(s, topics=topics)
        tech = bool(set(topics) & TECH_TAGS) or bool(TECH_GLOSS.search(gl[-1]))
        senses.append({"g": gl[-1], "ex": exs, "zh": zh[:4], "fo": form_of, "tech": tech,
                       "syn": [x["word"] for x in s.get("synonyms", [])][:6],
                       "ant": [x["word"] for x in s.get("antonyms", [])][:4],
                       "tag": label + (s.get("topics") or [])[:2]})
    # 词条级中文翻译：按 sense 描述与释义的相似度对齐
    for t in entry_tr:
        if not senses:
            break
        hint = t.get("sense") or ""
        best = max(range(len(senses)), key=lambda i: fuzz.token_set_ratio(hint, senses[i]["g"]))
        w = simplify_zh(t["word"])
        if w not in senses[best]["zh"]:
            senses[best]["zh"].append(w)
    uk, us = pick_sounds(d.get("sounds"))
    forms = []
    for f in d.get("forms", []):
        tags = set(f.get("tags", []))
        if tags & {"table-tags", "inflection-template", "romanization"}:
            continue
        if f.get("form", "").startswith(("more ", "most ")):
            continue
        for need, zh in WK_FORM_TAGS:
            if need <= tags:
                forms.append([zh, f["form"]])
                break
    return {
        "pos": pos, "uk": uk, "us": us, "au": pick_audio(d.get("sounds")), "senses": senses, "forms": forms,
        "derived": [x["word"] for x in d.get("derived", []) if " " in x.get("word", "")][:20],
        "syn": [x["word"] for x in d.get("synonyms", [])][:8],
        "ant": [x["word"] for x in d.get("antonyms", [])][:6],
    }


def load_wiktionary(path, wanted):
    wk = defaultdict(list)
    n = kept = 0
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            n += 1
            if n % 200000 == 0:
                log(f"  wiktionary {n} 行，保留 {kept}")
            # 先用正则粗筛（行里任意一个 "word" 值在收录范围内才解析），避免解析全部 150 万行
            if not any(m in wanted for m in WORD_VAL.findall(line)):
                continue
            d = json.loads(line)
            w = d.get("word")
            if d.get("lang_code") != "en" or w not in wanted:
                continue
            c = compact_wk(d)
            if c["senses"] or c["forms"]:
                wk[w].append(c)
                kept += 1
    log(f"  wiktionary 共 {n} 行，保留 {kept} 条")
    return wk


# ---------------- Tatoeba ----------------
def load_tatoeba(path):
    z = zipfile.ZipFile(path)
    pairs = []
    for line in z.read("cmn.txt").decode("utf-8").splitlines():
        p = line.split("\t")
        if len(p) >= 2 and 15 <= len(p[0]) <= 110:
            pairs.append((p[0], p[1]))
    return pairs


# ---------------- 词形还原表 ----------------
def build_lemmas(ec, lemma_txt, oewn_entries):
    lem = {}

    def add(form, base):
        form, base = form.strip(), base.strip()
        if form and base and form.lower() != base.lower() and "'" not in form:
            lem.setdefault(form.lower(), base)

    with open(lemma_txt, encoding="utf-8") as f:
        for line in f:
            if line.startswith(";") or "->" not in line:
                continue
            left, right = line.split("->", 1)
            base = left.split("/")[0]
            for form in right.split(","):
                add(form, base)
    for w, r in ec.items():
        ex = parse_exchange(r["exchange"])
        if "0" in ex:
            add(w, ex["0"])
        for k in "spdi3rt":
            if k in ex:
                for form in ex[k].split(","):
                    add(form, w)
    for w, poses in oewn_entries.items():
        for p in poses.values():
            for form in p.get("form", []):
                add(form, w)
    return lem


# ---------------- 合并 ----------------
def merge_entry(word, ecr, wk_list, oe_entry, synsets, phrases, sents, ec):
    e = {"w": word}
    ph = {}
    zh_lines = []
    tags, frq, bnc, collins, oxford = [], 0, 0, 0, False
    forms = []
    if ecr:
        ph["x"] = ecr["phonetic"] or None
        zh_lines = parse_ec_translation(ecr["translation"])
        tags = [EC_TAGS[t] for t in ecr["tag"].split() if t in EC_TAGS]
        frq, bnc = int(ecr["frq"] or 0), int(ecr["bnc"] or 0)
        collins = int(ecr["collins"] or 0)
        oxford = ecr["oxford"] == "1"
        ex = parse_exchange(ecr["exchange"])
        for k, zh in EC_EXCHANGE.items():
            if k in ex:
                forms.append([zh, ex[k]])
        if "0" in ex and ex["0"].lower() != word.lower():
            e["base"] = ex["0"]
    audio = {}
    for c in wk_list:
        ph.setdefault("uk", c["uk"]) if c["uk"] else None
        ph.setdefault("us", c["us"]) if c["us"] else None
        for k, v in c.get("au", {}).items():
            audio.setdefault(k, v)
    if audio:
        e["au"] = audio
    if oe_entry:
        for p in oe_entry.values():
            for pr in p.get("pronunciation", []):
                v = "/" + pr["value"] + "/"
                if pr.get("variety") == "GB":
                    ph.setdefault("uk", v)
                elif pr.get("variety") == "US":
                    ph.setdefault("us", v)
    if not forms:
        seen = set()
        for c in wk_list:
            for zh, f in c["forms"]:
                if zh not in seen:
                    seen.add(zh)
                    forms.append([zh, f])

    # 义项：按词性分组；Wiktionary 优先，没有时用 WordNet
    groups: dict[str, list] = {}
    syn, ant = [], []
    for c in wk_list:
        g = groups.setdefault(c["pos"], [])
        for k, s in enumerate(c["senses"]):
            # 每个词性保留前 20 条；之后只补技术领域义项（如 run 的“运行程序”），总数不超过 30
            if len(g) >= 30:
                break
            if len(g) >= 20 and not s.get("tech"):
                continue
            g.append({"en": s["g"], "zh": s["zh"], "ex": s["ex"], "tag": s["tag"], "fo": s["fo"]})
            syn += s["syn"]
            ant += s["ant"]
        syn += c["syn"]
        ant += c["ant"]
    wn_syn = []
    if oe_entry:
        for p, pdata in oe_entry.items():
            pos = POS_MAP.get(p, p)
            use_wn = not any(not s["fo"] for s in groups.get(pos, []))
            for i, s in enumerate(pdata.get("sense", [])):
                ss = synsets.get(s["synset"])
                if not ss:
                    continue
                if i < 3:
                    wn_syn += [m for m in ss.get("members", []) if m.lower() != word.lower()]
                ant += [oewn_sense_word(a) for a in s.get("antonym", [])]
                if use_wn:
                    g = groups.setdefault(pos, [])
                    if len(g) < 10:
                        g.append({"en": "; ".join(ss.get("definition", [])),
                                  "zh": [], "ex": [_ex_text(x) for x in ss.get("example", [])][:2],
                                  "tag": [], "fo": False, "src": "wn"})
    # 去掉“只是变形”的义项（如 ran: simple past of run），除非整组只有这些
    for pos, g in list(groups.items()):
        real = [s for s in g if not s["fo"]]
        groups[pos] = real or g[:2]

    def dedupe(xs, n):
        out, seen = [], {word.lower()}
        for x in xs:
            k = x.lower()
            if k not in seen:
                seen.add(k)
                out.append(x)
        return out[:n]

    # 组的顺序：先按 ECDICT 中文释义里词性出现的顺序（大致即常用程度）
    order = []
    for p, _, _ in zh_lines:
        if p and p not in order:
            order.append(p)
    for p in groups:
        if p not in order:
            order.append(p)
    e["ph"] = {k: v for k, v in ph.items() if v}
    e["tags"] = tags
    e["frq"], e["bnc"], e["collins"], e["oxford"] = frq, bnc, collins, oxford
    e["forms"] = forms
    e["zh"] = zh_lines
    e["en_def"] = (ecr["definition"].replace("\\n", "\n") if ecr else "")
    e["groups"] = [[p, groups.get(p, [])] for p in order]
    e["syn"] = dedupe(syn + wn_syn, 10)
    e["ant"] = dedupe(ant, 6)

    # 搭配/短语
    phr = []
    cand = []
    for c in wk_list:
        cand += c["derived"]
    cand += phrases.get(word.lower(), [])
    seen = set()
    for p in cand:
        k = p.lower()
        if k in seen or k == word.lower():
            continue
        seen.add(k)
        r = ec.get(p) or ec.get(k)
        zh = ""
        if r and r["translation"]:
            first = parse_ec_translation(r["translation"])
            zh = first[0][2] if first else ""
            zh = re.split(r"[,，;；]", zh)[0][:24]
        phr.append((0 if zh else 1, len(p), p, zh))
    e["phr"] = [[p, zh] for _, _, p, zh in sorted(phr)[:8]]
    e["sent"] = sents
    # “单薄”词条：没有真正的义项，中文释义也只是“某词的过去式”之类，查询时应跳到原形
    has_real_sense = any(not s["fo"] for _, g in e["groups"] for s in g)
    pos_lines = [t for p, _, t in zh_lines if p]
    zh_only_forms = all(FORM_ZH.search(t) for t in pos_lines) if pos_lines else True
    thin = not has_real_sense and zh_only_forms
    return e, thin


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--out", default="data/dict.db")
    args = ap.parse_args()
    raw = args.raw
    t0 = time.time()

    log("读取 ECDICT…")
    ec = load_ecdict(os.path.join(raw, "ecdict.csv"))
    log(f"  {len(ec)} 条")
    log("读取 Open English WordNet…")
    oe_entries, synsets = load_oewn(os.path.join(raw, "oewn-json.zip"))
    log(f"  {len(oe_entries)} 词，{len(synsets)} 同义词集")

    # 收录范围：ECDICT 中有词频/标签/柯林斯/牛津标记的“常用词”，以及 WordNet 词条，
    # 再加 ECDICT 其余词条（只有中文释义，不再关联 Wiktionary，以控制体积）
    def common(r):
        return int(r["frq"] or 0) > 0 or int(r["bnc"] or 0) > 0 or r["tag"] or r["collins"] or r["oxford"] == "1"

    oe_words = {w.replace("_", " ") for w in oe_entries}
    rich = {w for w, r in ec.items() if common(r)} | oe_words
    log(f"关联 Wiktionary 的词：{len(rich)}")
    log("读取 Wiktionary（约 5–10 分钟）…")
    wk = load_wiktionary(os.path.join(raw, "kaikki-en.jsonl.gz"), rich)

    log("读取 Tatoeba 句对…")
    pairs = load_tatoeba(os.path.join(raw, "cmn-eng.zip"))
    log("构建词形还原表…")
    lemmas = build_lemmas(ec, os.path.join(raw, "lemma.en.txt"), oe_entries)
    log(f"  {len(lemmas)} 个变形")

    # Tatoeba：按词（还原后）建索引，每词保留最短的 3 句
    sent_idx = defaultdict(list)
    for i, (en, _) in enumerate(pairs):
        for tok in set(WORD_RE.findall(en.lower())):
            base = lemmas.get(tok, tok).lower()
            sent_idx[base].append(i)
    # ECDICT 中的多词短语，按首词/各实词建索引
    phrases = defaultdict(list)
    for w, r in ec.items():
        if " " in w and r["translation"] and 2 <= len(w.split()) <= 4 and re.fullmatch(r"[A-Za-z' -]+", w):
            for tok in w.lower().split():
                if len(tok) > 2:
                    phrases[lemmas.get(tok, tok).lower()].append(w)

    if os.path.exists(args.out):
        os.remove(args.out)
    db = sqlite3.connect(args.out)
    db.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE words(word TEXT PRIMARY KEY, key TEXT NOT NULL, rank INTEGER,
                           common INTEGER, thin INTEGER, data BLOB) WITHOUT ROWID;
        CREATE TABLE lemma(form TEXT PRIMARY KEY, base TEXT) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    """)
    all_words = set(ec) | oe_words
    log(f"合并并写入 {len(all_words)} 个词条…")
    rows = []
    n = 0
    for w in all_words:
        ecr = ec.get(w)
        wl = w.lower()
        ids = sorted(sent_idx.get(wl, []), key=lambda i: len(pairs[i][0]))[:3] if " " not in w else []
        sents = [list(pairs[i]) for i in ids]
        oe = oe_entries.get(w.replace(" ", "_")) or oe_entries.get(w)
        e, thin = merge_entry(w, ecr, wk.get(w, []), oe, synsets,
                              phrases if w in rich else {}, sents, ec)
        frq = e["frq"] or e["bnc"]
        rank = frq if frq > 0 else 10_000_000
        is_common = 1 if (w in rich and " " not in w) else 0
        blob = zlib.compress(json.dumps(e, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)
        rows.append((w, wl, rank, is_common, 1 if thin else 0, blob))
        n += 1
        if len(rows) >= 20000:
            db.executemany("INSERT INTO words VALUES(?,?,?,?,?,?)", rows)
            rows.clear()
            log(f"  {n}")
    db.executemany("INSERT INTO words VALUES(?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO lemma VALUES(?,?)", lemmas.items())
    db.executemany("INSERT INTO meta VALUES(?,?)", [
        ("built", time.strftime("%Y-%m-%d %H:%M")),
        ("sources", "ECDICT (MIT); Wiktionary via kaikki.org (CC BY-SA 4.0); "
                    "Open English WordNet 2025 (CC BY 4.0, Princeton WordNet License); "
                    "Tatoeba via manythings.org (CC BY 2.0 FR)"),
    ])
    db.execute("CREATE INDEX words_key ON words(key, rank)")
    db.commit()
    db.execute("VACUUM")
    db.close()
    log(f"完成：{args.out}，{os.path.getsize(args.out) / 1e6:.1f} MB，用时 {time.time() - t0:.0f} 秒")


if __name__ == "__main__":
    sys.exit(main())
