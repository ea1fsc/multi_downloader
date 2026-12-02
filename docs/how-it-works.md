# How it works

All work happens in-process on your computer. Nothing is queued to a server we run.

```
you → multi_downloader.py
        ├── --gui  → ui/ (PySide6) → app/ services + adapters → platform libraries
        ├── --platform → Instagram | Twitter | YouTube module
        └── menu   → same modules
                    → requests GET (URL reachable?)
                    → platform library (metadata + download)
                    → file on disk
```

## Dispatcher

`multi_downloader.parse_args()` is optional. `--gui` / `-g` imports Qt lazily (`launch_gui`) so the terminal menu does not start a QApplication. Runtime libraries for both modes live in `requirements.txt`. If `--platform` is set (and `--gui` is not), `run_non_interactive` calls that module’s `main(...)` once and exits with its return code. Otherwise a `while` loop prints the numbered menu.

Each platform `main()` returns `0` or `1`. The menu treats non-zero as a generic error and continues.

## Shared helpers (`common/`)

| Piece | Role |
| --- | --- |
| `functions.check_url_accessibility` | `requests.get` without reading the body; fails only on a connection error, HTTP 404, or 410 |
| `functions.sanitize_filename` | Replace `\/*?:"<>|` with `_`, control characters with spaces; strip trailing dots/spaces; prefix Windows reserved names; cap at 200 bytes |
| `functions.strip_extension` | Drop a typed extension so it is not added twice |
| `functions.ask_yes_no` | `y/yes/n/no` |
| `functions.get_valid_download_directory` | Prompt + default Downloads/Descargas |
| `variables` | ASCII banners |
| `check_libraries` | Standalone dependency diagnostic (`python common/check_libraries.py`); not run at startup |

## Platform adapters

The terminal path calls `Instagram/`, `Twitter/`, and `YouTube/` directly. The GUI uses `app/adapters/` and `app/services/download_service.py` on top of the same libraries (`instaloader`, `yt-dlp`, `pytubefix`).

- **Instagram:** Instaloader context → shortcode → one media URL → fetch → extension from `Content-Type` → free file name → write.
- **Twitter:** yt-dlp extract then download; merge to mp4 when needed.
- **YouTube:** pytubefix stream filter → sort best quality first → user (or best) stream → download to a hidden temp file → move to the final name with the extension of the stream’s MIME type (temp file removed on cancel or error).

Libraries talk to third-party sites. HTML, APIs, and rate limits change without notice; that is why downloads can fail after a quiet period. See [Limitations](limitations.md).
