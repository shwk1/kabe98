"""Tab 1: Konachan SFW & archive.org downloader backed by gallery-dl with live preview."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import (
    ARCHIVE_ORG_PACKS,
    CLASSIC_2000S_TAGS,
    IMAGE_EXTENSIONS,
    AppConfig,
)
from kabe98.core.downloader import DownloadJob, DownloadResult
from kabe98.core.image_ops import inspect_image
from kabe98.gui.tabs.explore_pane import ExplorePane
from kabe98.gui.theme import mono_font
from kabe98.gui.workers import DownloadWorker, StagingThumbWorker


class DownloadTab(QWidget):
    send_to_upscale = Signal(list)  # list[Path]
    wallpapers_changed = Signal()

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._worker: DownloadWorker | None = None
        self._staging_worker: StagingThumbWorker | None = None
        self._downloaded_files: list[Path] = []
        self._path_to_item: dict[Path, QListWidgetItem] = {}
        self._preview_pixmap: QPixmap | None = None
        self._build_ui()
        self._load_existing_staging()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        self.mode_tabs = QTabWidget()
        outer.addWidget(self.mode_tabs)

        # Sub-tab 1: Global interactive explorer (Wallhaven + Konachan SFW)
        self.explore_pane = ExplorePane(self._config)
        self.explore_pane.send_to_upscale.connect(self.send_to_upscale.emit)
        self.explore_pane.wallpapers_changed.connect(self.wallpapers_changed.emit)
        self.explore_pane.staging_added.connect(self._on_explore_staging_added)
        self.mode_tabs.addTab(self.explore_pane, "Explorar y Buscar (Wallhaven / Konachan)")

        # Sub-tab 2: Batch / direct URL via gallery-dl + staging tray
        batch_widget = QWidget()
        root = QVBoxLayout(batch_widget)
        root.setSpacing(8)

        # Top configuration panel
        cfg_box = QGroupBox("Descarga por lote o URL directa (gallery-dl)")
        cfg_layout = QHBoxLayout(cfg_box)

        left_form = QFormLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("URL directa (Wallhaven / archive.org / gallery-dl)", "custom_url")
        self.preset_combo.addItem("Tags personalizados (Konachan SFW)", "custom_tags")
        self.preset_combo.addItem("Preset opcional: Franquicias anime 2000s", "classics")
        self.preset_combo.addItem("Preset opcional: Histórico anime 2007–2009", "historic")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        left_form.addRow("Modo / Preset:", self.preset_combo)

        self.tags_edit = QLineEdit("")
        self.tags_edit.setPlaceholderText("ej: landscape, night, sky, cyberpunk...")
        self.tags_edit.setEnabled(False)
        left_form.addRow("Tags (coma):", self.tags_edit)

        self.date_edit = QLineEdit("")
        self.date_edit.setPlaceholderText("Opcional, ej: 2007-01-01..2009-12-31")
        self.date_edit.setEnabled(False)
        left_form.addRow("Rango fechas:", self.date_edit)

        self.url_edit = QLineEdit("")
        self.url_edit.setPlaceholderText(
            "https://wallhaven.cc/search?q=... | https://archive.org/details/... | cualquier galería"
        )
        self.url_edit.setEnabled(True)
        left_form.addRow("URL directa:", self.url_edit)

        right_form = QFormLayout()
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 500)
        self.limit_spin.setValue(8)
        right_form.addRow("Límite por tag/lote:", self.limit_spin)

        self.min_width_spin = QSpinBox()
        self.min_width_spin.setRange(0, 7680)
        self.min_width_spin.setSingleStep(128)
        self.min_width_spin.setValue(self._config.default_min_width)
        right_form.addRow("Ancho mínimo (px):", self.min_width_spin)

        self.sleep_spin = QDoubleSpinBox()
        self.sleep_spin.setRange(0.5, 10.0)
        self.sleep_spin.setSingleStep(0.5)
        self.sleep_spin.setValue(self._config.default_sleep_request)
        right_form.addRow("Pausa cortesía (s):", self.sleep_spin)

        self.horizontal_chk = QCheckBox("Solo horizontales (width > height)")
        self.horizontal_chk.setChecked(True)
        right_form.addRow(self.horizontal_chk)

        self.historic_chk = QCheckBox("Orden histórico (order:id)")
        self.historic_chk.setChecked(True)
        right_form.addRow(self.historic_chk)

        self.staging_chk = QCheckBox("Descargar a bandeja para escalar antes de guardar")
        self.staging_chk.setChecked(True)
        right_form.addRow(self.staging_chk)

        self.archive_chk = QCheckBox("Evitar duplicados (.archive.sqlite3)")
        self.archive_chk.setChecked(True)
        right_form.addRow(self.archive_chk)

        cfg_layout.addLayout(left_form, 3)
        cfg_layout.addLayout(right_form, 2)
        root.addWidget(cfg_box)

        # Action bar + archive.org reference selector
        bar = QHBoxLayout()
        self.start_btn = QPushButton("Iniciar Descarga")
        self.start_btn.setProperty("primary", True)
        self.start_btn.clicked.connect(self._start_download)
        bar.addWidget(self.start_btn)

        self.cancel_btn = QPushButton("Detener")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_download)
        bar.addWidget(self.cancel_btn)

        bar.addSpacing(12)
        bar.addWidget(QLabel("Packs archive.org:"))
        self.archive_combo = QComboBox()
        for pack in ARCHIVE_ORG_PACKS:
            self.archive_combo.addItem(f"{pack['name']} — {pack['notes']}", pack["url"])
        bar.addWidget(self.archive_combo, 1)

        use_pack_btn = QPushButton("Usar URL del Pack")
        use_pack_btn.clicked.connect(self._use_archive_pack)
        bar.addWidget(use_pack_btn)
        root.addLayout(bar)

        # Bottom splitter: MS-DOS console log (left) + live preview & thumbnails (right)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        log_box = QGroupBox("Consola gallery-dl (deduplicación en .archive.sqlite3)")
        log_layout = QVBoxLayout(log_box)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setProperty("console", True)
        self.console.setFont(mono_font(10))
        self.console.setPlaceholderText("C:\\KABE98> Listo para descargar fondos SFW...")
        log_layout.addWidget(self.console)
        splitter.addWidget(log_box)

        self.files_box = QGroupBox("Bandeja de descarga (0 imágenes · 0.0 MB)")
        files_layout = QVBoxLayout(self.files_box)

        right_split = QSplitter(Qt.Orientation.Vertical)

        # Live preview pane
        preview_container = QWidget()
        pc_layout = QVBoxLayout(preview_container)
        pc_layout.setContentsMargins(0, 0, 0, 0)
        pc_layout.setSpacing(4)

        self.preview_frame = QFrame()
        self.preview_frame.setProperty("sunken", True)
        pf_layout = QVBoxLayout(self.preview_frame)
        pf_layout.setContentsMargins(4, 4, 4, 4)
        self.preview_lbl = QLabel("Las imágenes descargadas aparecerán aquí en vivo")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setMinimumSize(280, 170)
        pf_layout.addWidget(self.preview_lbl)
        pc_layout.addWidget(self.preview_frame, 1)

        self.preview_meta_lbl = QLabel("Sin imagen seleccionada.")
        self.preview_meta_lbl.setFont(mono_font(9))
        pc_layout.addWidget(self.preview_meta_lbl)
        right_split.addWidget(preview_container)

        # Thumbnail grid
        self.files_list = QListWidget()
        self.files_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.files_list.setIconSize(QSize(128, 86))
        self.files_list.setGridSize(QSize(144, 114))
        self.files_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.files_list.setMovement(QListWidget.Movement.Static)
        self.files_list.setWordWrap(True)
        self.files_list.setSpacing(4)
        self.files_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.files_list.setFont(mono_font(8))
        self.files_list.currentItemChanged.connect(self._on_item_selected)
        self.files_list.itemSelectionChanged.connect(self._sync_action_buttons)
        right_split.addWidget(self.files_list)

        right_split.setStretchFactor(0, 3)
        right_split.setStretchFactor(1, 2)
        files_layout.addWidget(right_split, 1)

        files_btns = QHBoxLayout()
        self.send_all_btn = QPushButton("Enviar todas a Escalar (GPU) →")
        self.send_all_btn.setProperty("primary", True)
        self.send_all_btn.setEnabled(False)
        self.send_all_btn.clicked.connect(self._send_all_to_upscale)
        files_btns.addWidget(self.send_all_btn)

        self.send_sel_btn = QPushButton("Enviar seleccionadas →")
        self.send_sel_btn.setEnabled(False)
        self.send_sel_btn.clicked.connect(self._send_selected_to_upscale)
        files_btns.addWidget(self.send_sel_btn)

        self.discard_sel_btn = QPushButton("Descartar")
        self.discard_sel_btn.setEnabled(False)
        self.discard_sel_btn.clicked.connect(self._discard_selected)
        files_btns.addWidget(self.discard_sel_btn)

        self.clear_staging_btn = QPushButton("Vaciar bandeja")
        self.clear_staging_btn.setEnabled(False)
        self.clear_staging_btn.clicked.connect(self._clear_staging)
        files_btns.addWidget(self.clear_staging_btn)
        files_layout.addLayout(files_btns)

        splitter.addWidget(self.files_box)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, 1)

        self.mode_tabs.addTab(batch_widget, "Lote / URL directa y Bandeja")

    def _on_explore_staging_added(self, paths: list[Path]) -> None:
        for p in paths:
            self._add_downloaded_file(p, auto_preview=False)

    def _on_preset_changed(self) -> None:
        mode = self.preset_combo.currentData()
        if mode == "classics":
            self.tags_edit.setEnabled(True)
            self.tags_edit.setText(", ".join(CLASSIC_2000S_TAGS))
            self.date_edit.setEnabled(True)
            self.date_edit.setText("")
            self.limit_spin.setValue(8)
            self.url_edit.setEnabled(False)
        elif mode == "historic":
            self.tags_edit.setEnabled(False)
            self.tags_edit.setText("")
            self.date_edit.setEnabled(True)
            self.date_edit.setText("2007-01-01..2009-12-31")
            self.limit_spin.setValue(25)
            self.url_edit.setEnabled(False)
        elif mode == "custom_tags":
            self.tags_edit.setEnabled(True)
            self.date_edit.setEnabled(True)
            self.url_edit.setEnabled(False)
        elif mode == "custom_url":
            self.tags_edit.setEnabled(False)
            self.date_edit.setEnabled(False)
            self.url_edit.setEnabled(True)

    def _use_archive_pack(self) -> None:
        url = self.archive_combo.currentData()
        if not url:
            return
        idx = self.preset_combo.findData("custom_url")
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.url_edit.setText(str(url))
        self.min_width_spin.setValue(1024)

    def _start_download(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        mode = self.preset_combo.currentData()
        custom_url = self.url_edit.text().strip() if mode == "custom_url" else None
        if mode == "custom_url" and not custom_url:
            QMessageBox.warning(self, "kabe98", "Introduce una URL para descargar.")
            return

        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        if mode in ("classics", "custom_tags") and not tags:
            QMessageBox.warning(self, "kabe98", "Introduce al menos un tag de Konachan.")
            return

        dest_dir = (
            self._config.staging_dir
            if self.staging_chk.isChecked()
            else self._config.wallpapers_dir
        )
        job = DownloadJob(
            tags=tags if mode in ("classics", "custom_tags") else [],
            limit_per_query=self.limit_spin.value(),
            min_width=self.min_width_spin.value(),
            horizontal_only=self.horizontal_chk.isChecked(),
            order_historic=self.historic_chk.isChecked(),
            date_range=self.date_edit.text().strip() or None,
            sleep_request=self.sleep_spin.value(),
            dest_dir=dest_dir,
            archive_db=self._config.archive_db if self.archive_chk.isChecked() else None,
            custom_url=custom_url,
        )

        self.console.appendPlainText(f"=== Iniciando descarga en {dest_dir} ===")
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)

        self._worker = DownloadWorker(job)
        self._worker.log_line.connect(self.console.appendPlainText)
        self._worker.file_downloaded.connect(self._on_file_downloaded)
        self._worker.finished_job.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _cancel_download(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()

    def _on_file_downloaded(self, path: Path) -> None:
        self._add_downloaded_file(path, auto_preview=True)

    def _load_existing_staging(self) -> None:
        staging = self._config.staging_dir
        if not staging.is_dir():
            return
        existing = sorted(
            (
                p
                for p in staging.iterdir()
                if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not existing:
            return
        for path in existing:
            self._add_downloaded_file(path, auto_preview=False, decode_now=False, update_header=False)
        self._sync_action_buttons()
        self.console.appendPlainText(
            f"[INFO] {len(existing)} imagen(es) pendiente(s) cargada(s) desde la bandeja staging."
        )
        # Decode thumbnails asynchronously off the UI thread
        self._staging_worker = StagingThumbWorker(existing)
        self._staging_worker.thumb_ready.connect(self._on_staging_thumb_ready)
        self._staging_worker.start()

    def _on_staging_thumb_ready(self, path: Path, img: QImage) -> None:
        item = self._path_to_item.get(path)
        if item is not None and not img.isNull():
            item.setIcon(QIcon(QPixmap.fromImage(img)))

    def _add_downloaded_file(
        self,
        path: Path,
        *,
        auto_preview: bool = False,
        decode_now: bool = True,
        update_header: bool = True,
    ) -> None:
        if path in self._downloaded_files or not path.is_file():
            return
        self._downloaded_files.append(path)

        icon = QIcon()
        if decode_now:
            pix = QPixmap(str(path))
            if not pix.isNull():
                thumb = pix.scaled(
                    QSize(128, 86),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                icon = QIcon(thumb)

        short_name = path.name if len(path.name) <= 20 else f"{path.name[:17]}..."
        item = QListWidgetItem(icon, short_name)
        item.setToolTip(path.name)
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        self.files_list.addItem(item)
        self._path_to_item[path] = item

        if update_header:
            self._sync_action_buttons()
        if auto_preview or self.files_list.count() == 1:
            self.files_list.setCurrentItem(item)
            self.files_list.scrollToItem(item)

    def _on_item_selected(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._preview_pixmap = None
            self.preview_lbl.setPixmap(QPixmap())
            self.preview_lbl.setText("Sin imagen seleccionada")
            self.preview_meta_lbl.setText("Sin imagen seleccionada.")
            self._sync_action_buttons()
            return

        path = Path(current.data(Qt.ItemDataRole.UserRole))
        pix = QPixmap(str(path))
        self._preview_pixmap = pix if not pix.isNull() else None
        self._render_preview_pixmap()

        try:
            info = inspect_image(path)
            self.preview_meta_lbl.setText(
                f"{path.name} | {info.width}×{info.height} ({info.aspect_label}) | "
                f"{info.fmt} | {info.size_human}"
            )
        except Exception:
            self.preview_meta_lbl.setText(path.name)
        self._sync_action_buttons()

    def _render_preview_pixmap(self) -> None:
        if self._preview_pixmap is None or self._preview_pixmap.isNull():
            self.preview_lbl.setPixmap(QPixmap())
            self.preview_lbl.setText("No se pudo cargar vista previa")
            return
        scaled = self._preview_pixmap.scaled(
            self.preview_lbl.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_lbl.setPixmap(scaled)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._preview_pixmap is not None:
            self._render_preview_pixmap()

    def _on_finished(self, result: DownloadResult) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        count = len(result.new_files)
        self.console.appendPlainText(
            f"=== Fin: {count} archivo(s) nuevo(s) descargado(s) ==="
        )
        for path in result.new_files:
            self._add_downloaded_file(path, auto_preview=False)
        self._sync_action_buttons()
        if not self.staging_chk.isChecked() and count > 0:
            self.wallpapers_changed.emit()

    def _on_failed(self, err: str) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.console.appendPlainText(f"[ERROR] {err}")
        QMessageBox.critical(self, "Error de descarga", err)

    def _sync_action_buttons(self) -> None:
        has_files = bool(self._downloaded_files)
        has_sel = bool(self.files_list.selectedItems())
        self.send_all_btn.setEnabled(has_files)
        self.send_sel_btn.setEnabled(has_sel)
        self.discard_sel_btn.setEnabled(has_sel)
        self.clear_staging_btn.setEnabled(has_files)
        self._update_staging_header()

    def _update_staging_header(self) -> None:
        total_bytes = 0
        for p in self._downloaded_files:
            try:
                if p.is_file():
                    total_bytes += p.stat().st_size
            except OSError:
                pass
        mb = total_bytes / (1024 * 1024)
        n = len(self._downloaded_files)
        label = "imagen" if n == 1 else "imágenes"
        self.files_box.setTitle(f"Bandeja de descarga ({n} {label} · {mb:.1f} MB)")

    def remove_path(self, path: Path) -> None:
        resolved = path.resolve()
        for idx in range(self.files_list.count() - 1, -1, -1):
            item = self.files_list.item(idx)
            item_path = Path(item.data(Qt.ItemDataRole.UserRole))
            if item_path.resolve() == resolved:
                self.files_list.takeItem(idx)
                if item_path in self._downloaded_files:
                    self._downloaded_files.remove(item_path)
        self._sync_action_buttons()

    def _clear_staging(self) -> None:
        if not self._downloaded_files:
            return
        reply = QMessageBox.question(
            self,
            "Vaciar bandeja",
            f"¿Eliminar {len(self._downloaded_files)} imagen(es) temporal(es) de la bandeja staging?\n"
            "(Tus fondos aprobados en ~/Pictures/Wallpapers no se tocan.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        staging_root = self._config.staging_dir.resolve()
        for path in list(self._downloaded_files):
            try:
                if path.resolve().is_relative_to(staging_root):
                    path.unlink(missing_ok=True)
            except OSError:
                pass
        self._downloaded_files.clear()
        self.files_list.clear()
        self._on_item_selected(None, None)
        self._sync_action_buttons()

    def _send_all_to_upscale(self) -> None:
        if self._downloaded_files:
            self.send_to_upscale.emit(list(self._downloaded_files))

    def _send_selected_to_upscale(self) -> None:
        selected = [
            Path(item.data(Qt.ItemDataRole.UserRole))
            for item in self.files_list.selectedItems()
        ]
        if selected:
            self.send_to_upscale.emit(selected)

    def _discard_selected(self) -> None:
        selected_items = self.files_list.selectedItems()
        if not selected_items:
            return
        for item in selected_items:
            path = Path(item.data(Qt.ItemDataRole.UserRole))
            if path in self._downloaded_files:
                self._downloaded_files.remove(path)
            # Delete from staging cache only (never delete directly from Wallpapers here)
            try:
                if path.resolve().is_relative_to(self._config.staging_dir.resolve()):
                    path.unlink(missing_ok=True)
            except OSError:
                pass
            row = self.files_list.row(item)
            self.files_list.takeItem(row)
        self._sync_action_buttons()
