# Step 15 — X (Twitter) worker

Branch `step-15-twitter`. Contract change: adds `Platform.TWITTER` and its queue, so the
gateway, every worker's shared code and the tests change in the same PR (CLAUDE.md).

## What
A fourth worker that downloads the videos, GIFs and photos of a public X post.

## Files
- `core/contracts.py`: `Platform.TWITTER = "twitter"`, `queue:twitter`, the unsupported-link text.
- `core/detector.py`: x.com, twitter.com, mobile.*, and the embed mirrors (fxtwitter, vxtwitter,
  fixupx, fixvx, twittpr, nitter) normalise to `https://x.com/i/status/<id>`.
- `core/twitter.py`: FxTwitter API fallback (`api.fxtwitter.com/status/<id>`).
- `core/captions.py`: gallery-dl X metadata and FxTwitter metadata.
- `core/extractors.py`: "protected tweet" is PRIVATE; a photo-only post stops the yt-dlp ladder;
  a rung whose size estimate is clearly over the cap is not downloaded; the audio rung no longer
  falls back to the best muxed video.
- `core/settings.py`, `core/worker.py`, `.env.example`: `X_COOKIES_FILE` (optional).
- `workers/twitter/worker.py`: yt-dlp, then gallery-dl, then FxTwitter.
- `gateway/`: labels, help text, outage message lists three or more platforms properly.
- `docker-compose.yml`, `deploy/compose.prod.yml`: `worker-twitter` (512 MB, concurrency 4).
- `tests/test_twitter.py`, `tests/test_size_cap.py` and the fakes that grew `process_ie_result`.

## Done criteria
1. Every X link form in `tests/test_twitter.py` normalises to one URL; profiles, search and lists
   are rejected.
2. A video post downloads with yt-dlp; a photo post falls through to gallery-dl or FxTwitter.
3. A protected account answers "private", not "login required".
4. A video far over the cap fails as TOO_LARGE without downloading every rung.
5. `make lint` and `make test` pass.
6. Live check from the server: a video post, a photo post and a 39 MB video download; a protected
   post is refused as private; a 4K launch video is refused as too large.
