"""A tiny dictionary database with the same schema as data/dict.db, for tests and CI (the real one is built
from ~615 MB of downloads). Entries are hand-written and only exercise the data format."""
from __future__ import annotations

import json
import sqlite3
import zlib

ENTRIES = [
    {"w": "ephemeral", "ph": {"uk": "/ɪˈfem(ə)rəl/", "us": "/əˈfem(ə)rəl/"}, "tags": ["CET6", "TOEFL"], "frq": 14116,
     "forms": [["复数", "ephemerals"]], "zh": [["adj.", "", "短暂的，短命的"]],
     "groups": [["adj.", [{"en": "Lasting for a short period of time.", "zh": ["短暂的"], "ex": [], "tag": []}]]],
     "phr": [["ephemeral fever", "短暂热"]], "syn": ["transient"], "ant": ["permanent"], "sent": []},
    {"w": "paradigm", "ph": {"us": "/ˈpærəˌdaɪm/"}, "tags": ["CET6"], "frq": 7900,
     "forms": [["复数", "paradigms"]], "zh": [["n.", "", "范例，范式"]],
     "groups": [["n.", [{"en": "A model or example.", "zh": ["范式"], "ex": [], "tag": []}]]],
     "phr": [], "syn": ["model"], "ant": [], "sent": [["A new paradigm.", "一种新范式。"]]},
    {"w": "run", "ph": {"us": "/rʌn/"}, "tags": [], "frq": 202, "forms": [["过去式", "ran"]], "zh": [["v.", "", "跑；运行"]],
     "groups": [["v.", [{"en": "To move quickly on foot.", "zh": ["跑"], "ex": [], "tag": []},
                        {"en": "To execute a program.", "zh": ["运行"], "ex": [], "tag": ["computing"]}]]],
     "phr": [], "syn": [], "ant": [], "sent": []},
    {"w": "the", "frq": 1, "groups": [["art.", [{"en": "Definite article.", "zh": ["这"], "ex": [], "tag": []}]]],
     "zh": [], "tags": []},
    {"w": "model", "frq": 900, "groups": [["n.", [{"en": "A representation.", "zh": ["模型"], "ex": [], "tag": []}]]],
     "zh": [], "tags": []},
]
LEMMAS = {"paradigms": "paradigm", "ran": "run", "running": "run", "ephemerals": "ephemeral"}


def build(path: str) -> str:
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE words(word TEXT PRIMARY KEY, key TEXT NOT NULL, rank INTEGER,
                           common INTEGER, thin INTEGER, data BLOB) WITHOUT ROWID;
        CREATE TABLE lemma(form TEXT PRIMARY KEY, base TEXT) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    """)
    rows = [(e["w"], e["w"].lower(), e.get("frq") or 10_000_000, 1, 0,
             zlib.compress(json.dumps(e, ensure_ascii=False).encode("utf-8"))) for e in ENTRIES]
    db.executemany("INSERT INTO words VALUES(?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO lemma VALUES(?,?)", LEMMAS.items())
    db.execute("INSERT INTO meta VALUES('fixture', '1')")
    db.commit()
    db.close()
    return path
