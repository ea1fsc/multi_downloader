"""Behavior tests for platform downloader flows."""

from __future__ import annotations

import os

import pytest

from Instagram import instagram_downloader as ig
from Twitter import twitter_downloader as tw
from YouTube import youtube_downloader as yt


def test_instagram_main_success_exit(monkeypatch):
    monkeypatch.setattr(ig, "get_instagram_url", lambda: "https://www.instagram.com/p/ABC123DEF45/")
    monkeypatch.setattr(ig.func, "check_url_accessibility", lambda _url: True)
    monkeypatch.setattr(ig, "download_instagram_post", lambda _url, output_dir=None: True)
    monkeypatch.setattr(ig.func, "ask_yes_no", lambda _prompt: False)
    assert ig.main() == 0


def test_twitter_main_returns_zero_after_download(monkeypatch):
    monkeypatch.setattr(tw, "request_twitter_url", lambda: "https://x.com/user/status/1234567890")
    monkeypatch.setattr(tw.func, "check_url_accessibility", lambda _url: True)
    monkeypatch.setattr(tw, "get_tweet_info", lambda _url: {"ext": "mp4", "title": "a", "formats": [1]})
    monkeypatch.setattr(tw, "confirm_tweet", lambda _info: True)
    monkeypatch.setattr(
        tw,
        "download_tweet_video",
        lambda _url, _info, output_dir=None: (True, "/tmp"),
    )
    monkeypatch.setattr(tw, "ask_download_another", lambda: False)
    assert tw.main() == 0


def test_youtube_main_returns_zero_when_user_stops(monkeypatch):
    class FakeYt:
        title = "video-title"

    monkeypatch.setattr(yt, "request_url", lambda: "https://youtu.be/dQw4w9WgXcQ")
    monkeypatch.setattr(yt.func, "check_url_accessibility", lambda _url: True)
    monkeypatch.setattr(yt, "build_and_confirm_yt", lambda _url, assume_yes=False: (True, FakeYt()))
    monkeypatch.setattr(yt, "ask_mode", lambda: "audio")
    monkeypatch.setattr(yt, "get_streams_by_format", lambda _yt, _kind: ["stream"])
    monkeypatch.setattr(yt, "choose_stream", lambda _streams, _label, auto_select=False: "stream")
    monkeypatch.setattr(yt, "download_stream", lambda _stream, _title, output_dir=None: True)
    monkeypatch.setattr(yt, "ask_another_and_same_url", lambda: (False, False))
    assert yt.main() == 0


class _FakeStream:
    def __init__(self, abr=None, resolution=None, fps=None):
        self.abr = abr
        self.resolution = resolution
        self.fps = fps
        self.mime_type = "audio/mp4"
        self.codecs = ["codec"]
        self.filesize_mb = 1.0


class _FakeStreamQuery(list):
    def filter(self, **_kwargs):
        return self


class _FakeYoutube:
    def __init__(self, streams):
        self.streams = _FakeStreamQuery(streams)


def test_youtube_audio_streams_sorted_by_bitrate_desc():
    low, high, mid = _FakeStream(abr="48kbps"), _FakeStream(abr="160kbps"), _FakeStream(abr="128kbps")
    streams = yt.get_streams_by_format(_FakeYoutube([low, high, mid]), "audio")
    assert streams == [high, mid, low]


def test_youtube_video_streams_sorted_by_resolution_then_fps():
    hd30 = _FakeStream(resolution="1080p", fps=30)
    hd60 = _FakeStream(resolution="1080p", fps=60)
    sd = _FakeStream(resolution="480p", fps=30)
    unknown = _FakeStream()
    streams = yt.get_streams_by_format(_FakeYoutube([sd, unknown, hd30, hd60]), "video")
    assert streams == [hd60, hd30, sd, unknown]


def test_youtube_auto_select_picks_best_audio():
    low, high = _FakeStream(abr="48kbps"), _FakeStream(abr="160kbps")
    streams = yt.get_streams_by_format(_FakeYoutube([low, high]), "audio")
    assert yt.choose_stream(streams, "audio", auto_select=True) is high


def test_youtube_stream_extension_uses_real_container():
    def stream(mime):
        s = _FakeStream()
        s.mime_type = mime
        return s

    assert yt.stream_extension(stream("audio/mp4"), "x.m4a") == ".m4a"
    assert yt.stream_extension(stream("audio/webm"), "x.m4a") == ".webm"
    assert yt.stream_extension(stream("video/mp4"), "x.mp4") == ".mp4"
    assert yt.stream_extension(stream(None), "x.m4a") == ".m4a"


