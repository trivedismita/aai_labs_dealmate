"""Loader for the per-feed source registry in `sources/*.yaml`.

Those files already carry a `category_hints` list per feed — `[games]` for
IsThereAnyDeal, `[pc-parts, electronics]` for r/buildapcsales — and nothing read
them. They are the only category signal the feeds actually give us: the RSS
`<category>` element is per-item but useless in practice (Slickdeals emits the
constant "Frontpage Deals" on all 25 items, IsThereAnyDeal emits none, Reddit
emits the subreddit name), whereas the hint is feed-level and true.

A hint is a prior, not an answer. It is applied only when the classifier came
back below `LOW_CONFIDENCE`, so a title that genuinely reads as apparel still
files as apparel on a feed hinted `games`.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

import yaml

SOURCES_DIR = Path(__file__).resolve().parent / "sources"

#: Hint vocabulary used in the YAML files → taxonomy slug.
#:
#: `cross-category` is deliberately absent. Slickdeals' frontpage really is
#: everything, so it has no prior, and inventing one for it would be the same
#: mistake as defaulting to electronics — just spelled differently.
HINT_TO_SLUG: dict[str, str] = {
    "electronics": "electronics",
    "pc-parts": "gaming.pc",
    "games": "gaming.games",
    "gaming": "gaming",
    "home": "home",
    "grocery": "grocery",
    "fashion": "apparel",
    "apparel": "apparel",
    "toys": "toys.general",
    "books": "books.general",
    "beauty": "beauty",
    "health": "health",
    "pets": "pets",
    "auto": "auto",
    "travel": "travel",
    "tools": "tools",
    "outdoors": "outdoors",
    "baby": "baby",
}


@functools.lru_cache(maxsize=1)
def load_sources() -> dict[str, dict[str, Any]]:
    """Parse every `sources/*.yaml`, keyed by feed id (the file's `name`).

    Cached: these are read-only deployment config, and the poll loop would
    otherwise re-read five files per feed per poll. A malformed or unreadable
    file is skipped rather than failing the poll — ingestion degrades to no
    prior for that feed, which is the pre-existing behaviour.
    """
    sources: dict[str, dict[str, Any]] = {}
    if not SOURCES_DIR.is_dir():
        return sources
    for path in sorted(SOURCES_DIR.glob("*.yaml")):
        try:
            parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(parsed, dict):
            continue
        feed_id = parsed.get("name") or path.stem
        sources[str(feed_id)] = parsed
    return sources


def category_hints_for(feed_id: str) -> list[str]:
    """Raw `category_hints` for a feed, or `[]` if the feed declares none."""
    source = load_sources().get(feed_id)
    if not source:
        return []
    hints = source.get("category_hints")
    if not isinstance(hints, list):
        return []
    return [str(hint) for hint in hints if isinstance(hint, str)]


def category_prior_for(feed_id: str) -> str | None:
    """The feed's hints resolved to a single taxonomy slug, most specific first.

    `[pc-parts, electronics]` resolves to `gaming.pc` rather than `electronics`
    — the hints are written most-specific-first, and a two-level slug says more
    than its parent.
    """
    for hint in category_hints_for(feed_id):
        slug = HINT_TO_SLUG.get(hint.strip().lower())
        if slug:
            return slug
    return None
