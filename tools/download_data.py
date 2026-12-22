"""Download the raw dictionary sources into data/raw/ (about 615 MB, one time).

Usage:
    python tools/download_data.py            # download whatever is missing
    python tools/download_data.py --force    # re-download everything

Then build the dictionary database:
    python tools/build_dict.py               # writes data/dict.db (~275 MB, about 1-2 minutes)

Sources and licenses are listed in THIRD_PARTY_NOTICES.txt.
"""
from __future__ import annotations

import argparse
import os
import ssl
import sys
import time
import urllib.request

# (file name in data/raw, URL, approximate size)
SOURCES = [
    ("ecdict.csv",
     "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv", "66 MB"),
    ("lemma.en.txt",
     "https://raw.githubusercontent.com/skywind3000/ECDICT/master/lemma.en.txt", "2 MB"),
    ("oewn-json.zip",
     "https://github.com/globalwordnet/english-wordnet/releases/download/2025-edition/"
     "english-wordnet-2025-json.zip", "10 MB"),
    ("cmn-eng.zip",
     "https://www.manythings.org/anki/cmn-eng.zip", "1.4 MB"),
    ("kaikki-en.jsonl.gz",
     "https://kaikki.org/dictionary/English/kaikki.org-dictionary-English.jsonl.gz", "535 MB"),
]
USER_AGENT = "LiveDict-data-downloader/1.0 (+https://github.com/)"


def ssl_context() -> ssl.SSLContext:
    """python.org's Python for macOS has no CA certificates until "Install Certificates.command" is run, so use
    certifi's (installed with requirements.txt) there; elsewhere the system's certificates."""
    if sys.platform == "darwin":
        try:
            import certifi
            return ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            pass
    return ssl.create_default_context()


def download(url: str, dest: str):
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60, context=ssl_context()) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done, t0, last = 0, time.time(), 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            now = time.time()
            if now - last > 0.5:
                last = now
                pct = f"{done * 100 / total:5.1f}%" if total else ""
                speed = done / max(now - t0, 1e-6) / 1e6
                print(f"\r    {done / 1e6:7.1f} MB {pct}  {speed:5.1f} MB/s", end="", flush=True)
    print()
    os.replace(tmp, dest)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default="data/raw", help="target folder (default: data/raw)")
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    args = ap.parse_args()
    os.makedirs(args.raw, exist_ok=True)
    failed = []
    for name, url, size in SOURCES:
        dest = os.path.join(args.raw, name)
        if os.path.exists(dest) and not args.force:
            print(f"[skip] {name} (already downloaded)")
            continue
        print(f"[get ] {name}  (~{size})  {url}")
        try:
            download(url, dest)
        except Exception as e:  # noqa: BLE001
            print(f"\n[fail] {name}: {e}")
            failed.append(name)
    if failed:
        print("\nSome downloads failed:", ", ".join(failed), "- run the script again to retry.")
        return 1
    print("\nAll sources are in", args.raw, "- next: python tools/build_dict.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
