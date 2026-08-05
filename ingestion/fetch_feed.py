#!/usr/bin/env python3
"""Dealmate RSS ingestion prototype — fetch feeds, wrap items in the raw-item envelope."""

import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = "DealmateBot/0.1 (+https://dealmate.internal/about)"

SOURCES = {
    "slickdeals_frontpage": "https://slickdeals.net/newsearch.php?mode=frontpage&searcharea=deals&searchin=first&rss=1",
    "techbargains": "https://feeds.feedburner.com/techbargains",
    "hip2save": "https://hip2save.com/feed/",
    "isthereanydeal": "https://isthereanydeal.com/feeds/US/USD/deals.rss",
    "buildapcsales": "https://www.reddit.com/r/buildapcsales/.rss",
}

NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "atom": "http://www.w3.org/2005/Atom",
}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def first_img(*html_blobs):
    for blob in html_blobs:
        if blob:
            m = re.search(r'<img[^>]+src="([^"]+)"', blob)
            if m:
                return m.group(1)
    return None


def text(el, path):
    node = el.find(path, NS)
    return node.text.strip() if node is not None and node.text else None


def envelope(
    source,
    external_id,
    url,
    title,
    published_at,
    author,
    categories,
    summary,
    content,
    fetched_at,
):
    return {
        "source": source,
        "source_type": "rss",
        "fetched_at": fetched_at,
        "external_id": external_id,
        "url": url,
        "title": title,
        "published_at": published_at,
        "author": author,
        "categories": categories,
        "summary_html": summary,
        "content_html": content,
        "image_url": first_img(content, summary),
    }


def parse_rss(source, xml_bytes, fetched_at):
    root = ET.fromstring(xml_bytes)
    items = root.findall(".//item")
    out = []
    for it in items:
        cats = [c.text.strip() for c in it.findall("category") if c.text]
        out.append(
            envelope(
                source,
                external_id=text(it, "guid") or text(it, "link"),
                url=text(it, "link"),
                title=text(it, "title"),
                published_at=text(it, "pubDate"),
                author=text(it, "dc:creator"),
                categories=cats,
                summary=text(it, "description"),
                content=text(it, "content:encoded"),
                fetched_at=fetched_at,
            )
        )
    return out


def parse_atom(source, xml_bytes, fetched_at):
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall("atom:entry", NS):
        content_el = e.find("atom:content", NS)
        content = content_el.text if content_el is not None else None
        summary_el = e.find("atom:summary", NS)
        summary = summary_el.text if summary_el is not None else None
        link = None
        for l in e.findall("atom:link", NS):
            if l.get("rel") in (None, "alternate"):
                link = l.get("href")
        author_el = e.find("atom:author/atom:name", NS)
        cats = [c.get("label") or c.get("term") for c in e.findall("atom:category", NS)]
        out.append(
            envelope(
                source,
                external_id=text(e, "atom:id"),
                url=link,
                title=text(e, "atom:title"),
                published_at=text(e, "atom:published") or text(e, "atom:updated"),
                author=author_el.text if author_el is not None else None,
                categories=[c for c in cats if c],
                summary=summary,
                content=content,
                fetched_at=fetched_at,
            )
        )
    return out


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name, url in SOURCES.items():
        if only and name != only:
            continue
        try:
            raw = fetch(url)
        except Exception as ex:
            print(f"## {name}: FETCH FAILED: {ex}\n")
            continue
        is_atom = (
            raw.lstrip().startswith(b"<feed")
            or b'xmlns="http://www.w3.org/2005/Atom"' in raw[:400]
            and b"<rss" not in raw[:400]
        )
        items = (
            parse_atom(name, raw, fetched_at)
            if is_atom
            else parse_rss(name, raw, fetched_at)
        )
        print(f"## {name}: {len(items)} items")
        for env in items[:2]:
            trimmed = dict(env)
            for k in ("summary_html", "content_html"):
                if trimmed[k] and len(trimmed[k]) > 400:
                    trimmed[k] = trimmed[k][:400] + "…"
            print(json.dumps(trimmed, indent=2, ensure_ascii=False))
        print()


if __name__ == "__main__":
    main()
