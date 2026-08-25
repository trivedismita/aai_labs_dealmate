#!/usr/bin/env python3
"""Dealmate RSS ingestion prototype — fetch feeds and wrap items in the raw-item envelope."""

import html
import ipaddress
import json
import re
import socket
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone


def _unescape_recursive(s: str | None) -> str | None:
    if not s:
        return s
    prev = None
    cur = s
    for _ in range(3):
        if cur == prev:
            break
        prev = cur
        cur = html.unescape(cur)
    return cur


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


def normalize_image_url(raw: str | None) -> str | None:
    """Normalize a candidate image URL: trim, unescape, upgrade protocol.

    - Decodes common HTML entities (&amp;)
    - Upgrades //-relative and http:// to https://
    - Rejects data:, javascript:, blob:, empty, and obviously invalid values
    - Returns None if not a usable https URL.
    """
    if not raw or not isinstance(raw, str):
        return None
    url = raw.strip()
    if not url:
        return None
    # Decode a few common entities without pulling in html module overhead.
    url = url.replace("&amp;", "&").replace("&#34;", '"').replace("&#39;", "'")
    lowered = url.lower()
    if (
        lowered.startswith("data:")
        or lowered.startswith("javascript:")
        or lowered.startswith("blob:")
    ):
        return None
    # protocol-relative
    if url.startswith("//"):
        url = "https:" + url
    # upgrade http -> https (DB CHECK requires https, and UX wants it to render)
    if url.lower().startswith("http://"):
        url = "https://" + url[7:]
    # Must be https now
    if not url.lower().startswith("https://"):
        return None
    if len(url) > 2000:
        return None
    # Basic sanity: must have host with a dot
    try:
        parsed = urllib.parse.urlparse(url)
        if not parsed.hostname or "." not in parsed.hostname:
            return None
    except Exception:
        return None

    # Upgrade low-res thumbnails to high-res to avoid blurry UI
    url = _upgrade_to_high_res(url)
    return url


def _upgrade_to_high_res(url: str) -> str:
    """Rewrite known low-res RSS image URLs to higher-res variants.

    - hip2save: strip ?resize=306,182 → original full-res wp-content image (833k vs 30k)
    - slickdeals: /300x300/ → /600x600/ (51k vs 18k, 600 exists, 800 404)
    - techbargains: size_125x125 → size_400x400 (still 403 Cloudflare in curl, but kept per spec — not blocked)
    - unsplash: w=800 → w=1200 for sharper display on high-DPI
    """
    try:
        # hip2save: remove resize query to get original
        if "hip2save.com" in url and "resize=" in url:
            # split at ? and keep only path, drop query
            url = url.split("?")[0]
        # slickdeals: upgrade thumbnail size
        if "static.slickdealscdn.com" in url:
            url = (
                url.replace("/125x125/", "/600x600/")
                .replace("/200x200/", "/600x600/")
                .replace("/300x300/", "/600x600/")
            )
        # techbargains: keep but try larger size if present
        if "techbargains.com" in url:
            url = url.replace("size_125x125", "size_400x400").replace(
                "size_200x200", "size_400x400"
            )
        # unsplash: increase width for high-res
        if "images.unsplash.com" in url:
            import re as _re

            if "w=" in url:
                url = _re.sub(r"w=\d+", "w=1200", url)
            else:
                url += "&w=1200" if "?" in url else "?w=1200"
            # ensure auto=format for quality
            if "auto=" not in url:
                url += "&auto=format"
    except Exception:
        pass
    return url


