"""X / Twitter: link detection, the FxTwitter fallback, captions, and the worker chain."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from aiohttp import web

import core.twitter as tw
from core.captions import from_fxtwitter, from_gallerydl
from core.contracts import QUEUE_NAMES, ErrorCode, Job, Platform
from core.detector import UnsupportedURL, detect
from core.extractors import classify
from core.worker import Extracted, ExtractError
from workers.twitter import worker as xw

CANON = "https://x.com/i/status/1790637656616943991"


@pytest.mark.parametrize(
    "raw",
    [
        "https://x.com/historyinmemes/status/1790637656616943991",
        "https://twitter.com/historyinmemes/status/1790637656616943991?s=20&t=abc",
        "x.com/historyinmemes/status/1790637656616943991",
        "https://www.x.com/HistoryInMemes/status/1790637656616943991/",
        "https://mobile.twitter.com/historyinmemes/status/1790637656616943991",
        "https://x.com/historyinmemes/status/1790637656616943991/photo/1",
        "https://x.com/historyinmemes/status/1790637656616943991/video/1",
        "https://x.com/i/status/1790637656616943991",
        "https://x.com/i/web/status/1790637656616943991",
        "https://twitter.com/historyinmemes/statuses/1790637656616943991",
        "https://fxtwitter.com/historyinmemes/status/1790637656616943991",
        "https://vxtwitter.com/historyinmemes/status/1790637656616943991",
        "https://fixupx.com/historyinmemes/status/1790637656616943991",
    ],
)
def test_detect_x_forms(raw: str) -> None:
    d = detect(raw)
    assert d.platform is Platform.TWITTER and d.url == CANON


@pytest.mark.parametrize(
    "raw",
    [
        "https://x.com/",
        "https://x.com/elonmusk",
        "https://x.com/elonmusk/media",
        "https://x.com/search?q=cats",
        "https://x.com/i/lists/123",
        "https://x.com/elonmusk/status/notanid",
        "https://twitter.com/home",
    ],
)
def test_detect_x_rejects(raw: str) -> None:
    with pytest.raises(UnsupportedURL):
        detect(raw)


def test_contract_has_twitter_queue() -> None:
    assert QUEUE_NAMES[Platform.TWITTER] == "queue:twitter"


def test_protected_post_is_private_not_login() -> None:
    msg = (
        "ERROR: [twitter] 1270755918330896395: You are not authorized to view this protected "
        "tweet. Use --cookies, --cookies-from-browser, --username and --password"
    )
    assert classify(msg) is ErrorCode.PRIVATE


# ---- FxTwitter ---------------------------------------------------------------------------

FX = {
    "code": 200,
    "tweet": {
        "url": "https://x.com/supernaturepics/status/604341487988576256",
        "text": "Tree sunset",
        "author": {"name": "Nature", "screen_name": "supernaturepics"},
        "created_timestamp": 1433112000,
        "likes": 12,
        "replies": 3,
        "views": 900,
        "media": {
            "all": [
                {"type": "photo", "url": "https://pbs.twimg.com/media/CGMNYZvW0AIVoom.jpg"},
                {"type": "video", "url": "https://video.twimg.com/ext_tw_video/1/vid/a.mp4"},
                {"type": "gif", "url": "https://video.twimg.com/tweet_video/b.mp4"},
                {"type": "photo", "url": "not-a-url"},
            ]
        },
    },
}


def test_parse_media_kinds_and_orig_size() -> None:
    items = tw.parse_media(FX)
    assert [i.kind for i in items] == ["image", "video", "video"]
    assert items[0].url.endswith(".jpg?name=orig")
    assert tw.parse_media({"tweet": {"media": {}}}) == []


def test_status_id() -> None:
    assert tw.status_id(CANON) == "1790637656616943991"
    assert tw.status_id("https://x.com/home") is None


def test_from_fxtwitter_meta() -> None:
    m = from_fxtwitter(FX["tweet"])
    assert m.uploader == "Nature" and m.uploader_url == "https://x.com/supernaturepics"
    assert m.date == "2015-05-31" and m.likes == 12 and m.views == 900
    assert m.description == "Tree sunset"


def test_from_gallerydl_twitter_meta() -> None:
    data = {
        "tweet_id": 604341487988576256,
        "author": {"name": "supernaturepics", "nick": "Nature"},
        "content": "Tree sunset",
        "date": "2015-05-31 22:40:00",
        "favorite_count": 12,
        "reply_count": 3,
    }
    m = from_gallerydl(data, "twitter", CANON)
    assert m.url == "https://x.com/supernaturepics/status/604341487988576256"
    assert m.uploader == "Nature" and m.date == "2015-05-31" and m.comments == 3


@pytest.fixture
async def server():
    runners = []

    async def make(routes: dict[str, web.Response]) -> str:
        app = web.Application()
        for path, resp in routes.items():

            async def handler(_: web.Request, resp=resp) -> web.Response:
                return resp

            app.router.add_get(path, handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"  # noqa: SLF001

    yield make
    for r in runners:
        await r.cleanup()


async def test_fx_download_end_to_end(server, settings, tmp_path, monkeypatch) -> None:
    cdn = await server({"/p.jpg": web.Response(body=b"\xff\xd8jpg", content_type="image/jpeg")})
    payload = json.loads(json.dumps(FX))
    payload["tweet"]["media"]["all"] = [{"type": "photo", "url": "https://placeholder/p.jpg"}]
    api = await server(
        {
            "/status/1": web.json_response(payload),
            "/status/2": web.Response(status=401),
            "/status/3": web.Response(status=404),
            "/status/4": web.json_response({"code": 200, "tweet": {"media": {}}}),
        }
    )
    monkeypatch.setattr(tw, "API", api + "/status/{id}")
    monkeypatch.setattr(tw, "_photo_url", lambda u: u.replace("https://placeholder", cdn))
    out = await tw.fx_download("https://x.com/i/status/1", tmp_path / "j", settings)
    assert [f.name for f in out.files] == ["01.jpg"] and out.meta.uploader == "Nature"
    for sid in ("2", "3", "4"):
        with pytest.raises(ExtractError) as e:
            await tw.fx_download(f"https://x.com/i/status/{sid}", tmp_path / sid, settings)
        assert e.value.code is ErrorCode.PRIVATE


# ---- worker chain ------------------------------------------------------------------------


def _job() -> Job:
    return Job(chat_id=1, user_id=2, message_id=3, url=CANON, platform=Platform.TWITTER)


def _chain(monkeypatch, *steps) -> list[str]:
    calls: list[str] = []

    def wrap(name, outcome):
        async def step(job, dest, settings, cookies):
            calls.append(name)
            if isinstance(outcome, ExtractError):
                raise outcome
            return outcome

        step.__name__ = name
        return step

    monkeypatch.setattr(xw, "CHAIN", tuple(wrap(n, o) for n, o in steps))
    return calls


async def test_photo_post_falls_through_to_fxtwitter(monkeypatch, settings, tmp_path) -> None:
    ok = Extracted([tmp_path / "01.jpg"])
    calls = _chain(
        monkeypatch,
        ("ytdlp", ExtractError(ErrorCode.UNKNOWN, "No video could be found in this tweet")),
        ("gallerydl", ExtractError(ErrorCode.UNKNOWN, "No results")),
        ("fx", ok),
    )
    assert await xw.extract(_job(), tmp_path, settings) is ok
    assert calls == ["ytdlp", "gallerydl", "fx"]


async def test_video_stops_at_ytdlp(monkeypatch, settings, tmp_path) -> None:
    ok = Extracted([tmp_path / "v.mp4"])
    calls = _chain(monkeypatch, ("ytdlp", ok), ("gallerydl", ok), ("fx", ok))
    assert await xw.extract(_job(), tmp_path, settings) is ok and calls == ["ytdlp"]


async def test_too_large_is_final(monkeypatch, settings, tmp_path) -> None:
    calls = _chain(
        monkeypatch,
        ("ytdlp", ExtractError(ErrorCode.TOO_LARGE, "over cap")),
        ("gallerydl", Extracted([])),
    )
    with pytest.raises(ExtractError) as e:
        await xw.extract(_job(), tmp_path, settings)
    assert e.value.code is ErrorCode.TOO_LARGE and calls == ["ytdlp"]


async def test_most_specific_error_wins(monkeypatch, settings, tmp_path) -> None:
    _chain(
        monkeypatch,
        ("ytdlp", ExtractError(ErrorCode.UNKNOWN, "?")),
        ("gallerydl", ExtractError(ErrorCode.PRIVATE, "protected")),
        ("fx", ExtractError(ErrorCode.UNKNOWN, "?")),
    )
    with pytest.raises(ExtractError) as e:
        await xw.extract(_job(), tmp_path, settings)
    assert e.value.code is ErrorCode.PRIVATE


def test_worker_settings_listen_on_twitter_queue() -> None:
    assert xw.WorkerSettings.queue_name == "queue:twitter"


def test_worker_module_is_small() -> None:
    # CLAUDE.md: a worker is an extract() plus WorkerSettings, the logic lives in core.
    assert len(Path(xw.__file__).read_text().splitlines()) < 80
