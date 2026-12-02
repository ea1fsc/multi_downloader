"""Background workers for long-running download tasks."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from app.domain.models import DownloadJob, DownloadOutcome, MediaInfo, Platform, ProgressEvent, YoutubeKind

if TYPE_CHECKING:
    from app.services.download_service import DownloadService


class DownloadSignals(QObject):
    progress = Signal(object)
    finished = Signal(object)


class DownloadTask(QRunnable):
    """Runs DownloadService.execute in a thread pool worker."""

    def __init__(
        self,
        service: DownloadService,
        job: DownloadJob,
        signals: DownloadSignals,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self._service = service
        self._job = job
        self._signals = signals
        self._cancel_event = cancel_event

    def run(self) -> None:
        def on_progress(ev: ProgressEvent) -> None:
            self._signals.progress.emit(ev)

        try:
            outcome: DownloadOutcome = self._service.execute(self._job, self._cancel_event, on_progress)
        except Exception as exc:  # noqa: BLE001
            outcome = DownloadOutcome(success=False, message=str(exc))
        self._signals.finished.emit(outcome)


def run_download_task(
    pool: QThreadPool,
    service: DownloadService,
    job: DownloadJob,
    cancel_event: threading.Event,
    signals: DownloadSignals,
) -> None:
    task = DownloadTask(service, job, signals, cancel_event)
    pool.start(task)


@dataclass(frozen=True)
class AnalyzeRequest:
    """One analysis; ``id`` lets the window drop results that are no longer wanted."""

    id: int
    platform: Platform
    url: str
    youtube_kind: YoutubeKind | None
    show_dialogs: bool


class AnalyzeSignals(QObject):
    finished = Signal(object, object, object)  # AnalyzeRequest, MediaInfo | None, Exception | None


class AnalyzeTask(QRunnable):
    """Runs DownloadService.analyze in a thread pool worker."""

    def __init__(self, service: DownloadService, request: AnalyzeRequest, signals: AnalyzeSignals) -> None:
        super().__init__()
        self._service = service
        self._request = request
        self._signals = signals

    def run(self) -> None:
        req = self._request
        info: MediaInfo | None = None
        error: Exception | None = None
        try:
            info = self._service.analyze(req.platform, req.url, youtube_kind=req.youtube_kind)
        except Exception as exc:  # noqa: BLE001 — shown by the window
            error = exc
        self._signals.finished.emit(req, info, error)
