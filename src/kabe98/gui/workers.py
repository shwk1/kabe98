"""Background QThread workers for gallery-dl downloads, model downloads, and GPU upscaling."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from kabe98.core.downloader import DownloadJob, DownloadResult, run_download_job
from kabe98.core.models import ModelSpec, download_model
from kabe98.core.upscaler import UpscaleEngine, UpscaleResult


class DownloadWorker(QThread):
    log_line = Signal(str)
    file_downloaded = Signal(object)  # Path
    finished_job = Signal(object)  # DownloadResult
    failed = Signal(str)

    def __init__(self, job: DownloadJob) -> None:
        super().__init__()
        self._job = job
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            res: DownloadResult = run_download_job(
                self._job,
                log_cb=self.log_line.emit,
                file_cb=self.file_downloaded.emit,
                cancel_event=self._cancel,
            )
            self.finished_job.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class ModelDownloadWorker(QThread):
    progress = Signal(int, int)  # downloaded_bytes, total_bytes
    finished_path = Signal(object)  # Path
    failed = Signal(str)

    def __init__(self, spec: ModelSpec, models_dir: Path) -> None:
        super().__init__()
        self._spec = spec
        self._models_dir = models_dir
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            path = download_model(
                self._spec,
                self._models_dir,
                progress_cb=self.progress.emit,
                cancel_check=self._cancel.is_set,
            )
            self.finished_path.emit(path)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpscaleBatchWorker(QThread):
    item_started = Signal(int, int, str)  # index, total, filename
    tile_progress = Signal(int, int)  # done_tiles, total_tiles
    item_finished = Signal(int, object)  # index, UpscaleResult
    item_failed = Signal(int, str)  # index, error
    batch_finished = Signal(bool)  # cancelled

    def __init__(
        self,
        engine: UpscaleEngine,
        files: list[Path],
        out_dir: Path,
        model_path: Path,
        *,
        tile_size: int = 512,
        tile_pad: int = 24,
        target_size: tuple[int, int] | None = None,
        output_format: str = "png",
        quality: int = 95,
    ) -> None:
        super().__init__()
        self._engine = engine
        self._files = files
        self._out_dir = out_dir
        self._model_path = model_path
        self._tile_size = tile_size
        self._tile_pad = tile_pad
        self._target_size = target_size
        self._output_format = output_format
        self._quality = quality
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        total = len(self._files)
        cancelled = False
        for idx, path in enumerate(self._files):
            if self._cancel.is_set():
                cancelled = True
                break
            self.item_started.emit(idx, total, path.name)
            try:
                res: UpscaleResult = self._engine.upscale_file(
                    path,
                    self._out_dir,
                    self._model_path,
                    tile_size=self._tile_size,
                    tile_pad=self._tile_pad,
                    target_size=self._target_size,
                    output_format=self._output_format,
                    quality=self._quality,
                    progress_cb=self.tile_progress.emit,
                    cancel_check=self._cancel.is_set,
                )
                self.item_finished.emit(idx, res)
            except InterruptedError:
                cancelled = True
                break
            except Exception as exc:
                self.item_failed.emit(idx, str(exc))
        self.batch_finished.emit(cancelled)
