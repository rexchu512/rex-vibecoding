"""Download Taiwanese labor statute articles into a flat corpus directory.

Uses the official Ministry of Justice bulk JSON Open API (OGDL v1, sanctioned):
  - Laws  dump (contains 勞動基準法):        https://law.moj.gov.tw/api/Ch/Law/JSON
  - Orders dump (contains 勞動基準法施行細則): https://law.moj.gov.tw/api/Ch/Order/JSON

Each dump is a ZIP containing a single JSON (utf-8-sig). We filter by pcode,
keep only ArticleType == "A" (real articles, not "C" chapter headings), and
write one UTF-8 (no BOM) .txt file per article into data/ (flat).

Re-runnable / idempotent; overwrites existing output. Polite: one download per
dump, descriptive User-Agent.
"""

import io
import os
import re
import sys
import json
import time
import zipfile

import requests

# --- Paths -----------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
RAW_DIR = os.path.join(DATA_DIR, "_raw")

# --- Config ----------------------------------------------------------------
USER_AGENT = (
    "QA-assistant-statute-fetcher/1.0 (+labor-law corpus builder; "
    "uses official MOJ Open API OGDLv1)"
)

LAWS_URL = "https://law.moj.gov.tw/api/Ch/Law/JSON"
ORDERS_URL = "https://law.moj.gov.tw/api/Ch/Order/JSON"

# (pcode, statute display name for filename, source dump url, zip member basename)
TARGETS = [
    ("N0030001", "勞動基準法", LAWS_URL, "ChLaw.json"),
    ("N0030002", "勞動基準法施行細則", ORDERS_URL, "ChOrder.json"),
]

PCODE_RE = re.compile(r"[Pp]code=([A-Za-z0-9]+)")
# Matches the API's ArticleNo forms:
#   "第 24 條"      -> num=24
#   "第 9-1 條"     -> num=9,  sub=1  (hyphen form, what the API actually uses)
#   "第 30 條之 1"  -> num=30, sub=1  (defensive: 之 form, just in case)
ARTICLE_NO_RE = re.compile(r"第\s*(\d+)(?:-(\d+))?\s*條(?:\s*之\s*(\d+))?")


def download_zip(url, label, retries=2, timeout=300):
    """Download a ZIP dump. Returns bytes, or None on failure (best-effort)."""
    headers = {"User-Agent": USER_AGENT}
    attempt = 0
    while attempt <= retries:
        attempt += 1
        try:
            print(f"[download] {label}: GET {url} (attempt {attempt}/{retries + 1})")
            with requests.get(url, headers=headers, stream=True, timeout=timeout) as r:
                r.raise_for_status()
                buf = io.BytesIO()
                total = 0
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        buf.write(chunk)
                        total += len(chunk)
                print(f"[download] {label}: received {total / 1_000_000:.1f} MB")
                return buf.getvalue()
        except Exception as exc:  # noqa: BLE001 - best-effort, report and retry
            print(f"[download] {label}: attempt {attempt} failed: {exc}")
            if attempt <= retries:
                time.sleep(3 * attempt)
    print(f"[download] {label}: giving up after {retries + 1} attempts")
    return None


def load_json_from_zip(zip_bytes, member_basename):
    """Extract and parse the JSON member from the ZIP (utf-8-sig)."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        # Prefer the expected basename; fall back to first .json.
        member = None
        for n in names:
            if os.path.basename(n).lower() == member_basename.lower():
                member = n
                break
        if member is None:
            for n in names:
                if n.lower().endswith(".json"):
                    member = n
                    break
        if member is None:
            raise RuntimeError(f"no JSON member found in zip; members={names}")
        print(f"[parse] reading zip member: {member}")
        raw = zf.read(member).decode("utf-8-sig")
        return json.loads(raw)


def find_law(data, pcode):
    """Return the law dict whose LawURL pcode matches (case-insensitive)."""
    target = pcode.lower()
    for law in data.get("Laws", []):
        url = law.get("LawURL", "") or ""
        m = PCODE_RE.search(url)
        if m and m.group(1).lower() == target:
            return law
    return None


def article_filename(statute_name, article_no_str):
    """Build 'STATUTE-第NNN條.txt' or 'STATUTE-第NNN條之M.txt' from ArticleNo."""
    m = ARTICLE_NO_RE.search(article_no_str)
    if not m:
        return None
    num = int(m.group(1))
    sub = m.group(2) or m.group(3)  # hyphen form (group 2) or 之 form (group 3)
    base = f"{statute_name}-第{num:03d}條"
    if sub:
        base += f"之{int(sub)}"
    return base + ".txt"


def write_articles(law, statute_name):
    """Write one .txt per ArticleType=='A' article. Returns count written."""
    count = 0
    skipped_c = 0
    deleted = 0
    for art in law.get("LawArticles", []):
        if art.get("ArticleType") != "A":
            skipped_c += 1
            continue
        no = art.get("ArticleNo", "") or ""
        fname = article_filename(statute_name, no)
        if not fname:
            print(f"[warn] could not parse ArticleNo {no!r}; skipping")
            continue
        body = (art.get("ArticleContent", "") or "").replace("\r\n", "\n").replace(
            "\r", "\n"
        ).strip()
        if body in ("（刪除）", "(刪除)"):
            deleted += 1  # still written, marked as deleted (per spec: our call)
        path = os.path.join(DATA_DIR, fname)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(body + "\n")
        count += 1
    print(
        f"[write] {statute_name}: wrote {count} articles "
        f"(skipped {skipped_c} non-A entries; {deleted} marked 刪除)"
    )
    return count


def process_target(pcode, statute_name, url, member_basename, dump_cache):
    """Download (cached per url), parse, and write a single statute's articles."""
    if url not in dump_cache:
        zip_bytes = download_zip(url, statute_name)
        if zip_bytes is None:
            dump_cache[url] = None
        else:
            # persist raw zip for inspection / re-runs
            raw_path = os.path.join(RAW_DIR, member_basename.replace(".json", ".zip"))
            try:
                with open(raw_path, "wb") as f:
                    f.write(zip_bytes)
            except Exception as exc:  # noqa: BLE001
                print(f"[cache] could not save raw zip: {exc}")
            try:
                dump_cache[url] = load_json_from_zip(zip_bytes, member_basename)
            except Exception as exc:  # noqa: BLE001
                print(f"[parse] {statute_name}: failed to parse zip: {exc}")
                dump_cache[url] = None

    data = dump_cache.get(url)
    if data is None:
        print(f"[skip] {statute_name} (pcode {pcode}): dump unavailable")
        return None

    law = find_law(data, pcode)
    if law is None:
        print(f"[skip] {statute_name} (pcode {pcode}): not found in dump")
        return None

    print(f"[found] {law.get('LawName')} (pcode {pcode})")
    return write_articles(law, statute_name)


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(RAW_DIR, exist_ok=True)

    dump_cache = {}
    results = {}
    order_dump_ok = True

    for pcode, name, url, member in TARGETS:
        count = process_target(pcode, name, url, member, dump_cache)
        results[name] = count
        if url == ORDERS_URL and (count is None):
            order_dump_ok = False

    print("\n===== SUMMARY =====")
    for name, count in results.items():
        if count is None:
            print(f"  {name}: FAILED / unavailable")
        else:
            print(f"  {name}: {count} files written")
    print(f"  Order (112MB) dump succeeded: {order_dump_ok}")
    print("===================")

    # Exit non-zero only if the primary (勞基法) failed.
    if results.get("勞動基準法") is None:
        sys.exit(1)


if __name__ == "__main__":
    main()
