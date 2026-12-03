# Step 16 — Files up to 2 GB through the self-hosted Bot API server

Branch `step-16-big-files` (on top of `step-15-twitter`). No contract change.

## Why
The public Bot API takes uploads up to 50 MB, and the workers push every file to it over HTTP,
which is slow and times out on bigger files. Bots that send 2 GB files run their own Bot API
server (`telegram-bot-api --local`): it talks MTProto to Telegram, accepts files up to 2000 MB
and, in local mode, reads them straight from disk given a `file://` path.

## Files
- `core/settings.py`: `TELEGRAM_API_LOCAL`; `job_timeout_s` (all extract attempts + the upload).
- `core/telegram.py`: `make_bot(local=...)`; `TelegramSender(local_files=...)` sends `file://`
  URIs instead of multipart uploads.
- `core/worker.py`: the arq job timeout now includes the upload; the janitor never deletes a
  folder younger than a job may live (it used to be 10 minutes, shorter than a big job).
- `gateway/main.py`: passes the local flag.
- `docker-compose.yml`, `deploy/compose.prod.yml`: shared `jobs` volume at `/tmp/jobs` in every
  worker and (read-only) in `telegram-bot-api`; restart policy and log rotation for it.
- `.env.example`, `docs/deploy.md`: the settings and the switch-over procedure.
- `tests/test_upload.py`.

## Done criteria
1. With `TELEGRAM_API_LOCAL=true` the sender passes `file:///…` URIs for single files and
   media groups; without it, it still uploads `FSInputFile`s.
2. The job timeout covers download and upload; the janitor's age is above it.
3. `make lint` and `make test` pass.
4. Live: the bot runs on the local Bot API server, and a video over 50 MB arrives in Telegram.
