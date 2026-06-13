# -*- coding: utf-8 -*-
"""
Scraper for Taiwanese labor administrative interpretations (函釋) from the
勞動部勞動法令查詢系統 (https://laws.mol.gov.tw).

Writes a focused demo corpus of .txt files FLAT into data/, named:
    函釋-<法規簡名>第<條>條-<發文字號去括號去空白>.txt

Source / method (server-rendered ASP.NET, no JS, no anti-bot):
  - Search list (paginated, ~20/page):
      https://laws.mol.gov.tw/results.aspx?keyword=<kw>&type=etype  (type=etype = 解釋令函)
    Each result row links to a detail page; the link text is the 發文字號.
    Pagination via &page=N ("下一頁" link).
  - Detail page = a <table class="fint-table"> of label/value rows:
      發文字號： / 發文日期： (ROC) / 相關法條： / 要　　旨： / full 主旨+說明 <pre> block.

Rate-limited ~1 req/sec. robots.txt is absent (404) => nothing disallowed.
Idempotent, robust per-item try/except, UTF-8 (no BOM) output.
"""

import os
import re
import sys
import time
import urllib.parse

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
BASE = "https://laws.mol.gov.tw"
SEARCH_URL = BASE + "/results.aspx"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}

KEYWORDS = [
    "加班費", "延長工時", "特別休假", "資遣", "預告期間", "工資",
    "平均工資", "例假", "休息日", "國定假日", "職業災害補償",
    "退休金", "工作時間", "女性勞工",
]

CAP = 80                      # total cap on 函釋 written
MAX_PAGES_PER_KEYWORD = 3     # bound crawl per keyword (~60 results each)
SLEEP = 1.0                   # seconds between requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA_DIR = os.path.join(ROOT, "data")

# 法規簡名 mapping (long official name -> short name for filename)
LAW_SHORT = {
    "勞動基準法施行細則": "勞基法施行細則",
    "勞動基準法": "勞基法",
    "勞工退休金條例": "勞退條例",
    "勞工請假規則": "勞工請假規則",
    "性別工作平等法": "性平法",
    "性別平等工作法": "性平法",
    "職業災害勞工保護法": "職災勞工保護法",
    "勞工保險條例": "勞保條例",
    "就業服務法": "就服法",
}

ILLEGAL = '/\\:*?"<>|'


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def sanitize(name):
    for ch in ILLEGAL:
        name = name.replace(ch, "")
    # collapse whitespace / fullwidth spaces
    name = name.replace("　", "").replace(" ", "").replace("\n", "").replace("\r", "")
    return name.strip()


def get(url, session):
    r = session.get(url, headers=HEADERS, timeout=30)
    r.encoding = "utf-8"
    return r


def label_value(soup, *labels):
    """Find a <td> whose normalized text matches a label, return next-sibling td text."""
    for td in soup.find_all("td"):
        t = td.get_text(strip=True).replace("　", "").replace(" ", "")
        for lab in labels:
            ln = lab.replace("　", "").replace(" ", "")
            if t == ln or t == ln + "：" or t.startswith(ln + "："):
                sib = td.find_next_sibling("td")
                if sib:
                    return sib
    return None


