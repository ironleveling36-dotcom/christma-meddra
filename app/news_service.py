"""News for the News tab and the 10-minute popup.

Three sections:
  global → Google News top stories, US/English edition (ranked by Google, kept in feed order)
  india  → Google News top stories, India/English edition (same)
  drug   → FDA MedWatch + FDA press releases, drug-related items only (newest first)

Cached 10 min server-side. Failures never raise: a section keeps its last good items.
"""
import asyncio
import html
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import httpx

logger = logging.getLogger(__name__)

SECTIONS = ("global", "india", "drug")

FEEDS = [
    {"section": "global", "source": "Google News", "kind": "news", "drug_only": False,
     "url": "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"},
    {"section": "india", "source": "Google News India", "kind": "news", "drug_only": False,
     "url": "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"},
    {"section": "drug", "source": "FDA MedWatch", "kind": "safety", "drug_only": True,
     "url": "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/medwatch/rss.xml"},
    {"section": "drug", "source": "FDA Press", "kind": "press", "drug_only": True,
     "url": "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml"},
]

CACHE_TTL = 10 * 60          # refresh every 10 minutes
RETRY_AFTER = 2 * 60         # after a total failure, retry sooner
FETCH_TIMEOUT = 8.0
MAX_ITEMS = 20               # cached per section (endpoint slices to ?limit=)
SUMMARY_CHARS = 220
HEADERS = {
    "User-Agent": "MedDRA-Coding-Assistant/1.0 (news widget)",
    "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8",
}

DRUG_RE = re.compile(
    r"\b(drug|drugs|medication|medicines?|tablets?|capsules?|injections?|vaccines?|biologics?|"
    r"opioids?|antibiotics?|generics?|therap\w*|approv\w*|label\w*|adverse|side effects?|"
    r"safety|warnings?|recalls?|clinical|dosing|doses?|prescription|pharmac\w*|boxed|"
    r"indications?|withdr\w*)\b",
    re.I,
)
STRONG_DRUG_RE = re.compile(
    r"\b(drugs?|medications?|medicines?|tablets?|capsules?|injections?|vaccines?|biologics?|"
    r"opioids?|antibiotics?|generics?|prescription)\b",
    re.I,
)
NONDRUG_RE = re.compile(
    r"\b(devices?|tobacco|cigarettes?|vapes?|e-cigarettes?|food|dietary|cosmetics?|"
    r"infant formula|animal|veterinary|pets?)\b",
    re.I,
)
SAFETY_RE = re.compile(
    r"\b(safety|adverse|warnings?|risks?|recalls?|label\w*|deaths?|serious|contamin\w*|"
    r"boxed|withdr\w*|hepat\w*|signal|side effects?)\b",
    re.I,
)
APPROVAL_RE = re.compile(r"\b(approv\w*|authoriz\w*|clears?)\b", re.I)

_cache: dict = {"sections": {s: [] for s in SECTIONS}, "fetched_at": 0.0, "errors": []}
_lock = asyncio.Lock()


def _strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(el, name: str) -> str:
    for child in el:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _parse_date(s: str):
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _is_drug_related(title: str, text: str) -> bool:
    if not DRUG_RE.search(text):
        return False
    if NONDRUG_RE.search(title) and not STRONG_DRUG_RE.search(title):
        return False
    return True


def _classify(title: str, kind: str) -> str:
    if kind == "safety" or SAFETY_RE.search(title):
        return "safety"
    if APPROVAL_RE.search(title):
        return "approval"
    return "news"


def _parse_feed(xml_bytes: bytes, feed: dict) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    for el in root.iter():
        if _local(el.tag) != "item":
            continue
        title = _strip_html(_child_text(el, "title"))
        link = _child_text(el, "link")
        desc = _strip_html(_child_text(el, "description"))
        publisher = _child_text(el, "source") or feed["source"]
        if not title or not link.startswith("https://"):
            continue
        # Google News titles end in " - Publisher"; the publisher is shown as its own field.
        suffix = " - " + publisher
        if publisher != feed["source"] and title.endswith(suffix):
            title = title[: -len(suffix)].rstrip()
        if feed["drug_only"] and not _is_drug_related(title, f"{title} {desc}"):
            continue
        dt = _parse_date(_child_text(el, "pubDate"))
        summary = ""
        if feed["drug_only"]:
            summary = desc[:SUMMARY_CHARS] + ("…" if len(desc) > SUMMARY_CHARS else "")
        out.append({
            "title": title,
            "link": link,
            "source": publisher,
            "tag": _classify(title, feed["kind"]),
            "published": dt.isoformat() if dt else None,
            "summary": summary,
            "_ts": dt.timestamp() if dt else 0.0,
        })
    return out


async def _fetch_feed(client: httpx.AsyncClient, feed: dict) -> list[dict]:
    resp = await client.get(feed["url"], headers=HEADERS, timeout=FETCH_TIMEOUT, follow_redirects=True)
    resp.raise_for_status()
    return _parse_feed(resp.content, feed)


async def _refresh() -> None:
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *(_fetch_feed(client, f) for f in FEEDS), return_exceptions=True
        )

    fresh = {s: [] for s in SECTIONS}
    ok_sections: set[str] = set()
    errors = []
    for feed, res in zip(FEEDS, results):
        if isinstance(res, BaseException):
            errors.append(f"{feed['source']}: {type(res).__name__}")
            logger.warning("News feed %s failed: %s", feed["source"], res)
            continue
        ok_sections.add(feed["section"])
        fresh[feed["section"]].extend(res)

    now = time.time()
    for s in ok_sections:
        items = fresh[s]
        if s == "drug":
            items.sort(key=lambda x: x["_ts"], reverse=True)
        seen, unique = set(), []
        for it in items:
            if it["link"] in seen:
                continue
            seen.add(it["link"])
            unique.append(it)
        _cache["sections"][s] = unique[:MAX_ITEMS]

    if ok_sections:
        _cache.update(fetched_at=now, errors=errors)
    else:
        # Total failure: keep what we had and retry sooner.
        _cache.update(fetched_at=now - CACHE_TTL + RETRY_AFTER, errors=errors)


def _public(it: dict) -> dict:
    return {k: v for k, v in it.items() if not k.startswith("_")}


async def get_news(limit: int = 10) -> dict:
    if time.time() - _cache["fetched_at"] > CACHE_TTL:
        async with _lock:
            if time.time() - _cache["fetched_at"] > CACHE_TTL:
                try:
                    await _refresh()
                except Exception as e:  # never let the news widget break the page
                    logger.error("News refresh crashed: %s", e)
                    _cache.update(
                        fetched_at=time.time() - CACHE_TTL + RETRY_AFTER,
                        errors=[f"refresh: {type(e).__name__}"],
                    )

    sections = {
        s: [_public(it) for it in _cache["sections"][s][:limit]] for s in SECTIONS
    }
    fetched = _cache["fetched_at"]
    return {
        "sections": sections,
        "count": sum(len(v) for v in sections.values()),
        "fetched_at": datetime.fromtimestamp(fetched, timezone.utc).isoformat() if fetched else None,
        "errors": list(_cache["errors"]),
        "refresh_seconds": CACHE_TTL,
    }
