#!/usr/bin/env python3
"""
build_bib_from_titles.py
------------------------
Given a text file with one paper title per line, fetches VERIFIED BibTeX entries
from DBLP (and DBLP's CoRR records for arXiv) and writes a .bib file.

Why DBLP:
- Returns BibTeX directly for most CS/vision/security venues.
- Includes many arXiv/CoRR entries.
- Avoids hallucination: everything is fetched verbatim.

Usage:
  python build_bib_from_titles.py --titles wm_methods_titles_extracted.txt --out full.bib

Notes:
- Some titles won't match due to OCR/formatting differences. The script logs failures.
- You can adjust thresholds and the number of candidate hits.
"""
import argparse, re, sys, time, json
from urllib.parse import quote_plus
import requests
from difflib import SequenceMatcher

DBLP_API = "https://dblp.org/search/publ/api"
REC_BIB = "https://dblp.org/rec/{key}.bib"

def norm_title(s: str) -> str:
    s = s.lower()
    s = s.replace("ﬁ","fi").replace("ﬂ","fl")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()

def pick_best_hit(title: str, hits):
    nt = norm_title(title)
    best = None
    best_score = 0.0
    for h in hits:
        info = h.get("info", {})
        ht = info.get("title", "")
        if not ht:
            continue
        nh = norm_title(ht)
        sc = similarity(nt, nh)
        if sc > best_score:
            best_score = sc
            best = info
    return best, best_score

def fetch_with_retry(url: str, max_retries: int = 5, base_delay: float = 2.0):
    """Fetch URL with exponential backoff on 429 errors."""
    for attempt in range(max_retries):
        r = requests.get(url, timeout=30)
        if r.status_code == 429:
            delay = base_delay * (2 ** attempt)
            print(f"  [Rate limited, waiting {delay:.1f}s before retry {attempt+1}/{max_retries}]", file=sys.stderr)
            time.sleep(delay)
            continue
        r.raise_for_status()
        return r
    r.raise_for_status()  # Raise the last error if all retries failed
    return r

def fetch_bibtex(dblp_key: str):
    url = REC_BIB.format(key=dblp_key)
    r = fetch_with_retry(url)
    return r.text

def dblp_search_with_retry(title: str, hits: int = 5):
    q = quote_plus(title)
    url = f"{DBLP_API}?q={q}&h={hits}&format=json"
    r = fetch_with_retry(url)
    return r.json()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--titles", required=True, help="Path to txt file (one title per line)")
    ap.add_argument("--out", required=True, help="Output .bib path")
    ap.add_argument("--min_score", type=float, default=0.86, help="Title match threshold (0-1)")
    ap.add_argument("--hits", type=int, default=8, help="DBLP candidates per title")
    ap.add_argument("--sleep", type=float, default=1.0, help="Seconds between requests (default increased for rate limiting)")
    args = ap.parse_args()

    with open(args.titles, "r", encoding="utf-8") as f:
        titles = [ln.strip() for ln in f if ln.strip()]

    out = []
    failures = []

    for idx, title in enumerate(titles, 1):
        try:
            data = dblp_search_with_retry(title, hits=args.hits)
            hit_list = data.get("result", {}).get("hits", {}).get("hit", [])
            if not hit_list:
                failures.append((title, "no_hits", 0.0, ""))
                continue

            info, sc = pick_best_hit(title, hit_list)
            if info is None:
                failures.append((title, "no_info", 0.0, ""))
                continue

            key = info.get("key", "")
            if sc < args.min_score or not key:
                failures.append((title, "low_score_or_no_key", sc, key))
                continue

            bib = fetch_bibtex(key)
            out.append(bib.strip() + "\n")
            print(f"[{idx:4d}/{len(titles)}] OK  score={sc:.3f}  {title}")

        except Exception as e:
            failures.append((title, "exception", 0.0, str(e)))
            print(f"[{idx:4d}/{len(titles)}] FAIL {title} :: {e}", file=sys.stderr)

        time.sleep(args.sleep)

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n\n".join(out).strip() + "\n")

    fail_path = args.out + ".failures.json"
    with open(fail_path, "w", encoding="utf-8") as f:
        json.dump(
            [{"title":t, "reason":r, "score":sc, "detail":d} for (t,r,sc,d) in failures],
            f, indent=2, ensure_ascii=False
        )

    print(f"\nWrote: {args.out}")
    print(f"Failures: {len(failures)}  (see {fail_path})")

if __name__ == "__main__":
    main()
