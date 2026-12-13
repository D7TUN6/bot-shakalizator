# shakalizator

A Telegram bot that intentionally degrades media quality to the user's taste.
It handles photos, video, video notes, audio and voice messages, and turns
them into crushed, blown out, pixelated, low-bitrate garbage, exactly how you
like it.

Featured mode: **hi-fi**, the opposite direction. The bot analyzes the image
with `ffmpeg signalstats` and improves it with adaptive white balance,
shadows lift, saturation boost, denoise and sharpening, including raw DNG
support.

## Features

- per-user persistent settings in SQLite (`data/users.db`)
- open configuration sessions survive a restart (`data/fsm.json`)
- multi-step degradation config flow with inline keyboards
- effects: pixelate, dumbphone, lobit, ultra shakal preset, aac flanger
  (1 kbit/s AAC then OGG), dtunizer palette dithering with
  `assets/dtunizer_palette.png` (photo and video), SSTV frame-by-frame
  encode/decode (photo and video), SSTV arthouse with a mismatched
  encode/decode colour space, gamut/distortion,
  bass boost, audio distortion, +5000 volume (audio and video), chew
  (audio and photo), glitch, output re-encode
- video codecs: H.264, H.263+, HuffYUV, Ut Video, ASV2, WMV1 and MS Video 1,
  including an MS Video 1 to MP4 glitch preset for Telegram playback
- cache for the last file per user: reopen it with another preset or
  re-shakalize the result without uploading again
- hi-fi auto, hi-fi manual and raw DNG pipeline (measure then enhance)
- hi-fi lite for photos: light JPEG compression at a 1280 px cap
- 8 localizations (`locales/*.xml`)
- `/stats` limited to configured admin accounts

## Requirements

- Python 3.10+
- `ffmpeg` and `ffprobe` on `PATH` (with `libx264`, `libmp3lame`, `libopus`)
- `dcraw` for raw photo demosaicing
- Telegram bot token from [@BotFather](https://t.me/BotFather)

The default upload and output limit is 2000 MB, which matches a local
`telegram-bot-api` server. The public Bot API only allows 20 MB downloads and
50 MB uploads, so lower `SHAKALIZATOR_MAX_INPUT_MB` and
`SHAKALIZATOR_MAX_OUTPUT_MB` if you use it directly.

## Run

```bash
pip install -r requirements.txt
cp .env.example .env   # then set BOT_TOKEN
python main.py
```

`main.py` reads `.env` next to itself, then the process environment. Values
already present in the environment win, so a systemd `EnvironmentFile=` can
supply the token without a `.env`.

Required:

- `BOT_TOKEN`

Optional:

- `BOT_API_URL`: base URL of a local Bot API server, for example
  `http://127.0.0.1:8082`
- `SHAKALIZATOR_TEMP_DIR`: working directory, defaults to
  `$XDG_CACHE_HOME/shakalizator` or `/var/tmp/shakalizator`
- `SHAKALIZATOR_DATA_DIR`: SQLite directory, defaults to `data/`
- `SHAKALIZATOR_MAX_INPUT_MB` and `SHAKALIZATOR_MAX_OUTPUT_MB`: defaults 2000
- `SHAKALIZATOR_FFMPEG_LIMIT`, `SHAKALIZATOR_FFMPEG_TIMEOUT`: parallel ffmpeg
  jobs and timeout, defaults `min(3, CPU count)` and 300
- `SHAKALIZATOR_WORKERS`: CPU worker threads for SSTV frame and photo bands,
  default `min(CPU count, 4)`
- `SHAKALIZATOR_MAX_CONCURRENT_UPDATES`: Telegram update tasks, default 8
- `SHAKALIZATOR_TEMP_MAX_AGE`: seconds before abandoned temp dirs are removed,
  default 86400
- `SHAKALIZATOR_CACHE_MAX_MB`: largest file kept for reopen and re-shakalize,
  default 256
- `SHAKALIZATOR_CACHE_TTL`: seconds before cached files expire, default 86400
- `SHAKALIZATOR_USE_VAAPI`, `SHAKALIZATOR_VAAPI_DEVICE`: hardware encoding,
  default on and `/dev/dri/renderD128`
- `SHAKALIZATOR_ADMIN_USERNAMES`: comma separated, default `d7tun6`
- `SHAKALIZATOR_ADMIN_IDS`: comma separated numeric Telegram IDs

`botcommon.py` is optional. When it is next to the service directory, `/force`
and `/stats` reuse the shared bot replies. Without it the bot still starts and
`/stats` reports that host stats are unavailable.

## Architecture

```
main.py                  entry point: polling, commands, callbacks
src/codecs.py            video codec table and output extensions
src/config.py            env, paths, limits, self check, helpers
src/db.py                sqlite user preferences and migrations
src/effects.py           ffmpeg filter builders and image effects
src/media/               photo, audio and video processing
src/media/workpool.py    bounded CPU pool for parallel SSTV work
src/handlers/            commands, callbacks and message handlers
src/ui.py                config text, keyboards and custom-step parsers
src/i18n.py              xml localization with en and ru fallbacks
locales/                 one file per language
tests/                   unit tests
```

Runtime files:

- `data/users.db`: per-user language, vpn hint and hi-fi defaults
- `data/fsm.json`: in-progress config sessions
- `tmp/`: per-request working directories, removed after processing
- `tmp/cache/`: last source and result per user, used by the reopen and
  re-shakalize buttons

## Tests

```bash
python -m unittest discover -s tests -v
```

## Security notes

- `ffmpeg` and `ffprobe` run through an argument list, never a shell.
- Local files only: every ffmpeg call gets `-protocol_whitelist file`, so a
  crafted media file cannot open network protocols.
- User-supplied names and custom parameters are validated, and numeric values
  passed to filters are clamped.
- `BOT_TOKEN` is never written to disk by the bot. Use an environment file or
  a secret manager.
- Files over the configured limit are rejected before download.

## Deployment

Keep the temp directory outside the source tree. The working tree can be
read-only apart from `data/` and the temp directory. On startup the bot runs
`self_check()`, which fails fast when a source module or locale key is missing,
the locale set does not match `en.xml`, ffmpeg is unavailable, or the temp
directory is not writable.

The NixOS module in `~/files/system` runs the bot as a systemd service with
`ProtectSystem=strict`, a read-only home and writable bind paths for `data/`
and the temp directory.

## License

MIT. See [LICENSE](LICENSE).


## Container

The repo ships a distroless `Containerfile`:

```sh
podman build -t docker.io/d7tun6/bot-shakalizator:latest .
podman run --rm --userns=keep-id -v ./userdata:/data docker.io/d7tun6/bot-shakalizator:latest
```

Code in the image is read-only at runtime; state lives in the `/data` mount.
Mount userdata at /data (users.db, fsm.json and tmp/). Point SHAKALIZATOR_TEMP_DIR at a large scratch mount for big videos.
