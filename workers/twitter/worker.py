"""X (Twitter) worker: yt-dlp for videos and GIFs, gallery-dl for photos, and the public
FxTwitter API as the cookie-less fallback for posts both of them miss.

Run with:  arq workers.twitter.worker.WorkerSettings
"""

from __future__ import annotations

from pathlib import Path

from core.contracts import ErrorCode, Job, Platform
from core.extractors import gallerydl_download, ytdlp_download
from core.logging import get_logger
from core.settings import Settings
from core.twitter import fx_download
from core.worker import Extracted, ExtractError, build_worker_settings

log = get_logger("worker.twitter")

MAX_ITEMS = 10
# Stop the chain on these: a later extractor can't do better.
_FINAL = {ErrorCode.TOO_LARGE, ErrorCode.RATE_LIMITED}


async def _ytdlp(job: Job, dest: Path, settings: Settings, cookies: str | None) -> Extracted:
    return await ytdlp_download(job.url, dest, job.quality, settings, cookies)


async def _gallerydl(job: Job, dest: Path, settings: Settings, cookies: str | None) -> Extracted:
    return await gallerydl_download(
        job.url, dest, settings, cookies, max_items=MAX_ITEMS, platform="twitter"
    )


async def _fxtwitter(job: Job, dest: Path, settings: Settings, cookies: str | None) -> Extracted:
    return await fx_download(job.url, dest, settings)


CHAIN = (_ytdlp, _gallerydl, _fxtwitter)


async def extract(job: Job, dest: Path, settings: Settings) -> Extracted:
    # Verified live without cookies: yt-dlp gets every public video (up to 4K) but no
    # photos; gallery-dl's guest token gets some posts and "No results" for others; the
    # FxTwitter API gets photos and videos alike. A protected account fails everywhere.
    cookies = settings.x_cookies_file
    best: ExtractError | None = None
    for step in CHAIN:
        try:
            return await step(job, dest, settings, cookies)
        except ExtractError as e:
            if e.code in _FINAL:
                raise
            log.info("extractor_failed", job_id=job.job_id, code=e.code, tried=step.__name__)
            # Keep the most telling code: PRIVATE / LOGIN_REQUIRED beat UNKNOWN.
            if best is None or (best.code == ErrorCode.UNKNOWN and e.code != ErrorCode.UNKNOWN):
                best = e
    assert best is not None
    raise best


WorkerSettings = build_worker_settings(Platform.TWITTER, extract)
