"""Cookie-less fallback for public X / Twitter posts: the FxTwitter API.

`api.fxtwitter.com/status/<id>` is a public JSON API (the service behind fxtwitter.com
embeds) that returns a post's photos, videos and GIFs with direct twimg URLs. It answers for
posts that yt-dlp (video only) and gallery-dl (guest token, often "No results") miss, mainly
photo posts. Verified live from the server; it returns 401 for protected accounts and 404
for deleted posts. It is a third-party service, so it runs last and fails fast.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import aiohttp

from core.captions import from_fxtwitter
from core.contracts import ErrorCode
from core.instagram_embed import EmbedItem, download_items
from core.logging import get_logger
from core.settings import Settings
from core.worker import Extracted, ExtractError

log = get_logger("twitter.fx")

API = "https://api.fxtwitter.com/status/{id}"
# An honest client name; the API asks for one and doesn't need a browser UA.
USER_AGENT = "media-downloader-bot/1.0 (Telegram bot)"
MAX_ITEMS = 10
_ID_RE = re.compile(r"/status(?:es)?/(\d+)")


def status_id(url: str) -> str | None:
    m = _ID_RE.search(url)
    return m.group(1) if m else None


def _photo_url(url: str) -> str:
    """pbs.twimg.com serves the original size with name=orig."""
    if "pbs.twimg.com/media/" in url and "name=" not in url:
        return url + ("&" if "?" in url else "?") + "name=orig"
    return url


def parse_media(payload: dict) -> list[EmbedItem]:
    tweet = payload.get("tweet") or {}
    media = tweet.get("media") or {}
    items: list[EmbedItem] = []
    for m in media.get("all") or []:
        url = m.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        kind = "image" if m.get("type") == "photo" else "video"  # video | gif
        items.append(EmbedItem(_photo_url(url) if kind == "image" else url, kind))
    return items[:MAX_ITEMS]


async def fetch_status(post_url: str, settings: Settings) -> dict:
    sid = status_id(post_url)
    if not sid:
        raise ExtractError(ErrorCode.UNSUPPORTED_URL, post_url)
    timeout = aiohttp.ClientTimeout(total=settings.extract_timeout)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as s,
            s.get(API.format(id=sid), proxy=settings.download_proxy) as resp,
        ):
            if resp.status == 401:
                raise ExtractError(ErrorCode.PRIVATE, "fxtwitter 401: protected account")
            if resp.status == 404:
                raise ExtractError(ErrorCode.PRIVATE, "fxtwitter 404: post not found")
            if resp.status == 429:
                raise ExtractError(ErrorCode.RATE_LIMITED, "fxtwitter 429")
            if resp.status >= 400:
                raise ExtractError(ErrorCode.SOURCE_DOWN, f"fxtwitter {resp.status}")
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as e:
        raise ExtractError(ErrorCode.SOURCE_DOWN, f"fxtwitter fetch: {e}") from e
    if not isinstance(data, dict):
        raise ExtractError(ErrorCode.SOURCE_DOWN, "fxtwitter: not a JSON object")
    return data


async def fx_download(post_url: str, dest: Path, settings: Settings) -> Extracted:
    data = await fetch_status(post_url, settings)
    items = parse_media(data)
    if not items:
        # A text-only post, or one whose only media is a link card / quoted post.
        raise ExtractError(ErrorCode.PRIVATE, "fxtwitter: the post has no photos or videos")
    await asyncio.to_thread(dest.mkdir, parents=True, exist_ok=True)
    files = await download_items(items, dest, settings, referer="https://x.com/")
    return Extracted(files, meta=from_fxtwitter(data.get("tweet") or {}, post_url))