def clean_text(node):
    """Get readable text from a node, unwrapping <span class=highlight>, keeping <pre> newlines."""
    if node is None:
        return ""
    # Replace <br> with newlines
    for br in node.find_all("br"):
        br.replace_with("\n")
    txt = node.get_text("\n" if node.find("li") else "")
    if not txt.strip():
        txt = node.get_text()
    # normalize
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    txt = re.sub(r"[ \t]+\n", "\n", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def roc_to_gregorian(roc_text):
    """民國 110 年 05 月 17 日 -> 2021-05-17 ; return ('YYYY-MM-DD', original)."""
    m = re.search(r"民國\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", roc_text)
    if not m:
        return ("", roc_text.strip())
    y = int(m.group(1)) + 1911
    mo = int(m.group(2))
    d = int(m.group(3))
    return ("%04d-%02d-%02d" % (y, mo, d), roc_text.strip())


def normalize_wenhao(text):
    """Collapse a 發文字號 string (may span lines) into one line; strip 廢 flag.
    Returns (wenhao_clean, abolished_bool)."""
    t = re.sub(r"\s+", " ", text).strip()
    abolished = False
    # leading 廢 / 廢止 flag
    m = re.match(r"^廢(止)?\s*", t)
    if m:
        abolished = True
        t = t[m.end():]
    # remove spaces around 第 / 號 to keep it compact but readable
    t = re.sub(r"\s+", " ", t).strip()
    return t, abolished


def parse_law_article(law_text):
    """From 相關法條 text, choose primary 法規簡名 + 條 for the filename.
    Prefer 勞動基準法 / 施行細則. Returns (short_name, article_part)."""
    if not law_text:
        return ("函釋", "多條")
    # candidate entries like '勞動基準法 第 32、40 條'
    entries = re.findall(r"([一-鿿（）]+法[一-鿿]*|[一-鿿]+條例|[一-鿿]+規則|[一-鿿]+細則)\s*第\s*([0-9、,\-之 ]+?)\s*條", law_text)
    if not entries:
        return ("函釋", "多條")

    def score(name):
        if "勞動基準法施行細則" in name:
            return 0
        if name == "勞動基準法" or "勞動基準法" in name:
            return 1
        return 2

    entries.sort(key=lambda e: score(e[0]))
    name, arts = entries[0]
    name = name.strip()
    short = LAW_SHORT.get(name, name)
    # normalize article list e.g. '32、40' -> first article; multiple -> 多條marker
    arts_clean = arts.replace(" ", "")
    nums = re.split(r"[、,]", arts_clean)
    nums = [n for n in nums if n]
    if len(nums) > 1:
        art = nums[0] + "等"  # primary article + 等
    else:
        art = arts_clean
    return (short, art)


def build_filename(short, art, wenhao):
    wh = sanitize(wenhao)
    # No identifiable law/article -> use 多條 marker per spec.
    if short == "函釋" or art == "多條":
        return sanitize("函釋-多條-%s.txt" % wh)
    return sanitize("函釋-%s第%s條-%s.txt" % (short, art, wh))


# ---------------------------------------------------------------------------
# List crawling
# ---------------------------------------------------------------------------
def crawl_list(keyword, session):
    """Yield (wenhao_text_from_link, abolished, detail_url) for a keyword across pages."""
    seen_pages = set()
    kw_enc = urllib.parse.quote(keyword)
    page = 1
    while page <= MAX_PAGES_PER_KEYWORD:
        url = "%s?keyword=%s&type=etype&page=%d" % (SEARCH_URL, kw_enc, page)
        if url in seen_pages:
            break
        seen_pages.add(url)
        try:
            r = get(url, session)
        except Exception as e:
            print("  [list error] %s page %d: %s" % (keyword, page, e))
            break
        if r.status_code != 200:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        links = [a for a in soup.find_all("a", href=True) if "FLAWDOC03" in a["href"]]
        if not links:
            break
        for a in links:
            link_text = a.get_text(" ", strip=True)
            _, abolished = normalize_wenhao(link_text)
            href = a["href"]
            detail_url = href if href.startswith("http") else BASE + href
            yield (link_text, abolished, detail_url)
        # next page?
        has_next = any(
            "下一頁" in a.get_text(strip=True) and "page=%d" % (page + 1) in a["href"]
            for a in soup.find_all("a", href=True)
        )
        time.sleep(SLEEP)
        if not has_next:
            break
        page += 1


def parse_detail(detail_url, session):
    """Return dict with wenhao, abolished, date_iso, date_roc, law, body or None."""
    r = get(detail_url, session)
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")

    wh_cell = label_value(soup, "發文字號")
    if not wh_cell:
        return None
    wenhao_raw = wh_cell.get_text(" ", strip=True)
    wenhao, abolished = normalize_wenhao(wenhao_raw)
    if not wenhao:
        return None

    date_cell = label_value(soup, "發文日期")
    date_iso, date_roc = roc_to_gregorian(date_cell.get_text(" ", strip=True) if date_cell else "")

    law_cell = label_value(soup, "相關法條")
    law_text = clean_text(law_cell) if law_cell else ""
    law_text = re.sub(r"\s*（民國.*?版）", "", law_text).strip()
    law_text = re.sub(r"\s+", " ", law_text).strip()

    # body: prefer the full <pre> block (colspan=2 fint-pre), else 要旨
    body = ""
    full = soup.find("td", class_="fint-pre")
    if full:
        body = clean_text(full)
    summary_cell = label_value(soup, "要旨", "要　　旨", "要  旨")
    summary = clean_text(summary_cell) if summary_cell else ""
    if not body:
        body = summary
    elif summary and summary not in body:
        body = "要旨：" + summary + "\n\n" + body

    return {
        "wenhao": wenhao,
        "abolished": abolished,
        "date_iso": date_iso,
        "date_roc": date_roc,
        "law": law_text,
        "body": body,
        "url": detail_url,
    }


def write_file(rec):
    short, art = parse_law_article(rec["law"])
    fname = build_filename(short, art, rec["wenhao"])
    path = os.path.join(DATA_DIR, fname)

    date_disp = rec["date_iso"] or rec["date_roc"]
    flag = "（廢止）" if rec["abolished"] else ""
    lines = []
    lines.append("%s%s（%s）" % (rec["wenhao"], flag, date_disp))
    lines.append("相關法條：%s" % (rec["law"] or "（未列）"))
    lines.append("")
    lines.append(rec["body"])
    lines.append("")
    lines.append("來源：%s" % rec["url"])
    content = "\n".join(lines).rstrip() + "\n"

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return fname


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    session = requests.Session()

    # robots.txt check
    try:
        rb = session.get(BASE + "/robots.txt", headers=HEADERS, timeout=30)
        if rb.status_code == 200 and re.search(r"(?im)^\s*Disallow:\s*/\s*$", rb.text):
            print("BLOCKED: robots.txt disallows crawling. Stopping.")
            sys.exit(2)
        print("robots.txt status %d -> proceeding (no global Disallow)." % rb.status_code)
    except Exception as e:
        print("robots.txt check failed (%s) -> proceeding cautiously." % e)

    seen_wenhao = set()
    written = 0
    failures = 0

    for kw in KEYWORDS:
        if written >= CAP:
            break
        print("\n=== keyword: %s ===" % kw)
        # collect list items first (current/effective preferred: non-abolished first)
        items = list(crawl_list(kw, session))
        # sort so non-abolished come first
        items.sort(key=lambda it: (it[1],))  # abolished=False (0) first
        for link_text, link_abol, detail_url in items:
            if written >= CAP:
                break
            try:
                rec = parse_detail(detail_url, session)
                time.sleep(SLEEP)
                if not rec or not rec["body"].strip():
                    print("  skip (no body): %s" % link_text[:40])
                    continue
                # prefer 勞基法-related
                key = rec["wenhao"]
                if key in seen_wenhao:
                    continue
                seen_wenhao.add(key)
                fname = write_file(rec)
                written += 1
                tag = " [廢止]" if rec["abolished"] else ""
                print("  [%d] %s%s -> %s" % (written, rec["wenhao"], tag, fname))
            except Exception as e:
                failures += 1
                print("  [item error] %s: %s" % (detail_url[:60], e))
                continue

    print("\n================ SUMMARY ================")
    print("函釋 files written: %d" % written)
    print("unique 發文字號 seen: %d" % len(seen_wenhao))
    print("failures: %d" % failures)
    print("output dir: %s" % DATA_DIR)


if __name__ == "__main__":
    main()
