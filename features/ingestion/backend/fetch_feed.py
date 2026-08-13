#!/usr/bin/env python3
"""Dealmate RSS ingestion prototype — fetch feeds and wrap items in the raw-item envelope."""

import ipaddress
import json
import re
import socket
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = "DealmateBot/0.1 (+https://dealmate.internal/about)"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2MB cap to prevent OOM
FETCH_TIMEOUT = 10

SOURCES = {
    "slickdeals_frontpage": "https://slickdeals.net/newsearch.php?mode=frontpage&searcharea=deals&searchin=first&rss=1",
    "techbargains": "https://feeds.feedburner.com/techbargains",
    "hip2save": "https://hip2save.com/feed/",
    "isthereanydeal": "https://isthereanydeal.com/feeds/US/USD/deals.rss",
    "buildapcsales": "https://www.reddit.com/r/buildapcsales/.rss",
}

ALLOWED_DOMAINS = {
    "slickdeals.net",
    "feeds.feedburner.com",
    "hip2save.com",
    "isthereanydeal.com",
    "reddit.com",
    "www.reddit.com",
}

NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "atom": "http://www.w3.org/2005/Atom",
}


def _is_private_ip(host: str) -> bool:
    """Block private, loopback, link-local ranges to prevent SSRF."""
    try:
        ip = ipaddress.ip_address(host)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        )
    except ValueError:
        # hostname, not IP - resolve would be needed for full guard, but block known private hostnames
        lower = host.lower()
        if lower in {"localhost", "metadata.google.internal"}:
            return True
        if lower.startswith("169.254."):
            return True
        return False


def _is_allowed_url(url: str) -> tuple[bool, str]:
    """Validate URL scheme https only and domain allowlist from sources/*.yaml."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https":
            return False, f"blocked scheme {parsed.scheme}, only https allowed"
        host = (parsed.hostname or "").lower()
        if not host:
            return False, "missing hostname"
        if _is_private_ip(host):
            return False, f"blocked private host {host}"
        # allowlist check: exact or suffix match for subdomains
        if host in ALLOWED_DOMAINS:
            return True, ""
        for allowed in ALLOWED_DOMAINS:
            if host.endswith("." + allowed):
                return True, ""
        return False, f"domain {host} not in allowlist {ALLOWED_DOMAINS}"
    except Exception as exc:
        return False, f"url validation failed: {exc}"


def fetch(url):
    ok, reason = _is_allowed_url(url)
    if not ok:
        raise ValueError(f"SSRF blocked: {url}: {reason}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as response:
        data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError(
                f"response too large >{MAX_RESPONSE_BYTES} bytes from {url}"
            )
        return data


def first_img(*html_blobs):
    for blob_text in html_blobs:
        if blob_text:
            match = re.search(r'<img[^>]+src="([^"]+)"', blob_text)
            if match:
                return match.group(1)
    return None


def text(element, path):
    node = element.find(path, NS)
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
    return [
        envelope(
            source,
            external_id=text(item, "guid") or text(item, "link"),
            url=text(item, "link"),
            title=text(item, "title"),
            published_at=text(item, "pubDate"),
            author=text(item, "dc:creator"),
            categories=[
                category.text.strip()
                for category in item.findall("category")
                if category.text
            ],
            summary=text(item, "description"),
            content=text(item, "content:encoded"),
            fetched_at=fetched_at,
        )
        for item in items
    ]


def parse_atom(source, xml_bytes, fetched_at):
    root = ET.fromstring(xml_bytes)
    output = []
    for entry in root.findall("atom:entry", NS):
        content_el = entry.find("atom:content", NS)
        summary_el = entry.find("atom:summary", NS)
        author_el = entry.find("atom:author/atom:name", NS)
        link = next(
            (
                link_el.get("href")
                for link_el in entry.findall("atom:link", NS)
                if link_el.get("rel") in (None, "alternate")
            ),
            None,
        )
        categories = [
            category.get("label") or category.get("term")
            for category in entry.findall("atom:category", NS)
        ]
        output.append(
            envelope(
                source,
                external_id=text(entry, "atom:id"),
                url=link,
                title=text(entry, "atom:title"),
                published_at=text(entry, "atom:published")
                or text(entry, "atom:updated"),
                author=author_el.text if author_el is not None else None,
                categories=[category for category in categories if category],
                summary=summary_el.text if summary_el is not None else None,
                content=content_el.text if content_el is not None else None,
                fetched_at=fetched_at,
            )
        )
    return output


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name, url in SOURCES.items():
        if only and name != only:
            continue
        try:
            raw = fetch(url)
        except Exception as exc:
            print(f"## {name}: FETCH FAILED: {exc}\n")
            continue
        is_atom = raw.lstrip().startswith(b"<feed") or (
            b'xmlns="http://www.w3.org/2005/Atom"' in raw[:400]
            and b"<rss" not in raw[:400]
        )
        items = (
            parse_atom(name, raw, fetched_at)
            if is_atom
            else parse_rss(name, raw, fetched_at)
        )
        print(f"## {name}: {len(items)} items")
        for item in items[:2]:
            trimmed = dict(item)
            for key in ("summary_html", "content_html"):
                if trimmed[key] and len(trimmed[key]) > 400:
                    trimmed[key] = trimmed[key][:400] + "…"
            print(json.dumps(trimmed, indent=2, ensure_ascii=False))
        print()


if __name__ == "__main__":
    main()
