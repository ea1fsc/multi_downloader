"""Instagram operations for the application layer."""

from __future__ import annotations

import os
from typing import Callable

import instaloader

from app.domain.errors import DownloadCancelled, DownloadError, ValidationError
# URL patterns live with the CLI module so both paths accept the same URLs.
from Instagram.instagram_downloader import (  # noqa: F401
    INSTAGRAM_URL_REGEX,
    download_media,
    extract_shortcode,
    is_valid_instagram_url,
)


def preview_post(url: str) -> dict:
    """Load post metadata for preview (may raise)."""
    loader = instaloader.Instaloader(save_metadata=False, download_comments=False)
    shortcode = extract_shortcode(url)
    post = instaloader.Post.from_shortcode(loader.context, shortcode)
    return {
        "shortcode": shortcode,
        "caption": post.caption[:200] + "…" if post.caption and len(post.caption) > 200 else post.caption,
        "is_video": post.is_video,
        "owner": post.owner_username,
    }


def download_post(
    url: str,
    output_dir: str,
    filename_stem: str | None,
    cancel_event,
    on_progress: Callable[[float | None, str], None] | None = None,
    overwrite: bool = False,
) -> str:
    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled()

    loader = instaloader.Instaloader(save_metadata=False, download_comments=False)
    try:
        shortcode = extract_shortcode(url)
        post = instaloader.Post.from_shortcode(loader.context, shortcode)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    except Exception as exc:
        raise DownloadError(f"Could not load Instagram post: {exc}") from exc

    if not os.path.isdir(output_dir):
        raise ValidationError(f"Invalid output directory: {output_dir}")
    if not os.access(output_dir, os.W_OK):
        raise ValidationError(f"Directory is not writable: {output_dir}")

    extension = ".mp4" if post.is_video else ".jpg"
    requested = filename_stem.strip() if filename_stem else ""
    media_url = post.video_url if post.is_video else post.url

    if cancel_event is not None and cancel_event.is_set():
        raise DownloadCancelled()
    if on_progress:
        on_progress(None, "Downloading media…")
    try:
        final_file = download_media(
            loader, media_url, output_dir, requested, shortcode, post.date_local, extension, overwrite
        )
    except Exception as exc:
        err = str(exc)
        if "403" in err:
            raise DownloadError(
                "Instagram blocked the request (HTTP 403). Try again later or use an authenticated session."
            ) from exc
        raise DownloadError(f"Instagram download failed: {exc}") from exc

    if on_progress:
        on_progress(1.0, f"Saved: {final_file}")
    return final_file
