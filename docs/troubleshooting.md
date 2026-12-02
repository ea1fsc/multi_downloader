# Troubleshooting

Work top-down: venv → libraries import → URL format → URL reachable → platform library error.

## Process will not start

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `python: command not found` | No Python on PATH | Install 3.12+ or use `python3`. |
| Syntax / version errors | Python older than 3.12 | See [Installation](installation.md). |
| `ModuleNotFoundError` | Venv not active or deps missing | `uv sync` (or `pip install -r requirements.txt`), then `uv run python common/check_libraries.py`. Without activating `.venv`, prefix commands with `uv run`. |
| `GUI dependencies are not installed` | `--gui` but PySide6 is missing | `uv sync` (or `pip install -r requirements.txt`), then `uv run python common/check_libraries.py`. |

## URL rejected

Twitter/X and YouTube URLs are rejected at the prompt when the regex does not match. With `--url`, a URL that does not match the chosen `--platform` is rejected before any network request (“Invalid … URL”, exit code `1`). Instagram accepts any `instagram.com` URL at the prompt; a URL without `/p/`, `/reel/`, or `/tv/` fails later with “Invalid Instagram URL format”. Use a **post or video** URL:

- Instagram: `/p/`, `/reel/`, or `/tv/` plus shortcode — not a profile.
- Twitter/X: `/status/<digits>` on `twitter.com` or `x.com`.
- YouTube: watch / `youtu.be` / shorts / embed with an 11-character id.

Details: [Platforms](platforms.md).

## “URL returned status code …” / accessibility check fails

The site could not be reached, or it answered HTTP 404 or 410 (deleted post or wrong link). Open the same URL in a browser on that machine. Login walls, region blocks, and rate limits (HTTP 401, 403, 429, …) do not stop here; they show up as an error from the platform library if it cannot fetch the post. There is no cookie flag in this CLI.

## Instagram HTTP 403

Anonymous `graphql/query` is often rate-limited. The module prints that explanation when `"403"` appears in the exception text.

- Wait a few minutes; do not hammer retries.
- Try another public post.
- This app does **not** load an Instaloader session file. Logging in with Instaloader yourself is outside this wrapper.

## Twitter: no downloadable media

The tweet has no `ext`/`formats` in yt-dlp. Images-only or text posts are not handled. Video posts can still fail if Twitter/yt-dlp extractor changes — upgrade `yt-dlp` in the venv.

## YouTube: “detected as a bot” or `RegexMatchError`

Messages such as `This request was detected as a bot` or `get_throttling_function_name: could not find match` mean the installed `pytubefix` no longer matches YouTube. The project requires `pytubefix>=11.2`. Upgrade it in the venv:

```bash
uv lock --upgrade-package pytubefix && uv sync   # uv
pip install -U pytubefix                         # pip
```

## YouTube: no streams for this mode

Empty stream lists mean that `--mode` (or the GUI YouTube mode) has no matching pytubefix streams. YouTube now offers very few progressive (`audio+video`) streams, usually only 360p, and only to some clients; the app already retries with other clients (see [Platforms](platforms.md)). If none works, use `video` and `audio` separately.

## Invalid output directory

With `--output`, the path must exist **before** start (`os.path.isdir`). Create the folder yourself.

In interactive mode, a missing or non-writable path is rejected and you are prompted again.

## Filename collisions

Every platform keeps the existing file and saves the new one as `name_1`, `name_2`, … The GUI can replace it instead: set `"collision_policy": "overwrite"` in `settings.json` ([Configuration](configuration.md)).

## Download another file / wrong URL reused

Older YouTube builds stuck on the first URL ([issue #3](https://github.com/ea1fsc/multi_downloader/issues/3)). Current YouTube loop asks “From the same URL?” after each file. Answer `n` to paste a new link.

## Tests fail on a clean clone

```bash
uv sync
uv run pytest
```

With pip: `pip install -r requirements.txt`, then `pytest`.

Need Python 3.12+. Tests monkeypatch network; they should not hit live Instagram/Twitter/YouTube. If they do, you changed the suite.

## Still stuck

Open a bug report with OS, Python version, platform, full URL **pattern** (you can redact ids), and the traceback. Do not paste session cookies or `.env` files.
