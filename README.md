# shakalizator

A Telegram bot that intentionally degrades media quality to the user's taste.
It handles photos, video, video notes, audio, voice messages and GIFs, and
turns them into crushed, blown out, pixelated, low-bitrate garbage, exactly
how you like it.

Featured mode: **hi-fi**, the opposite direction. The bot analyzes the image
with `ffmpeg signalstats` and improves it with adaptive white balance,
shadows lift, saturation boost, denoise and sharpening, including raw DNG
support.

## Features

- per-user persistent settings (SQLite)
- multi-step degradation config flow with inline keyboards
- effects: pixelate, "dumbphone", "lobit", gamut/distortion, bass boost,
  audio distortion, output re-encode
- hi-fi auto / hi-fi manual / raw DNG pipeline (measure-then-enhance)
- 8 localizations (`locales/*.xml`)

## Requirements

- Python 3.10+
- `ffmpeg` and `ffprobe` on `PATH`
- Telegram bot token from [@BotFather](https://t.me/BotFather)

## Run

```bash
pip install -r requirements.txt
cp .env.example .env   # then edit BOT_TOKEN
python main.py
```

Configuration is provided via environment variables. `BOT_TOKEN` is required.
Optional tuning (proxy, temp dir, ffmpeg limits, VAAPI, timeouts) is
documented in `.env.example`.

## Architecture

```
main.py                  entry point (polling, db init, temp cleanup)
src/config.py            env, paths, limits, pure helpers
src/db.py                sqlite user preferences (language, config, vpn)
src/effects.py           ffmpeg filter builders + image effect functions
src/media/               photo / audio / video processing (ffmpeg, vaapi + cpu)
src/handlers/            telegram command / callback / message handlers
src/ui.py                FSM states, config text + keyboard builders
src/i18n.py              xml-based localization (locales/*.xml)
src/ramfs.py             temporary file lifecycle management
```

## Security notes

- `ffmpeg` and `ffprobe` are invoked via `exec` (argument list, **no shell**),
  so there is no command injection. Only local file I/O is allowed
  (`-protocol_whitelist file`), so crafted media cannot reach the network.
- User-supplied strings (file names, custom parameters) are validated and
  escaped before being placed into filter strings. Numeric values fed to
  ffmpeg filters are clamped.
- `BOT_TOKEN` is read from the environment or a service `EnvironmentFile=`.
  Never commit it and never paste it into a unit file.
- Working files live under `SHAKALIZATOR_TEMP_DIR` outside the source tree.
  `data/` (SQLite) and `tmp/` are kept out of git via `.gitignore`.

## Deployment

Keep the temp directory outside the source tree
(default: `$XDG_CACHE_HOME/shakalizator` or `/var/tmp/shakalizator`). Deploy
atomically: copy into a staging directory, verify (`python -c "import bot"`),
then swap the live directory. On startup the bot runs `self_check()` and
refuses to start if source modules are missing.

## License

MIT. See [LICENSE](LICENSE).