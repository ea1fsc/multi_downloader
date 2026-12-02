# Installation

Run from a clone of this repository. There is no Docker image and no published package on PyPI that this project maintains.

**Requirements**

- Python **3.12 or newer** (`.python-version` pins `3.12.4`)
- [uv](https://docs.astral.sh/uv/) (recommended), or `pip` and a virtual environment
- [ffmpeg](https://ffmpeg.org/download.html) on `PATH` (optional): merges separate video and audio for best-quality Twitter/X downloads (`apt install ffmpeg`, `pacman -S ffmpeg`, `brew install ffmpeg`, `winget install ffmpeg`)
- Network when you install packages and when you download media

## 1. Get the source

```bash
git clone https://github.com/ea1fsc/multi_downloader.git
cd multi_downloader
```

If you already have a copy, `cd` into that directory instead.

## 2. Install with uv (recommended)

From the repository root:

```bash
uv sync
```

This creates `.venv/` with the Python version from `.python-version` (uv downloads it if it is not installed) and installs the exact versions pinned in `uv.lock`: the runtime libraries plus pytest (dependency group `dev`). Use `uv sync --no-dev` to skip pytest.

Run commands inside the environment with `uv run` (no activation needed), or activate it with `source .venv/bin/activate` (Windows: `.venv\Scripts\activate`):

```bash
uv run multi-downloader --gui
uv run python multi_downloader.py
```

Then skip to [step 5](#5-check-libraries-optional). Steps 3 and 4 are the pip alternative.

## 3. Create a virtualenv (pip)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
```

`python` must be 3.12+. On some systems the binary is `python3`.

## 4. Install dependencies (pip)

From the repository root:

```bash
pip install -r requirements.txt
```

That file installs everything needed to run both the CLI and the GUI: `instaloader`, `pytubefix`, `requests`, `yt-dlp`, `PySide6`, `platformdirs`, and `pytest`.

Editable install from `pyproject.toml` (same runtime libraries; pytest is extra `dev`):

```bash
pip install -e .
pip install -e ".[dev]"    # pytest, if you did not use requirements.txt
```

`pyproject.toml` lists version `0.4.0`. Tagged releases in git and the root `CHANGELOG.md` use the same product version (current: **v0.4**).

## 5. Check libraries (optional)

```bash
python common/check_libraries.py
```

This imports `pytubefix`, `requests`, `instaloader`, `yt_dlp`, `PySide6`, and `platformdirs`. Missing packages get a hint to re-run `pip install -r requirements.txt`.

## 6. Run

```bash
python multi_downloader.py
python multi_downloader.py --gui
```

After `uv sync` or `pip install -e .`, the console script `multi-downloader` is equivalent to `python multi_downloader.py`.

Platform modules can also be started directly (see [Usage](usage.md)). Standalone binary: [Building](building.md).

## Tests (optional)

```bash
uv run pytest      # or `pytest` with the venv active
```

`pytest.ini` sets `testpaths = tests` and `pythonpath = .`. Tests do not download live media.

## Upgrading

With uv:

```bash
git pull
uv lock --upgrade   # move uv.lock to the latest allowed versions
uv sync
```

`uv sync` alone installs what `uv.lock` pins; run `uv lock --upgrade` (or `uv lock --upgrade-package yt-dlp`) to pick up new releases of `instaloader`, `pytubefix`, and `yt-dlp`.

With pip:

```bash
git pull
source .venv/bin/activate
pip install -U -r requirements.txt
```

`-U` matters: without it pip keeps already-installed versions of `instaloader`, `pytubefix`, and `yt-dlp`, and outdated platform libraries are the usual reason downloads stop working.

Re-run `python common/check_libraries.py` if a platform library started failing after an upgrade.

## Uninstall

Deactivate the venv and delete the clone (and `.venv` if you created it inside the repo). Downloaded media stays in the folder you chose; the program does not uninstall those files.