def first_img(*html_blobs):
    # Try multiple attributes that RSS descriptions use for lazy loading.
    # Order matters: src first, then lazy variants, then srcset.
    patterns = [
        r"<img\b[^>]*\bsrc\s*=\s*(['\"])(.*?)\1",
        r"<img\b[^>]*\bdata-src\s*=\s*(['\"])(.*?)\1",
        r"<img\b[^>]*\bdata-lazy-src\s*=\s*(['\"])(.*?)\1",
        r"<img\b[^>]*\bdata-original\s*=\s*(['\"])(.*?)\1",
        r"<img\b[^>]*\bdata-original-src\s*=\s*(['\"])(.*?)\1",
        r"<img\b[^>]*\bsrcset\s*=\s*(['\"])(.*?)\1",
        r"<media:content[^>]*\burl\s*=\s*(['\"])(.*?)\1",
        r"<media:thumbnail[^>]*\burl\s*=\s*(['\"])(.*?)\1",
        r'<enclosure[^>]*\burl\s*=\s*(["\'])(.*?)\1',
    ]
    for blob_text in html_blobs:
        if not blob_text:
            continue
        for pat in patterns:
            for match in re.finditer(pat, blob_text, flags=re.IGNORECASE):
                candidate = match.group(2).strip()
                # srcset can contain multiple URLs: "url 1x, url2 2x" -> take first
                if "srcset" in pat.lower():
                    candidate = candidate.split(",")[0].strip().split(" ")[0].strip()
                normalized = normalize_image_url(candidate)
                if normalized:
                    return normalized
    return None


def text(element, path):
    node = element.find(path, NS)
    if node is None or not node.text:
        return None
    raw = node.text.strip()
    return _unescape_recursive(raw)


def _extract_item_media_urls(item_el) -> list[str]:
    """Pull image URLs from RSS item-level tags: enclosure, media:content/thumbnail,
    plus site-specific tags like <thumbnail-image> used by hip2save.
    """
    urls: list[str] = []
    # enclosure
    for enc in item_el.findall("enclosure"):
        u = enc.get("url")
        if u:
            urls.append(u)
    # media:content and media:thumbnail may be namespaced
    for el in item_el.findall(".//{*}content"):
        u = el.get("url")
        if u:
            urls.append(u)
    for el in item_el.findall(".//{*}thumbnail"):
        u = el.get("url")
        if u:
            urls.append(u)

    # Site-specific: hip2save uses <thumbnail-image>https://...jpg?resize=306,182</thumbnail-image>
    try:
        for el in item_el.iter():
            tag = (el.tag or "").lower()
            if "thumbnail-image" in tag or tag.endswith("image"):
                txt = (el.text or "").strip()
                if txt and txt.lower().startswith(("https://", "http://", "//")):
                    urls.append(txt)
    except Exception:
        pass

    # Brute-force via regex for any remaining namespaced URLs and thumbnail-image text
    try:
        raw = ET.tostring(item_el, encoding="unicode")
        for m in re.finditer(
            r"<(?:media:content|media:thumbnail|enclosure)[^>]*\burl\s*=\s*(['\"])(.*?)\1",
            raw,
            flags=re.IGNORECASE,
        ):
            urls.append(m.group(2))
        for m in re.finditer(
            r"<(?:thumbnail-image|image)>(https?://[^<]+)</(?:thumbnail-image|image)>",
            raw,
            flags=re.IGNORECASE,
        ):
            urls.append(m.group(1))
    except Exception:
        pass
    return urls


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
    extra_image_urls: list[str] | None = None,
):
    # Combine html blobs + any extra candidates from enclosure/media
    candidates = list(extra_image_urls or [])
    # first_img already normalizes; but we want html first, then extra candidates as fallback
    html_image = first_img(content, summary)
    if html_image:
        primary = html_image
    else:
        primary = None
        for raw_url in candidates:
            normalized = normalize_image_url(raw_url)
            if normalized:
                primary = normalized
                break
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
        "image_url": primary,
    }


def parse_rss(source, xml_bytes, fetched_at):
    root = ET.fromstring(xml_bytes)
    items = root.findall(".//item")
    out = []
    for item in items:
        out.append(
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
                extra_image_urls=_extract_item_media_urls(item),
            )
        )
    return out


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
        # Atom entries may also carry media:content / enclosure
        media_urls: list[str] = []
        try:
            for lb in entry.findall("atom:link", NS):
                if lb.get("rel") == "enclosure":
                    href = lb.get("href")
                    if href:
                        media_urls.append(href)
        except Exception:
            pass
        media_urls.extend(_extract_item_media_urls(entry))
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
                extra_image_urls=media_urls,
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
