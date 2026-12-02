"""Primary desktop window: download flow, history, and settings."""

from __future__ import annotations

import html
import os
import threading
from pathlib import Path

from PySide6.QtCore import QThreadPool, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.domain.models import DownloadJob, MediaInfo, Platform, ProgressStage, StreamOption, YoutubeKind
from app.services.download_service import DownloadService
from app.services.history_service import HistoryService
from app.services.settings_service import SettingsService
from common import functions as func
from ui.workers import AnalyzeRequest, AnalyzeSignals, AnalyzeTask, DownloadSignals, run_download_task


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Multi Downloader")
        self.resize(920, 640)

        self._settings_svc = SettingsService()
        self._history_svc = HistoryService()
        self._download_svc = DownloadService()
        self._settings = self._settings_svc.load()

        self._pool = QThreadPool.globalInstance()
        self._cancel_event = threading.Event()
        self._download_running = False
        self._download_signals = DownloadSignals()
        self._download_signals.progress.connect(self._on_download_progress)
        self._download_signals.finished.connect(self._on_download_finished)

        # Own pool: analyses must not take the worker threads downloads need.
        self._analyze_pool = QThreadPool(self)
        self._analyze_signals = AnalyzeSignals()
        self._analyze_signals.finished.connect(self._on_analyze_finished)
        # Increased whenever a pending analysis stops being wanted; its result is then dropped.
        self._analyze_id = 0

        self._last_job: DownloadJob | None = None
        self._last_job_title: str | None = None
        self._last_analyzed_title: str | None = None
        self._last_youtube_streams: list[StreamOption] = []
        # URL/mode of the last successful analysis; a download must match them.
        self._analyzed_url: str | None = None
        self._analyzed_kind: YoutubeKind | None = None
        # File name filled in by the last analysis (None when typed by the user).
        self._auto_filled_name: str | None = None
        self._sort_fields_kind: YoutubeKind | None = None

        # Created before the UI: building it triggers handlers that stop the timer.
        self._analyze_timer = QTimer(self)
        self._analyze_timer.setSingleShot(True)
        self._analyze_timer.setInterval(500)
        self._analyze_timer.timeout.connect(self._on_auto_analyze_timeout)

        self._build_ui()
        self._apply_settings_to_ui()

    def _build_ui(self) -> None:
        tabs = QTabWidget()
        tabs.addTab(self._build_download_tab(), "Download")
        tabs.addTab(self._build_history_tab(), "History")
        tabs.addTab(self._build_settings_tab(), "Settings")
        self.setCentralWidget(tabs)

    def _build_download_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        form = QFormLayout()
        self._download_form = form
        self._platform_combo = QComboBox()
        self._platform_combo.addItem("YouTube", Platform.YOUTUBE)
        self._platform_combo.addItem("Twitter/X", Platform.TWITTER)
        self._platform_combo.addItem("Instagram", Platform.INSTAGRAM)
        self._platform_combo.currentIndexChanged.connect(self._on_platform_changed)

        self._url_edit = QLineEdit()
        self._url_edit.setPlaceholderText("Paste media URL…")
        self._url_edit.textChanged.connect(self._invalidate_analysis)

        self._yt_kind_combo = QComboBox()
        self._yt_kind_combo.addItem("Audio only", YoutubeKind.AUDIO)
        self._yt_kind_combo.addItem("Video only (no audio)", YoutubeKind.VIDEO)
        self._yt_kind_combo.addItem("Video + audio (progressive ≤720p)", YoutubeKind.AUDIO_VIDEO)
        self._yt_kind_combo.currentIndexChanged.connect(self._on_youtube_kind_changed)

        self._analyze_btn = QPushButton("Analyze")
        self._analyze_btn.clicked.connect(self._on_analyze)

        row_url = QHBoxLayout()
        row_url.addWidget(self._url_edit, stretch=1)
        row_url.addWidget(self._analyze_btn)

        form.addRow("Platform", self._platform_combo)
        form.addRow("YouTube mode", self._yt_kind_combo)
        form.addRow("URL", row_url)

        self._info_label = QLabel("Analyze a URL to see details and available streams.")
        self._info_label.setWordWrap(True)
        # Rich text on purpose (bold title); remote values are escaped before display.
        self._info_label.setTextFormat(Qt.TextFormat.RichText)

        self._stream_combo = QComboBox()
        self._stream_combo.setEnabled(False)
        self._sort_field_combo = QComboBox()
        self._sort_order_combo = QComboBox()
        self._sort_order_combo.addItem("Ascending", "asc")
        self._sort_order_combo.addItem("Descending", "desc")
        # Best quality first by default (matches the CLI's stream order).
        self._sort_order_combo.setCurrentIndex(self._sort_order_combo.findData("desc"))
        self._sort_field_combo.currentIndexChanged.connect(self._on_stream_sort_changed)
        self._sort_order_combo.currentIndexChanged.connect(self._on_stream_sort_changed)
        self._refresh_sort_fields_for_kind(self._current_youtube_kind())

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Optional custom file name (without extension)")

        self._dir_edit = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_output_dir)
        dir_row = QHBoxLayout()
        dir_row.addWidget(self._dir_edit, stretch=1)
        dir_row.addWidget(browse)

        form.addRow("Details", self._info_label)
        form.addRow("Sort streams by", self._sort_field_combo)
        form.addRow("Order", self._sort_order_combo)
        form.addRow("Stream", self._stream_combo)
        form.addRow("File name", self._name_edit)
        form.addRow("Save to", dir_row)

        layout.addLayout(form)

        self._progress = QProgressBar()
        self._progress.setRange(0, 1000)
        self._progress.setValue(0)
        self._progress.setTextVisible(True)

        # Plain text: log lines include titles and error messages from remote sites.
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMinimumHeight(180)

        btn_row = QHBoxLayout()
        self._download_btn = QPushButton("Download")
        self._download_btn.clicked.connect(self._on_download)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(self._download_btn)
        btn_row.addWidget(self._cancel_btn)
        btn_row.addStretch(1)

        layout.addWidget(self._progress)
        layout.addLayout(btn_row)
        layout.addWidget(QLabel("Log"))
        layout.addWidget(self._log)

        self._on_platform_changed()
        return page

    def _history_title_for_entry(self) -> str | None:
        return self._last_analyzed_title or self._name_edit.text().strip() or None

    def _build_history_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self._history_table = QTableWidget(0, 6)
        self._history_table.setHorizontalHeaderLabels(
            ["When", "Platform", "URL", "Title", "Status", "Output"]
        )
        self._history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_history)
        open_folder = QPushButton("Open output folder")
        open_folder.clicked.connect(self._open_selected_history_folder)
        clear_history = QPushButton("Clear history")
        clear_history.clicked.connect(self._clear_history)

        row = QHBoxLayout()
        row.addWidget(refresh)
        row.addWidget(open_folder)
        row.addWidget(clear_history)
        row.addStretch(1)

        layout.addLayout(row)
        layout.addWidget(self._history_table)
        self._refresh_history()
        return page

    def _build_settings_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        box = QGroupBox("Default download folder")
        form = QFormLayout(box)
        self._settings_dir_edit = QLineEdit()
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse_settings_dir)
        row = QHBoxLayout()
        row.addWidget(self._settings_dir_edit, stretch=1)
        row.addWidget(b)
        form.addRow("Folder", row)

        save = QPushButton("Save settings")
        save.clicked.connect(self._save_settings)

        layout.addWidget(box)
        layout.addWidget(save)
        layout.addStretch(1)
        return page

    def _apply_settings_to_ui(self) -> None:
        default_dir = self._settings.default_download_dir or func.get_default_download_directory()
        if default_dir:
            self._dir_edit.setText(default_dir)
            self._settings_dir_edit.setText(default_dir)

    def _on_platform_changed(self) -> None:
        plat = self._current_platform()
        is_yt = plat == Platform.YOUTUBE
        yt_mode_label = self._download_form.labelForField(self._yt_kind_combo)
        stream_label = self._download_form.labelForField(self._stream_combo)
        sort_field_label = self._download_form.labelForField(self._sort_field_combo)
        sort_order_label = self._download_form.labelForField(self._sort_order_combo)
        if yt_mode_label is not None:
            yt_mode_label.setVisible(is_yt)
        if stream_label is not None:
            stream_label.setVisible(is_yt)
        if sort_field_label is not None:
            sort_field_label.setVisible(is_yt)
        if sort_order_label is not None:
            sort_order_label.setVisible(is_yt)
        self._yt_kind_combo.setVisible(is_yt)
        self._sort_field_combo.setVisible(is_yt)
        self._sort_order_combo.setVisible(is_yt)
        self._stream_combo.setVisible(is_yt)
        if is_yt:
            self._refresh_sort_fields_for_kind(self._current_youtube_kind())
        # Reset source-specific fields when user changes download source.
        self._url_edit.clear()
        self._name_edit.clear()
        self._invalidate_analysis()

    def _drop_pending_analysis(self) -> None:
        self._analyze_id += 1
        self._analyze_btn.setText("Analyze")
        self._analyze_btn.setEnabled(True)

    def _clear_streams(self) -> None:
        self._drop_pending_analysis()
        self._analyzed_kind = None
        self._last_youtube_streams = []
        self._stream_combo.clear()
        self._stream_combo.setEnabled(False)

    def _invalidate_analysis(self) -> None:
        """Forget the last analysis so a download cannot mix it with a new URL."""
        self._analyze_timer.stop()
        self._clear_streams()
        self._analyzed_url = None
        self._last_analyzed_title = None
        if self._auto_filled_name is not None and self._name_edit.text().strip() == self._auto_filled_name:
            self._name_edit.clear()
        self._auto_filled_name = None
        self._info_label.setText("Analyze a URL to see details and available streams.")

    def _on_youtube_kind_changed(self) -> None:
        # Streams of the previous mode must not be downloadable while re-analyzing.
        self._clear_streams()
        self._schedule_auto_analyze()

    def _current_platform(self) -> Platform:
        raw = self._platform_combo.currentData()
        return raw if isinstance(raw, Platform) else Platform(raw)

    def _current_youtube_kind(self) -> YoutubeKind:
        raw = self._yt_kind_combo.currentData()
        return raw if isinstance(raw, YoutubeKind) else YoutubeKind(raw)

    def _browse_output_dir(self) -> None:
        start = self._dir_edit.text().strip() or func.get_default_download_directory() or ""
        path = QFileDialog.getExistingDirectory(self, "Select download folder", start)
        if path:
            self._dir_edit.setText(path)

    def _browse_settings_dir(self) -> None:
        start = self._settings_dir_edit.text().strip() or func.get_default_download_directory() or ""
        path = QFileDialog.getExistingDirectory(self, "Select default folder", start)
        if path:
            self._settings_dir_edit.setText(path)

    def _save_settings(self) -> None:
        path = self._settings_dir_edit.text().strip()
        self._settings.default_download_dir = path or None
        self._settings_svc.save(self._settings)
        self._dir_edit.setText(path)
        QMessageBox.information(self, "Settings", "Settings saved.")

    def _log_line(self, msg: str) -> None:
        self._log.appendPlainText(msg)

    def _platform_display_name(self, platform: Platform) -> str:
        if platform == Platform.YOUTUBE:
            return "YouTube"
        if platform == Platform.INSTAGRAM:
            return "Instagram"
        return "Twitter/X"

    def _on_analyze(self) -> None:
        self._analyze_impl(show_dialogs=True)

    def _schedule_auto_analyze(self) -> None:
        # Debounce auto-analysis while user is typing/changing options.
        if self._current_platform() != Platform.YOUTUBE:
            return
        self._refresh_sort_fields_for_kind(self._current_youtube_kind())
        if not self._url_edit.text().strip():
            return
        self._analyze_timer.start()

    def _on_auto_analyze_timeout(self) -> None:
        self._analyze_impl(show_dialogs=False)

    def _sorted_youtube_streams(self, streams: list[StreamOption]) -> list[StreamOption]:
        field = str(self._sort_field_combo.currentData())
        order = str(self._sort_order_combo.currentData())
        descending = order == "desc"

        def num_key(value: int | float | None) -> tuple[bool, float]:
            if value is None:
                return (False, 0.0) if descending else (True, 0.0)
            return (True, float(value)) if descending else (False, float(value))

        def text_key(value: str | None) -> tuple[bool, str]:
            text = value.lower() if value else ""
            if not value:
                return (False, "") if descending else (True, "")
            return (True, text) if descending else (False, text)

        if field == "codec":
            key_fn = lambda s: text_key(s.codec)
        elif field == "size":
            key_fn = lambda s: num_key(s.size_mb)
        elif field == "resolution":
            key_fn = lambda s: num_key(s.resolution_height)
        elif field == "fps":
            key_fn = lambda s: num_key(s.fps)
        elif field == "abr":
            key_fn = lambda s: num_key(s.abr_kbps)
        else:
            key_fn = lambda s: num_key(s.size_mb)
        return sorted(streams, key=key_fn, reverse=descending)

    @staticmethod
    def _default_sort_field(kind: YoutubeKind) -> str:
        return "abr" if kind == YoutubeKind.AUDIO else "resolution"

    def _refresh_sort_fields_for_kind(self, kind: YoutubeKind) -> None:
        previous = self._sort_field_combo.currentData()
        # Keep a field the user picked; follow the per-mode default otherwise.
        if previous is None or (
            self._sort_fields_kind is not None and previous == self._default_sort_field(self._sort_fields_kind)
        ):
            previous = self._default_sort_field(kind)
        self._sort_fields_kind = kind
        self._sort_field_combo.blockSignals(True)
        self._sort_field_combo.clear()
        # Always meaningful
        self._sort_field_combo.addItem("Codec", "codec")
        self._sort_field_combo.addItem("Size", "size")
        if kind == YoutubeKind.AUDIO:
            self._sort_field_combo.addItem("ABR (Bitrate)", "abr")
        else:
            self._sort_field_combo.addItem("Resolution", "resolution")
            self._sort_field_combo.addItem("FPS", "fps")
            if kind == YoutubeKind.AUDIO_VIDEO:
                self._sort_field_combo.addItem("ABR (Bitrate)", "abr")
        idx = self._sort_field_combo.findData(previous)
        if idx < 0:
            idx = self._sort_field_combo.findData(self._default_sort_field(kind))
        self._sort_field_combo.setCurrentIndex(idx)
        self._sort_field_combo.blockSignals(False)

    def _render_youtube_streams(self, streams: list[StreamOption]) -> None:
        ordered = self._sorted_youtube_streams(streams)
        self._stream_combo.clear()
        for opt in ordered:
            self._stream_combo.addItem(opt.label, opt.index)
        self._stream_combo.setEnabled(len(ordered) > 0)

    def _on_stream_sort_changed(self) -> None:
        if self._current_platform() != Platform.YOUTUBE or not self._last_youtube_streams:
            return
        self._render_youtube_streams(self._last_youtube_streams)

    def _analyze_impl(self, *, show_dialogs: bool) -> None:
        url = self._url_edit.text().strip()
        if not url:
            return
        plat = self._current_platform()
        self._clear_streams()
        self._analyzed_url = None
        kind = self._current_youtube_kind() if plat == Platform.YOUTUBE else None
        self._analyze_btn.setText("Analyzing…")
        self._analyze_btn.setEnabled(False)
        self._info_label.setText("Analyzing…")
        request = AnalyzeRequest(self._analyze_id, plat, url, kind, show_dialogs)
        self._analyze_pool.start(AnalyzeTask(self._download_svc, request, self._analyze_signals))

    def _on_analyze_finished(
        self, request: AnalyzeRequest, info: MediaInfo | None, error: Exception | None
    ) -> None:
        if request.id != self._analyze_id:
            return  # the URL, mode or platform changed meanwhile
        self._drop_pending_analysis()
        url, plat, kind = request.url, request.platform, request.youtube_kind
        if error is not None or info is None:
            self._info_label.setText("Analysis failed.")
            if request.show_dialogs:
                # Error text can quote remote content; escaped inside <p> so Qt shows it literally.
                QMessageBox.warning(self, "Analyze failed", f"<p>{html.escape(str(error))}</p>")
            else:
                self._log_line(f"[analyze] {error}")
            return

        self._last_analyzed_title = info.title
        self._analyzed_url = url
        self._analyzed_kind = kind

        extra = []
        # Titles, captions and uploader names come from the sites: never render them as HTML.
        if info.title:
            extra.append(f"<b>{html.escape(info.title)}</b>")
        if info.subtitle:
            extra.append(html.escape(info.subtitle))
        self._info_label.setText("<br/>".join(extra) if extra else "Ready.")

        if plat == Platform.YOUTUBE:
            self._last_youtube_streams = list(info.youtube_streams)
            self._render_youtube_streams(self._last_youtube_streams)
            if not info.youtube_streams:
                QMessageBox.warning(
                    self,
                    "No streams",
                    "No streams found for this mode. Try another YouTube mode.",
                )
        # Replace an empty or previously auto-filled name; never a name the user typed.
        current_name = self._name_edit.text().strip()
        if info.suggested_filename_stem and (not current_name or current_name == self._auto_filled_name):
            self._name_edit.setText(info.suggested_filename_stem)
            self._auto_filled_name = info.suggested_filename_stem

        platform_name = self._platform_display_name(plat)
        if plat == Platform.YOUTUBE:
            self._log_line(
                f"Analyzed ({platform_name}): url={url} | mode={kind.value} | streams={len(info.youtube_streams)}"
            )
        else:
            self._log_line(f"Analyzed ({platform_name}): url={url}")

    def _validate_job(self) -> DownloadJob | None:
        url = self._url_edit.text().strip()
        out = self._dir_edit.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Enter a URL.")
            return None
        if not out or not os.path.isdir(out):
            QMessageBox.warning(self, "Output folder", "Choose a valid output directory.")
            return None
        if not os.access(out, os.W_OK):
            QMessageBox.warning(self, "Output folder", "Output directory is not writable.")
            return None

        plat = self._current_platform()
        name = self._name_edit.text().strip() or None
        overwrite = self._settings.collision_policy == "overwrite"

        if plat == Platform.YOUTUBE:
            idx = self._stream_combo.currentData()
            kind = self._current_youtube_kind()
            if idx is None:
                QMessageBox.warning(self, "Stream", "Analyze and pick a stream.")
                return None
            if self._analyzed_url != url or self._analyzed_kind != kind:
                QMessageBox.warning(
                    self, "Stream", "The URL or mode changed since the last analysis. Click Analyze again."
                )
                return None
            option = next((s for s in self._last_youtube_streams if s.index == idx), None)
            return DownloadJob(
                platform=plat,
                url=url,
                output_dir=out,
                filename_stem=name,
                youtube_kind=kind,
                youtube_stream_index=int(idx),
                youtube_itag=option.itag if option else None,
                overwrite=overwrite,
            )

        return DownloadJob(platform=plat, url=url, output_dir=out, filename_stem=name, overwrite=overwrite)

    def _on_download(self) -> None:
        job = self._validate_job()
        if not job:
            return

        self._last_job = job
        # Captured now: the user may analyze another URL while this one downloads.
        self._last_job_title = self._history_title_for_entry()
        self._cancel_event = threading.Event()
        self._download_running = True
        self._download_btn.setEnabled(False)
        self._cancel_btn.setEnabled(True)
        self._progress.setRange(0, 1000)
        self._progress.setValue(0)
        self._log_line("Starting download…")

        run_download_task(self._pool, self._download_svc, job, self._cancel_event, self._download_signals)

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt override
        if self._download_running:
            answer = QMessageBox.question(
                self,
                "Download in progress",
                "A download is still running. Cancel it and quit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            # The app waits for the worker on exit; cancelling lets it finish early.
            self._cancel_event.set()
        # A result arriving after this must not open dialogs.
        self._analyze_timer.stop()
        self._drop_pending_analysis()
        super().closeEvent(event)

    def _on_cancel(self) -> None:
        self._cancel_event.set()
        self._log_line("Cancellation requested…")

    def _on_download_progress(self, ev: object) -> None:
        from app.domain.models import ProgressEvent

        if not isinstance(ev, ProgressEvent):
            return
        self._log_line(f"[{ev.stage.value}] {ev.message}")
        if ev.fraction is not None:
            if self._progress.minimum() == 0 and self._progress.maximum() == 0:
                self._progress.setRange(0, 1000)
            self._progress.setValue(int(ev.fraction * 1000))
        elif ev.stage == ProgressStage.DOWNLOADING:
            # Some providers do not expose bytes/percentage. Show busy indicator.
            self._progress.setRange(0, 0)

    def _on_download_finished(self, outcome: object) -> None:
        from app.domain.models import DownloadOutcome

        self._download_running = False
        self._download_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)
        if self._progress.minimum() == 0 and self._progress.maximum() == 0:
            self._progress.setRange(0, 1000)

        if isinstance(outcome, DownloadOutcome):
            job = self._last_job
            title_guess = self._last_job_title
            if outcome.success:
                self._progress.setValue(1000)
                self._log_line(f"Done: {outcome.output_path}")
                if job:
                    self._history_svc.add_entry(
                        platform=job.platform,
                        url=job.url,
                        title=title_guess,
                        output_path=outcome.output_path,
                        status="success",
                    )
            elif outcome.cancelled:
                self._progress.setValue(0)
                self._log_line("Cancelled.")
                if job:
                    self._history_svc.add_entry(
                        platform=job.platform,
                        url=job.url,
                        title=title_guess,
                        output_path=None,
                        status="cancelled",
                    )
            else:
                self._log_line(f"Failed: {outcome.message}")
                if job:
                    self._history_svc.add_entry(
                        platform=job.platform,
                        url=job.url,
                        title=title_guess,
                        output_path=None,
                        status="error",
                        error_message=outcome.message,
                    )
        self._refresh_history()

    def _clear_history(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear history",
            "Delete all download history entries?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._history_svc.clear()
        self._refresh_history()
        self._log_line("History cleared.")

    def _refresh_history(self) -> None:
        entries = self._history_svc.list_entries()
        self._history_table.setRowCount(0)
        for e in entries:
            row = self._history_table.rowCount()
            self._history_table.insertRow(row)
            self._history_table.setItem(row, 0, QTableWidgetItem(e.created_at.isoformat()))
            self._history_table.setItem(row, 1, QTableWidgetItem(self._platform_display_name(e.platform)))
            self._history_table.setItem(row, 2, QTableWidgetItem(e.url))
            self._history_table.setItem(row, 3, QTableWidgetItem(e.title or ""))
            self._history_table.setItem(row, 4, QTableWidgetItem(e.status))
            self._history_table.setItem(row, 5, QTableWidgetItem(e.output_path or ""))

    def _open_selected_history_folder(self) -> None:
        rows = self._history_table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, "History", "Select a row first.")
            return
        r = rows[0].row()
        path_item = self._history_table.item(r, 5)
        if not path_item or not path_item.text():
            QMessageBox.information(self, "History", "No output path for this entry.")
            return
        p = Path(path_item.text())
        folder = p if p.is_dir() else p.parent
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))
