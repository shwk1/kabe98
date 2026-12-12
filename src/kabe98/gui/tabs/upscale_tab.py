"""Tab 2: Batch GPU upscaler (PyTorch CUDA + Spandrel) with local/ZIP pack import."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import AppConfig
from kabe98.core.downloader import collect_local_images
from kabe98.core.image_ops import inspect_image
from kabe98.core.models import InstalledModel, list_models
from kabe98.core.upscaler import UpscaleEngine, UpscaleResult
from kabe98.gui.theme import mono_font
from kabe98.gui.workers import ModelDownloadWorker, UpscaleBatchWorker


class UpscaleTab(QWidget):
    result_ready = Signal(object)  # UpscaleResult
    open_compare_requested = Signal()
    gpu_activity_changed = Signal()

    def __init__(
        self,
        config: AppConfig,
        engine: UpscaleEngine,
        monitor_size: tuple[int, int],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._engine = engine
        self._monitor_size = monitor_size
        self._queue: list[Path] = []
        self._models: list[InstalledModel] = []
        self._batch_worker: UpscaleBatchWorker | None = None
        self._model_worker: ModelDownloadWorker | None = None
        self.setAcceptDrops(True)
        self._build_ui()
        self.refresh_models()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # Model & GPU settings
        top_box = QGroupBox("Motor GPU (RTX 5070 Ti — PyTorch CUDA + Spandrel)")
        top_layout = QHBoxLayout(top_box)

        model_form = QFormLayout()
        model_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        model_row.addWidget(self.model_combo, 1)

        self.download_model_btn = QPushButton("Descargar modelo")
        self.download_model_btn.clicked.connect(self._download_selected_model)
        model_row.addWidget(self.download_model_btn)

        open_models_btn = QPushButton("Carpeta modelos")
        open_models_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.models_dir)))
        )
        model_row.addWidget(open_models_btn)

        refresh_models_btn = QPushButton("↻")
        refresh_models_btn.setToolTip("Reescanear carpeta de modelos")
        refresh_models_btn.clicked.connect(self.refresh_models)
        model_row.addWidget(refresh_models_btn)
        model_form.addRow("Modelo GPU:", model_row)

        self.model_desc_lbl = QLabel("")
        model_form.addRow("Info:", self.model_desc_lbl)

        self.scale_mode_combo = QComboBox()
        mw, mh = self._monitor_size
        self.scale_mode_combo.addItem(
            f"Ajustar a monitor ({mw}×{mh}) manteniendo proporción", "monitor"
        )
        self.scale_mode_combo.addItem("Escala nativa completa del modelo (2x / 4x)", "native")
        model_form.addRow("Resolución final:", self.scale_mode_combo)

        opts_form = QFormLayout()
        self.format_combo = QComboBox()
        self.format_combo.addItems(["png", "webp", "jpg"])
        self.format_combo.setCurrentText(self._config.output_format)
        self.format_combo.currentTextChanged.connect(self._persist_settings)
        opts_form.addRow("Formato salida:", self.format_combo)

        self.tile_spin = QSpinBox()
        self.tile_spin.setRange(128, 1024)
        self.tile_spin.setSingleStep(128)
        self.tile_spin.setValue(self._config.default_tile_size)
        self.tile_spin.valueChanged.connect(self._persist_settings)
        opts_form.addRow("Tile VRAM (px):", self.tile_spin)

        self.fp16_chk = QCheckBox("Usar FP16 en GPU (recomendado)")
        self.fp16_chk.setChecked(self._config.use_fp16)
        self.fp16_chk.toggled.connect(self._persist_settings)
        opts_form.addRow(self.fp16_chk)

        top_layout.addLayout(model_form, 3)
        top_layout.addLayout(opts_form, 2)
        root.addWidget(top_box)

        # Queue controls
        qbar = QHBoxLayout()
        add_files_btn = QPushButton("+ Imágenes / ZIP")
        add_files_btn.clicked.connect(self._add_files_dialog)
        qbar.addWidget(add_files_btn)

        add_folder_btn = QPushButton("+ Carpeta (pack archive.org)")
        add_folder_btn.clicked.connect(self._add_folder_dialog)
        qbar.addWidget(add_folder_btn)

        clear_btn = QPushButton("Limpiar cola")
        clear_btn.clicked.connect(self._clear_queue)
        qbar.addWidget(clear_btn)

        qbar.addStretch(1)

        self.start_btn = QPushButton("Escalar Lote en GPU")
        self.start_btn.setProperty("primary", True)
        self.start_btn.clicked.connect(self._start_batch)
        qbar.addWidget(self.start_btn)

        self.cancel_btn = QPushButton("Cancelar")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_batch)
        qbar.addWidget(self.cancel_btn)

        self.goto_compare_btn = QPushButton("Ir al Comparador →")
        self.goto_compare_btn.clicked.connect(self.open_compare_requested.emit)
        qbar.addWidget(self.goto_compare_btn)
        root.addLayout(qbar)

        # Queue table
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Archivo", "Original", "Aspecto", "Estado", "Resultado"]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFont(mono_font(9))
        root.addWidget(self.table, 1)

        # Progress bar
        prog_row = QHBoxLayout()
        self.status_lbl = QLabel("Arrastra imágenes, carpetas o .zip aquí para escalarlos en GPU.")
        self.status_lbl.setFont(mono_font(9))
        prog_row.addWidget(self.status_lbl, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(260)
        prog_row.addWidget(self.progress_bar)
        root.addLayout(prog_row)

    def refresh_models(self) -> None:
        current_id = self.model_combo.currentData() or self._config.last_model_id
        self._models = list_models(self._config.models_dir)
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for m in self._models:
            tag = "[Instalado]" if m.is_installed else f"[Descargar ~{m.spec.size_hint_mb} MB]"
            self.model_combo.addItem(f"{m.spec.category_badge} {m.spec.name} {tag}", m.spec.id)
        if current_id:
            idx = self.model_combo.findData(current_id)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)
        self.model_combo.blockSignals(False)
        self._on_model_changed()

    def _persist_settings(self) -> None:
        self._config.output_format = self.format_combo.currentText()
        self._config.default_tile_size = self.tile_spin.value()
        self._config.use_fp16 = self.fp16_chk.isChecked()
        mid = self.model_combo.currentData()
        if isinstance(mid, str):
            self._config.last_model_id = mid
        self._config.save()

    def _selected_model(self) -> InstalledModel | None:
        mid = self.model_combo.currentData()
        for m in self._models:
            if m.spec.id == mid:
                return m
        return None

    def _on_model_changed(self) -> None:
        m = self._selected_model()
        if not m:
            self.model_desc_lbl.setText("")
            self.download_model_btn.setEnabled(False)
            return
        self.model_desc_lbl.setText(m.spec.description)
        self.download_model_btn.setEnabled((not m.is_installed) and bool(m.spec.url))

    def _download_selected_model(self) -> None:
        m = self._selected_model()
        if not m or not m.spec.url:
            return
        if self._model_worker and self._model_worker.isRunning():
            return
        self.download_model_btn.setEnabled(False)
        self.status_lbl.setText(f"Descargando {m.spec.filename}...")
        self.progress_bar.setValue(0)

        self._model_worker = ModelDownloadWorker(m.spec, self._config.models_dir)
        self._model_worker.progress.connect(self._on_model_dl_progress)
        self._model_worker.finished_path.connect(self._on_model_dl_done)
        self._model_worker.failed.connect(self._on_model_dl_failed)
        self._model_worker.start()

    def _on_model_dl_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = int(downloaded * 100 / total)
            self.progress_bar.setValue(pct)
            self.status_lbl.setText(
                f"Descargando modelo: {downloaded / (1024*1024):.1f} / {total / (1024*1024):.1f} MB"
            )

    def _on_model_dl_done(self, path: Path) -> None:
        self.progress_bar.setValue(100)
        self.status_lbl.setText(f"Modelo instalado: {path.name}")
        self.refresh_models()

    def _on_model_dl_failed(self, err: str) -> None:
        self.status_lbl.setText(f"Error descargando modelo: {err}")
        self.refresh_models()
        QMessageBox.critical(self, "Error descargando modelo", err)

    def add_paths(self, raw_paths: list[Path]) -> None:
        images = collect_local_images(raw_paths, extract_dir=self._config.staging_dir / "packs")
        existing = {p.resolve() for p in self._queue}
        added = 0
        for p in images:
            if p.resolve() in existing:
                continue
            existing.add(p.resolve())
            self._queue.append(p)
            row = self.table.rowCount()
            self.table.insertRow(row)
            try:
                info = inspect_image(p)
                res_txt = f"{info.width}×{info.height}"
                asp_txt = info.aspect_label
            except Exception:
                res_txt = "?"
                asp_txt = "?"
            self.table.setItem(row, 0, QTableWidgetItem(p.name))
            self.table.setItem(row, 1, QTableWidgetItem(res_txt))
            self.table.setItem(row, 2, QTableWidgetItem(asp_txt))
            self.table.setItem(row, 3, QTableWidgetItem("Pendiente"))
            self.table.setItem(row, 4, QTableWidgetItem("—"))
            added += 1
        if added:
            self.status_lbl.setText(f"{added} imagen(es) añadida(s) a la cola ({len(self._queue)} total).")

    def _add_files_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Seleccionar imágenes o packs ZIP",
            str(Path.home()),
            "Imágenes y Packs (*.png *.jpg *.jpeg *.webp *.bmp *.zip)",
        )
        if files:
            self.add_paths([Path(f) for f in files])

    def _add_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Seleccionar carpeta con fondos", str(Path.home())
        )
        if folder:
            self.add_paths([Path(folder)])

    def _clear_queue(self) -> None:
        if self._batch_worker and self._batch_worker.isRunning():
            return
        self._queue.clear()
        self.table.setRowCount(0)
        self.progress_bar.setValue(0)
        self.status_lbl.setText("Cola vacía.")

    def _start_batch(self) -> None:
        if not self._queue:
            QMessageBox.information(self, "kabe98", "Agrega al menos una imagen a la cola.")
            return
        m = self._selected_model()
        if not m or not m.is_installed or m.path is None:
            QMessageBox.warning(
                self,
                "Modelo no instalado",
                "Primero haz clic en «Descargar modelo» o coloca un archivo .safetensors/.pth en la carpeta de modelos.",
            )
            return

        if m.spec.requires_pickle_confirmation:
            reply = QMessageBox.warning(
                self,
                "Confirmar modelo .pth local",
                f"El modelo local '{m.spec.filename}' usa formato .pth (pickle) sin SHA-256 verificado.\n"
                "Solo cárgalo si confías en su origen (se recomienda usar .safetensors).\n\n"
                "¿Deseas cargarlo de todos modos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._persist_settings()
        target_size = (
            self._monitor_size
            if self.scale_mode_combo.currentData() == "monitor"
            else None
        )
        self._engine.set_fp16(self.fp16_chk.isChecked())

        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setValue(0)
        self.gpu_activity_changed.emit()

        self._batch_worker = UpscaleBatchWorker(
            self._engine,
            list(self._queue),
            self._config.upscaled_dir,
            m.path,
            tile_size=self.tile_spin.value(),
            tile_pad=self._config.default_tile_pad,
            target_size=target_size,
            output_format=self.format_combo.currentText(),
            quality=self._config.jpeg_quality,
        )
        self._batch_worker.item_started.connect(self._on_item_started)
        self._batch_worker.tile_progress.connect(self._on_tile_progress)
        self._batch_worker.item_finished.connect(self._on_item_finished)
        self._batch_worker.item_failed.connect(self._on_item_failed)
        self._batch_worker.batch_finished.connect(self._on_batch_finished)
        self._batch_worker.start()

    def _cancel_batch(self) -> None:
        if self._batch_worker and self._batch_worker.isRunning():
            self._batch_worker.cancel()

    def _on_item_started(self, idx: int, total: int, name: str) -> None:
        self.table.setItem(idx, 3, QTableWidgetItem("Procesando GPU..."))
        self.status_lbl.setText(f"[{idx + 1}/{total}] Escalando {name}...")
        self.progress_bar.setValue(0)

    def _on_tile_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setValue(int(done * 100 / total))

    def _on_item_finished(self, idx: int, res: UpscaleResult) -> None:
        self.table.setItem(idx, 3, QTableWidgetItem(f"OK ({res.elapsed_sec:.2f}s)"))
        self.table.setItem(
            idx,
            4,
            QTableWidgetItem(
                f"{res.out_size[0]}×{res.out_size[1]} ({res.scale}x) → Comparador"
            ),
        )
        self.result_ready.emit(res)

    def _on_item_failed(self, idx: int, err: str) -> None:
        self.table.setItem(idx, 3, QTableWidgetItem("ERROR"))
        self.table.setItem(idx, 4, QTableWidgetItem(err[:120]))

    def _on_batch_finished(self, cancelled: bool) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.gpu_activity_changed.emit()
        self.status_lbl.setText(
            "Lote cancelado." if cancelled else "Lote finalizado. Revisa los resultados en el Comparador."
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths)