def test_youtube_final_file_stem_strips_extension_and_never_empty():
    assert yt.final_file_stem("song.webm", ".webm") == "song"
    assert yt.final_file_stem("", ".webm") == "youtube_media"


def test_preset_url_must_match_platform(monkeypatch):
    def unreachable(_url):
        raise AssertionError("network check must not run for an invalid URL")

    for module in (ig, tw, yt):
        monkeypatch.setattr(module.func, "check_url_accessibility", unreachable)
    assert yt.main(preset_url="https://example.com/video", assume_yes=True) == 1
    assert tw.main(preset_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", assume_yes=True) == 1
    assert ig.main(preset_url="https://example.com/p/ABC/", assume_yes=True) == 1


def test_twitter_cli_reports_saved_file(monkeypatch, tmp_path):
    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def download(self, _urls):
            for hook in self.opts["post_hooks"]:
                hook(str(tmp_path / "clip.mp4"))

    monkeypatch.setattr(tw.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr("builtins.input", lambda _prompt: "")
    ok, path = tw.download_tweet_video("https://x.com/u/status/1", {"title": "clip"}, output_dir=str(tmp_path))
    assert ok and path == str(tmp_path / "clip.mp4")


class _ProgressiveQuery(list):
    def filter(self, progressive=False, **_kwargs):
        return _ProgressiveQuery(s for s in self if s.is_progressive) if progressive else self

    def first(self):
        return self[0] if self else None


class _ProgressiveStream:
    def __init__(self, progressive, blocked=False):
        self.is_progressive = progressive
        self.itag = 18
        self._blocked = blocked

    @property
    def filesize(self):
        if self._blocked:
            raise RuntimeError("HTTP Error 403: Forbidden")
        return 1024

    @property
    def filesize_mb(self):
        return self.filesize / 1024 / 1024


class _ClientYoutube:
    def __init__(self, client, progressive, blocked=False):
        self.client = client
        self.streams = _ProgressiveQuery([_ProgressiveStream(progressive, blocked)])


def test_progressive_falls_back_to_client_with_progressive_streams(monkeypatch):
    clients_tried = []

    def fake_youtube(_url, client):
        clients_tried.append(client)
        # ANDROID lists nothing; ANDROID_VR lists itag 18 but YouTube answers 403; MWEB works.
        return _ClientYoutube(client, progressive=client != "ANDROID", blocked=client == "ANDROID_VR")

    monkeypatch.setattr(yt.pyt, "YouTube", fake_youtube)
    result = yt.with_progressive_streams("https://youtu.be/x", _ClientYoutube("VISION_OS", progressive=False))
    assert result.client == "MWEB"
    assert clients_tried == ["ANDROID", "ANDROID_VR", "MWEB"]


def test_stream_size_mb_is_none_when_lookup_fails():
    assert yt.stream_size_mb(_ProgressiveStream(True, blocked=True)) is None
    assert yt.stream_size_mb(_ProgressiveStream(True)) == 1024 / 1024 / 1024


def test_display_stream_info_survives_blocked_size(capsys):
    stream = _ProgressiveStream(True, blocked=True)
    stream.mime_type, stream.codecs, stream.resolution, stream.fps, stream.abr = "video/mp4", ["avc1"], "360p", 30, None
    yt.display_stream_info(1, stream, "audio+video")
    assert "Approx size: N/A" in capsys.readouterr().out


def test_progressive_keeps_default_client_when_it_has_streams(monkeypatch):
    monkeypatch.setattr(yt.pyt, "YouTube", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no fallback")))
    original = _ClientYoutube("VISION_OS", progressive=True)
    assert yt.with_progressive_streams("https://youtu.be/x", original) is original


class _WritingStream:
    """Mimics pytubefix Stream.download: writes output_path/filename (or the default name)."""

    mime_type = "audio/webm"
    default_filename = "Video title.m4a"

    def __init__(self, interrupt=False, fail=False):
        self.interrupt = interrupt
        self.fail = fail
        self.calls = []

    def download(self, output_path=None, filename=None, skip_existing=True, interrupt_checker=None):
        self.calls.append({"filename": filename, "skip_existing": skip_existing})
        path = os.path.join(output_path, filename or self.default_filename)
        with open(path, "wb") as fh:
            fh.write(b"partial")
            if self.fail:
                raise RuntimeError("network down")
            if self.interrupt:
                return None
            fh.write(b" media")
        return path


def test_download_stream_to_never_touches_default_named_file(tmp_path):
    user_file = tmp_path / _WritingStream.default_filename
    user_file.write_bytes(b"MY OWN FILE")
    stream = _WritingStream()
    final = yt.download_stream_to(stream, str(tmp_path), "custom name")
    assert final == str(tmp_path / "custom name.webm")
    assert user_file.read_bytes() == b"MY OWN FILE"
    assert (tmp_path / "custom name.webm").read_bytes() == b"partial media"
    assert stream.calls[0]["filename"] != _WritingStream.default_filename
    assert stream.calls[0]["skip_existing"] is False
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Video title.m4a", "custom name.webm"]


def test_download_stream_to_removes_temp_file_when_interrupted(tmp_path):
    assert yt.download_stream_to(_WritingStream(interrupt=True), str(tmp_path), "x") is None
    assert list(tmp_path.iterdir()) == []


def test_download_stream_to_removes_temp_file_on_error(tmp_path):
    with pytest.raises(RuntimeError):
        yt.download_stream_to(_WritingStream(fail=True), str(tmp_path), "x")
    assert list(tmp_path.iterdir()) == []


def test_download_stream_to_keeps_default_file_permissions(tmp_path):
    final = yt.download_stream_to(_WritingStream(), str(tmp_path), "x")
    probe = tmp_path / "probe"
    probe.write_bytes(b"")
    assert os.stat(final).st_mode & 0o777 == os.stat(probe).st_mode & 0o777


class _FakeIgResponse:
    def __init__(self, content_type):
        self.headers = {"Content-Type": content_type} if content_type else {}


class _FakeIgContext:
    def __init__(self, content_type, fail=False):
        self.content_type = content_type
        self.fail = fail

    def get_raw(self, _url):
        return _FakeIgResponse(self.content_type)

    def write_raw(self, _resp, filename):
        with open(filename + ".temp", "wb") as fh:
            fh.write(b"media")
            if self.fail:
                raise ConnectionError("connection reset")
        os.replace(filename + ".temp", filename)


class _FakeIgLoader:
    def __init__(self, content_type, fail=False):
        self.context = _FakeIgContext(content_type, fail)


def _ig_download(tmp_path, content_type, name="", fail=False):
    import datetime

    loader = _FakeIgLoader(content_type, fail)
    mtime = datetime.datetime(2024, 1, 2, 3, 4, 5)
    return ig.download_media(loader, "https://cdn/x", str(tmp_path), name, "ABC", mtime, ".jpg")


@pytest.mark.parametrize(
    ("content_type", "ext"),
    [("image/jpeg", ".jpg"), ("image/webp; charset=binary", ".webp"), ("video/mp4", ".mp4"),
     ("application/octet-stream", ".jpg"), (None, ".jpg"), ("image/../../x", ".jpg")],
)
def test_instagram_extension_from_content_type(content_type, ext):
    assert ig.extension_from_content_type(content_type, ".jpg") == ext


def test_instagram_download_uses_real_extension(tmp_path):
    path = _ig_download(tmp_path, "image/webp")
    assert path == str(tmp_path / "ABC.webp")
    assert os.path.getsize(path) == 5


def test_instagram_download_never_skips_existing_file(tmp_path):
    (tmp_path / "ABC.webp").write_bytes(b"older")
    path = _ig_download(tmp_path, "image/webp")
    assert path == str(tmp_path / "ABC_1.webp")
    assert (tmp_path / "ABC.webp").read_bytes() == b"older"


def test_instagram_download_does_not_duplicate_typed_extension(tmp_path):
    assert _ig_download(tmp_path, "image/webp", name="holiday.jpg") == str(tmp_path / "holiday.webp")


def test_instagram_download_removes_temp_on_failure(tmp_path):
    with pytest.raises(ConnectionError):
        _ig_download(tmp_path, "image/jpeg", fail=True)
    assert list(tmp_path.iterdir()) == []


class _TruncatedStream(_WritingStream):
    """Writes fewer bytes than announced, like pytubefix after a swallowed HTTP 404."""

    def __init__(self, filesize, written):
        super().__init__()
        self.filesize = filesize
        self._written = written

    def download(self, output_path=None, filename=None, skip_existing=True, interrupt_checker=None):
        path = os.path.join(output_path, filename)
        with open(path, "wb") as fh:
            fh.write(b"x" * self._written)
        return path


def test_download_stream_to_rejects_truncated_download(tmp_path):
    with pytest.raises(yt.IncompleteDownloadError, match="received 3 of 10 bytes"):
        yt.download_stream_to(_TruncatedStream(filesize=10, written=3), str(tmp_path), "x")
    assert list(tmp_path.iterdir()) == []


def test_download_stream_to_rejects_empty_download_without_known_size(tmp_path):
    stream = _TruncatedStream(filesize=None, written=0)
    with pytest.raises(yt.IncompleteDownloadError):
        yt.download_stream_to(stream, str(tmp_path), "x")
    assert list(tmp_path.iterdir()) == []


def test_download_stream_to_accepts_complete_download(tmp_path):
    final = yt.download_stream_to(_TruncatedStream(filesize=10, written=10), str(tmp_path), "x")
    assert os.path.getsize(final) == 10


@pytest.mark.parametrize("mode", ["audio", "audio+video"])
@pytest.mark.parametrize("one_shot, expected", [(True, 1), (False, 0)])
def test_youtube_cli_reports_stream_listing_errors(monkeypatch, capsys, tmp_path, mode, one_shot, expected) -> None:
    class BlockedVideo:
        title = "t"

        @property
        def streams(self):
            raise RuntimeError("bot detection")

    url = "https://youtu.be/AAAAAAAAAAA"
    monkeypatch.setattr(yt.func, "check_url_accessibility", lambda *_a, **_k: True)
    monkeypatch.setattr(yt, "request_url", lambda: url)
    monkeypatch.setattr(yt, "build_and_confirm_yt", lambda *_a, **_k: (True, BlockedVideo()))

    code = yt.main(
        preset_url=url if one_shot else None, output_dir=str(tmp_path), assume_yes=True, preset_mode=mode
    )

    assert code == expected
    assert "Could not list streams: bot detection" in capsys.readouterr().out


@pytest.mark.parametrize("overwrite, name", [(False, "x_2.webm"), (True, "x.webm")])
def test_youtube_collision_policy(tmp_path, overwrite, name):
    (tmp_path / "x.webm").write_bytes(b"OLD")
    (tmp_path / "x_1.webm").write_bytes(b"OLD")
    final = yt.download_stream_to(_WritingStream(), str(tmp_path), "x", overwrite=overwrite)
    assert final == str(tmp_path / name)
    assert (tmp_path / name).read_bytes() == b"partial media"
    assert (tmp_path / "x.webm").read_bytes() == (b"partial media" if overwrite else b"OLD")


def test_instagram_overwrite_keeps_name(tmp_path):
    (tmp_path / "x.jpg").write_bytes(b"OLD")
    assert ig.build_target_stem(str(tmp_path), "x", "ABC", ".jpg", overwrite=True) == str(tmp_path / "x")


@pytest.mark.parametrize(
    "existing, stem",
    [("clip.mp4", "clip_1"), ("CLIP.webm", "clip_1"), ("clip.f137.mp4", "clip_1"), ("clip.fhttp-2176.mp4", "clip_1"),
     ("clip.mp4.part", "clip"), ("clip.f137.mp4.part", "clip"), ("clip.part", "clip"),
     ("clip. Part two.mp4", "clip"), ("clips.mp4", "clip")],
)
def test_twitter_output_template_avoids_existing_files(tmp_path, existing, stem):
    (tmp_path / existing).write_bytes(b"OLD")
    assert tw.build_output_template(tmp_path, "clip") == str(tmp_path / f"{stem}.%(ext)s")
    assert tw.build_output_template(tmp_path, "clip", overwrite=True) == str(tmp_path / "clip.%(ext)s")


@pytest.mark.parametrize("overwrite, name", [(False, "same_1.mp4"), (True, "same.mp4")])
def test_twitter_collision_policy_with_real_ytdlp(tmp_path, overwrite, name):
    import functools
    import http.server
    import threading

    from app.adapters import twitter_adapter

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    www, out = tmp_path / "www", tmp_path / "out"
    www.mkdir()
    out.mkdir()
    (www / "a.mp4").write_bytes(b"NEW CONTENT")
    (out / "same.mp4").write_bytes(b"OLD")
    (out / f"{name}.part").write_bytes(b"NEW")  # leftover that must not be resumed
    handler = functools.partial(QuietHandler, directory=str(www))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            saved = twitter_adapter.download_tweet(
                f"http://127.0.0.1:{server.server_port}/a.mp4", {}, str(out), "same", None, overwrite=overwrite
            )
        finally:
            server.shutdown()
    assert saved == str(out / name)
    assert (out / name).read_bytes() == b"NEW CONTENT"
    assert (out / "same.mp4").read_bytes() == (b"NEW CONTENT" if overwrite else b"OLD")


@pytest.mark.parametrize(
    "available, expected", [(True, "bestvideo+bestaudio/best"), (False, "best/bestvideo+bestaudio")]
)
def test_twitter_format_depends_on_ffmpeg(monkeypatch, available, expected):
    monkeypatch.setattr(tw, "FFmpegPostProcessor", lambda: type("PP", (), {"available": available})())
    assert tw.select_format() == (expected, available)
