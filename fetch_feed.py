"""Refresh feed.json with recent Indian tech-policy headlines.

Runs daily on GitHub Actions. Uses only the Python standard library.
Sources and keywords live in feeds.json, so they can be edited
without touching this script. A feed that fails is skipped; the rest
still update, and headlines already saved are kept for `keep_days`.
"""
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent  # all files sit in the top folder of the repository
CONFIG = ROOT / "feeds.json"
OUT = ROOT / "feed.json"
UA = "Mozilla/5.0 (compatible; IndiaTechPolicyTracker/1.0; +https://github.com)"
ATOM = "{http://www.w3.org/2005/Atom}"


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean(text):
    text = unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def parse_feed(raw, feed_name):
    """Return a list of dicts: title, url, source, published (datetime or None), summary."""
    root = ET.fromstring(raw)
    items = []
    if root.tag.endswith("rss") or root.find("channel") is not None:
        for it in root.iter("item"):
            title = clean(it.findtext("title"))
            link = (it.findtext("link") or "").strip()
            src_el = it.find("source")
            source = clean(src_el.text) if src_el is not None and src_el.text else feed_name
            # Google News appends " - Publisher" to titles; drop it when it repeats the source.
            if source != feed_name and title.endswith(" - " + source):
                title = title[: -len(" - " + source)]
            items.append({
                "title": title, "url": link, "source": source,
                "published": parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")),
                "summary": clean(it.findtext("description"))[:400],
            })
    elif root.tag == ATOM + "feed":
        for it in root.iter(ATOM + "entry"):
            link = ""
            for l in it.findall(ATOM + "link"):
                if l.get("rel") in (None, "alternate"):
                    link = l.get("href", "")
                    break
            items.append({
                "title": clean(it.findtext(ATOM + "title")), "url": link, "source": feed_name,
                "published": parse_date(it.findtext(ATOM + "published") or it.findtext(ATOM + "updated")),
                "summary": clean(it.findtext(ATOM + "summary") or it.findtext(ATOM + "content"))[:400],
            })
    return [i for i in items if i["title"] and i["url"].startswith(("http://", "https://"))]


def keyword_match(item, patterns):
    text = item["title"] + " " + item["summary"]
    return any(p.search(text) for p in patterns)


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def main():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    keep_days = int(cfg.get("keep_days", 30))
    max_items = int(cfg.get("max_items", 60))
    patterns = [re.compile(r"\b" + re.escape(k) + r"\b" if len(k) <= 4 else re.escape(k), re.I) for k in cfg.get("keywords", [])]
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=keep_days)

    old = {"items": []}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except ValueError:
            pass

    fresh, ok, failed = [], 0, []
    for feed in cfg.get("feeds", []):
        try:
            items = parse_feed(fetch(feed["url"]), feed["name"])
        except Exception as e:  # network, HTTP or XML errors: skip this feed only
            failed.append(f"{feed['name']}: {type(e).__name__}: {e}")
            continue
        ok += 1
        for it in items:
            if feed.get("filter", True) and patterns and not keyword_match(it, patterns):
                continue
            if it["published"] and it["published"] < cutoff:
                continue
            fresh.append({
                "title": it["title"], "url": it["url"], "source": it["source"],
                "date": (it["published"] or now).date().isoformat(),
            })

    merged, seen = [], set()
    for it in fresh + old.get("items", []):
        key = norm_title(it["title"])
        if key in seen or it.get("date", "") < cutoff.date().isoformat():
            continue
        seen.add(key)
        merged.append(it)
    merged.sort(key=lambda i: i.get("date", ""), reverse=True)
    merged = merged[:max_items]

    for f in failed:
        print("Skipped feed ->", f, file=sys.stderr)
    print(f"{ok} feeds read, {len(failed)} skipped, {len(fresh)} matching headlines, {len(merged)} kept")

    if merged == old.get("items"):
        print("No change to headlines.")
        return
    OUT.write_text(json.dumps({"updated": now.isoformat(timespec="minutes"), "items": merged}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Wrote", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
