# -*- coding: utf-8 -*-
"""
Scrape 臺北市勞動局 常見問答 (labor FAQ) into data/ as flat FAQ-<slug>.txt files.

Source (server-rendered ASPX, no JS / no anti-bot):
  Index : https://bola.gov.taipei/News.aspx?n=FDEDF5DCB0A26A46&sms=87415A8B9CE81B16&page=<N>&PageSize=200
  Detail: https://bola.gov.taipei/News_Content.aspx?n=FDEDF5DCB0A26A46&sms=87415A8B9CE81B16&s=<ID>

DOM: question = h3.h3 ; answer = div.area-essay
Idempotent, robust, rate-limited ~1 req/sec. UTF-8 (no BOM) output.
"""
import os
import re
import sys
import time
import html
import hashlib

import requests
from bs4 import BeautifulSoup

# --- config ---
BASE = "https://bola.gov.taipei/"
NODE = "n=FDEDF5DCB0A26A46&sms=87415A8B9CE81B16"
INDEX_URL = BASE + "News.aspx?" + NODE + "&page={page}&PageSize=200"
DETAIL_URL = BASE + "News_Content.aspx?" + NODE + "&s={sid}"
NUM_PAGES = 4          # ~661 items / 200 per page -> 4 pages
MAX_ITEMS = 150        # cap volume
DELAY = 1.0            # seconds between requests
TIMEOUT = 30

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "..", "data"))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

# Footer / 1999-hotline boilerplate lines to drop from answers.
# These are site-template contact blocks, not Q&A content.
BOILERPLATE_LINE = re.compile(
    r"^(聯絡科室|聯絡電話|聯絡單位|承辦人|電話[:：]|傳真|地址|電子信箱|E-?mail)"
    r"|1999",
    re.IGNORECASE,
)

ILLEGAL = re.compile(r'[/\\:*?"<>|]')


def clean_text(node):
    if node is None:
        return ""
    txt = node.get_text("\n", strip=True)
    txt = html.unescape(txt)
    # normalize whitespace per line, drop empties and footer boilerplate lines
    lines = [re.sub(r"[ \t　]+", " ", ln).strip() for ln in txt.split("\n")]
    lines = [ln for ln in lines if ln and not BOILERPLATE_LINE.search(ln)]
    return "\n".join(lines).strip()


def slugify(question):
    s = ILLEGAL.sub("", question)
    s = re.sub(r"\s+", "", s)
    s = s.strip(". ")
    if len(s) > 80:
        s = s[:80]
    if not s:
        s = "untitled"
    return s


def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def collect_links():
    """Return de-duplicated list of detail item IDs in index order."""
    seen = set()
    ids = []
    pat = re.compile(r"News_Content\.aspx\?[^\"'<> ]*?[?&]s=([0-9A-Fa-f]+)")
    for page in range(1, NUM_PAGES + 1):
        try:
            html_text = fetch(INDEX_URL.format(page=page))
        except Exception as e:  # noqa
            print(f"[index] page {page} FAILED: {e}", flush=True)
            time.sleep(DELAY)
            continue
        found = pat.findall(html_text)
        new = 0
        for sid in found:
            if sid not in seen:
                seen.add(sid)
                ids.append(sid)
                new += 1
        print(f"[index] page {page}: {len(found)} links, {new} new (total {len(ids)})", flush=True)
        time.sleep(DELAY)
        if len(ids) >= MAX_ITEMS:
            break
    return ids[:MAX_ITEMS]


def write_faq(question, answer, source_url):
    slug = slugify(question)
    body = f"{question}\n\n{answer}\n\n來源：{source_url}\n"
    fname = f"FAQ-{slug}.txt"
    path = os.path.join(DATA_DIR, fname)
    if os.path.exists(path):
        # Idempotent: if the existing file is the SAME item (same source url),
        # rewrite in place. Otherwise it's a real slug collision with a
        # different item -> append a stable short id derived from the source url.
        try:
            with open(path, "r", encoding="utf-8") as f:
                existing = f.read()
        except Exception:  # noqa
            existing = ""
        if source_url not in existing:
            short = hashlib.md5(source_url.encode("utf-8")).hexdigest()[:6]
            fname = f"FAQ-{slug}-{short}.txt"
            path = os.path.join(DATA_DIR, fname)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    return fname


def main():
    # Make stdout robust against the Windows console codepage (cp950 etc.);
    # file output is always UTF-8 regardless.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa
        pass
    os.makedirs(DATA_DIR, exist_ok=True)
    print(f"[start] data dir: {DATA_DIR}", flush=True)

    ids = collect_links()
    print(f"[index] collected {len(ids)} item ids (cap {MAX_ITEMS})", flush=True)

    written = 0
    skipped = 0
    failed = 0
    for i, sid in enumerate(ids, 1):
        url = DETAIL_URL.format(sid=sid)
        try:
            page = fetch(url)
            soup = BeautifulSoup(page, "html.parser")
            q = clean_text(soup.select_one("h3.h3"))
            a = clean_text(soup.select_one("div.area-essay"))
            if not q or not a:
                skipped += 1
                print(f"[{i}/{len(ids)}] SKIP empty q/a  s={sid}", flush=True)
            else:
                fname = write_faq(q, a, url)
                written += 1
                print(f"[{i}/{len(ids)}] OK  {fname}", flush=True)
        except Exception as e:  # noqa
            failed += 1
            print(f"[{i}/{len(ids)}] FAIL s={sid}: {e}", flush=True)
        time.sleep(DELAY)

    print("-" * 50, flush=True)
    print(f"[done] written={written} skipped={skipped} failed={failed}", flush=True)
    return written


if __name__ == "__main__":
    n = main()
    sys.exit(0 if n > 0 else 1)
