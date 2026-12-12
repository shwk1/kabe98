"""Background QThread workers with bounded HTTP pooling, lazy GPU unload, and async thumbs."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PySide6.QtCore import QSize, QThread, Signal
from PySide6.QtGui import QImageReader

from kabe98.core.downloader import DownloadJob, DownloadResult, run_download_job
from kabe98.core.library import list_wallpapers
from kabe98.core.models import ModelSpec, download_model
from kabe98.core.search import (
    SearchItem,
    SearchPage,
    SearchQuery,
    download_search_item,
    fetch_cached_image_bytes,
    search_wallpapers,
)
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
    cancelled = Signal()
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
        except InterruptedError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class UpscaleBatchWorker(QThread):
    item_started = Signal(int, int, str)  # row_index, total_pending, filename
    tile_progress = Signal(int, int)  # done_tiles, total_tiles
    item_finished = Signal(int, object)  # row_index, UpscaleResult
    item_failed = Signal(int, str)  # row_index, error
    batch_finished = Signal(bool)  # cancelled

    def __init__(
        self,
        engine: UpscaleEngine,
        files: list[Path],
        out_dir: Path,
        model_path: Path,
        *,
        row_indices: list[int] | None = None,
        tile_size: int = 512,
        tile_pad: int = 24,
        target_size: tuple[int, int] | None = None,
        output_format: str = "png",
        quality: int = 95,
    ) -> None:
        super().__init__()
        self._engine = engine
        self._files = files
        self._row_indices = row_indices if row_indices is not None else list(range(len(files)))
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
        try:
            for row_idx, path in zip(self._row_indices, self._files, strict=True):
                if self._cancel.is_set():
                    cancelled = True
                    break
                self.item_started.emit(row_idx, total, path.name)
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
                    self.item_finished.emit(row_idx, res)
                except InterruptedError:
                    cancelled = True
                    break
                except Exception as exc:
                    self.item_failed.emit(row_idx, str(exc))
        finally:
            # Release VRAM cleanly when the batch completes so idle VRAM stays minimal
            self._engine.unload()
        self.batch_finished.emit(cancelled)


class SearchWorker(QThread):
    results_ready = Signal(int, object)  # generation, SearchPage
    failed = Signal(int, str)  # generation, error

    def __init__(self, query: SearchQuery, generation: int) -> None:
        super().__init__()
        self._query = query
        self._generation = generation

    def run(self) -> None:
        try:
            page: SearchPage = search_wallpapers(self._query)
            self.results_ready.emit(self._generation, page)
        except Exception as exc:
            self.failed.emit(self._generation, str(exc))


class ThumbLoaderWorker(QThread):
    thumb_ready = Signal(int, int, bytes)  # generation, row_index, image_bytes

    def __init__(
        self,
        items: list[SearchItem],
        cache_dir: Path,
        generation: int,
        *,
        max_workers: int = 6,
    ) -> None:
        super().__init__()
        self._items = items
        self._cache_dir = cache_dir
        self._generation = generation
        self._max_workers = max(1, min(8, max_workers))
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def _fetch_one(self, idx: int, url: str) -> tuple[int, bytes | None]:
        if self._cancel.is_set():
            return idx, None
        try:
            return idx, fetch_cached_image_bytes(url, self._cache_dir)
        except Exception:
            return idx, None

    def run(self) -> None:
        pool = ThreadPoolExecutor(max_workers=self._max_workers)
        try:
            futures = [
                pool.submit(self._fetch_one, idx, item.thumb_url)
                for idx, item in enumerate(self._items)
            ]
            for fut in as_completed(futures):
                if self._cancel.is_set():
                    break
                idx, data = fut.result()
                if data is not None and not self._cancel.is_set():
                    self.thumb_ready.emit(self._generation, idx, data)
        finally:
            # Do not block QThread exit on in-flight HTTP thumbnails when cancelled
            pool.shutdown(wait=not self._cancel.is_set(), cancel_futures=True)


class PreviewImageWorker(QThread):
    preview_ready = Signal(str, bytes)  # item_id, image_bytes
    preview_failed = Signal(str, str)  # item_id, error

    def __init__(self, item: SearchItem, cache_dir: Path) -> None:
        super().__init__()
        self._item = item
        self._cache_dir = cache_dir
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        if self._cancel.is_set():
            return
        try:
            data = fetch_cached_image_bytes(self._item.preview_url, self._cache_dir)
            if not self._cancel.is_set():
                self.preview_ready.emit(self._item.item_id, data)
        except Exception as exc:
            if not self._cancel.is_set():
                self.preview_failed.emit(self._item.item_id, str(exc))


class DirectDownloadWorker(QThread):
    item_progress = Signal(int, int, str)  # current, total, filename
    finished_downloads = Signal(list, str)  # list[Path], mode ("wallpapers" | "upscale")
    failed = Signal(str)

    def __init__(
        self,
        items: list[SearchItem],
        dest_dir: Path,
        mode: str,
    ) -> None:
        super().__init__()
        self._items = items
        self._dest_dir = dest_dir
        self._mode = mode
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        saved: list[Path] = []
        total = len(self._items)
        try:
            for idx, item in enumerate(self._items, 1):
                if self._cancel.is_set():
                    break
                self.item_progress.emit(idx, total, f"{item.filename_stem}{item.ext}")
                path = download_search_item(item, self._dest_dir)
                saved.append(path)
            if not self._cancel.is_set():
                self.finished_downloads.emit(saved, self._mode)
        except Exception as exc:
            if not self._cancel.is_set():
                self.failed.emit(str(exc))


class LibraryScanWorker(QThread):
    """Scans ~/Pictures/Wallpapers off the UI thread."""

    scan_ready = Signal(list)  # list[ImageInfo]

    def __init__(self, wallpapers_dir: Path) -> None:
        super().__init__()
        self._wallpapers_dir = wallpapers_dir

    def run(self) -> None:
        items = list_wallpapers(self._wallpapers_dir)
        self.scan_ready.emit(items)


class StagingThumbWorker(QThread):
    """Decodes local staging thumbnails off the UI thread using scaled QImageReader."""

    thumb_ready = Signal(object, object)  # Path, QImage
    finished_scan = Signal(int)

    def __init__(self, paths: list[Path], thumb_size: QSize | None = None) -> None:
        super().__init__()
        self._paths = paths
        self._thumb_size = thumb_size if thumb_size is not None else QSize(128, 86)
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        loaded = 0
        for path in self._paths:
            if self._cancel.is_set():
                break
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            orig = reader.size()
            if orig.isValid():
                w, h = orig.width(), orig.height()
                if w > 0 and h > 0:
                    ratio = min(self._thumb_size.width() / w, self._thumb_size.height() / h)
                    scaled = QSize(max(1, int(w * ratio)), max(1, int(h * ratio)))
                    reader.setScaledSize(scaled)
            img = reader.read()
            if not img.isNull() and not self._cancel.is_set():
                self.thumb_ready.emit(path, img)
                loaded += 1
        self.finished_scan.emit(loaded)
