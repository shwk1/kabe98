"""Tab 1: Global SFW explorer + collapsible staging tray + Batch/URL gallery-dl dialog."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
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
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import IMAGE_EXTENSIONS, AppConfig
from kabe98.core.downloader import DownloadJob, DownloadResult
from kabe98.core.image_ops import inspect_image
from kabe98.gui.tabs.explore_pane import ExplorePane
from kabe98.gui.theme import mono_font
from kabe98.gui.widgets.image_preview import ImagePreviewPanel
from kabe98.gui.widgets.thumb_delegate import BottomCheckThumbDelegate
from kabe98.gui.workers import DownloadWorker, StagingThumbWorker


class BatchDownloadDialog(QDialog):
    """Secondary Neo-Win98 dialog for gallery-dl direct URLs and Konachan tag batches."""

    file_downloaded = Signal(object)  # Path
    wallpapers_changed = Signal()
    status_message = Signal(str)

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._worker: DownloadWorker | None = None
        self._emitted_in_run: set[Path] = set()
        self.setWindowTitle("Descarga por lote o URL directa (gallery-dl)")
        self.resize(780, 520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        cfg_box = QGroupBox("Origen y filtros (gallery-dl)")
        cfg_layout = QHBoxLayout(cfg_box)

        left_form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("URL directa (Wallhaven / archive.org / galería)", "custom_url")
        self.mode_combo.addItem("Tags Konachan SFW", "custom_tags")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        left_form.addRow("Modo:", self.mode_combo)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(
            "https://wallhaven.cc/search?q=... | https://archive.org/details/..."
        )
        left_form.addRow("URL directa:", self.url_edit)

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("ej: landscape, night, sky, cyberpunk...")
        self.tags_edit.setEnabled(False)
        left_form.addRow("Tags (coma):", self.tags_edit)

        self.date_edit = QLineEdit()
        self.date_edit.setPlaceholderText("Opcional, ej: 2007-01-01..2009-12-31")
        self.date_edit.setEnabled(False)
        left_form.addRow("Rango fechas:", self.date_edit)

        right_form = QFormLayout()
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 500)
        self.limit_spin.setValue(10)
        right_form.addRow("Límite por lote:", self.limit_spin)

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

        self.staging_chk = QCheckBox("Guardar en bandeja temporal (para escalar)")
        self.staging_chk.setChecked(True)
        right_form.addRow(self.staging_chk)

        self.archive_chk = QCheckBox("Evitar duplicados (.archive.sqlite3)")
        self.archive_chk.setChecked(True)
        right_form.addRow(self.archive_chk)

        cfg_layout.addLayout(left_form, 3)
        cfg_layout.addLayout(right_form, 2)
        root.addWidget(cfg_box)

        bar = QHBoxLayout()
        self.start_btn = QPushButton("Iniciar Descarga")
        self.start_btn.setProperty("primary", True)
        self.start_btn.clicked.connect(self._start_download)
        bar.addWidget(self.start_btn)

        self.cancel_btn = QPushButton("Detener")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_download)
        bar.addWidget(self.cancel_btn)

        bar.addStretch(1)
        close_btn = QPushButton("Cerrar")
        close_btn.clicked.connect(self.close)
        bar.addWidget(close_btn)
        root.addLayout(bar)

        log_box = QGroupBox("Consola gallery-dl")
        log_layout = QVBoxLayout(log_box)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setProperty("console", True)
        self.console.setFont(mono_font(10))
        self.console.setPlaceholderText("C:\\KABE98> Listo para descargar por lote o URL directa...")
        log_layout.addWidget(self.console)
        root.addWidget(log_box, 1)

    def _on_mode_changed(self) -> None:
        is_url = self.mode_combo.currentData() == "custom_url"
        self.url_edit.setEnabled(is_url)
        self.tags_edit.setEnabled(not is_url)
        self.date_edit.setEnabled(not is_url)

    def _start_download(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        mode = self.mode_combo.currentData()
        custom_url = self.url_edit.text().strip() if mode == "custom_url" else None
        if mode == "custom_url" and not custom_url:
            QMessageBox.warning(self, "kabe98", "Introduce una URL para descargar.")
            return

        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        if mode == "custom_tags" and not tags:
            QMessageBox.warning(self, "kabe98", "Introduce al menos un tag de Konachan.")
            return

        dest_dir = (
            self._config.staging_dir
            if self.staging_chk.isChecked()
            else self._config.wallpapers_dir
        )
        job = DownloadJob(
            tags=tags if mode == "custom_tags" else [],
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

        self._emitted_in_run.clear()
        self.console.appendPlainText(f"=== Iniciando descarga en {dest_dir} ===")
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)

        self._worker = DownloadWorker(job)
        self._worker.log_line.connect(self.console.appendPlainText)
        self._worker.file_downloaded.connect(self._on_worker_file)
        self._worker.finished_job.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_worker_file(self, path: Path) -> None:
        self._emitted_in_run.add(path)
        self.file_downloaded.emit(path)

    def _cancel_download(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()

    def _on_finished(self, result: DownloadResult) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        count = len(result.new_files)
        self.console.appendPlainText(f"=== Fin: {count} archivo(s) nuevo(s) descargado(s) ===")
        for path in result.new_files:
            if path not in self._emitted_in_run:
                self._emitted_in_run.add(path)
                self.file_downloaded.emit(path)
        if not self.staging_chk.isChecked() and count > 0:
            self.wallpapers_changed.emit()
        self.status_message.emit(f"Lote gallery-dl finalizado: {count} archivo(s) nuevo(s).")

    def _on_failed(self, err: str) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.console.appendPlainText(f"[ERROR] {err}")
        QMessageBox.critical(self, "Error de descarga", err)

    def shutdown(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(2500)


class DownloadTab(QWidget):
    send_to_upscale = Signal(list)  # list[Path]
    wallpapers_changed = Signal()
    status_message = Signal(str)

    def __init__(
        self,
        config: AppConfig,
        monitor_size: tuple[int, int] = (1920, 1080),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._monitor_size = monitor_size
        self._staging_worker: StagingThumbWorker | None = None
        self._batch_dialog: BatchDownloadDialog | None = None
        self._downloaded_files: list[Path] = []
        self._path_to_item: dict[Path, QListWidgetItem] = {}
        self._build_ui()
        self._load_existing_staging()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Compact action bar (replaces nested QTabWidget)
        top_bar = QHBoxLayout()
        self.batch_btn = QPushButton("Lote / URL directa (gallery-dl)...")
        self.batch_btn.clicked.connect(self._open_batch_dialog)
        top_bar.addWidget(self.batch_btn)

        self.toggle_staging_btn = QPushButton("Bandeja temporal (0 imágenes · 0.0 MB) ▾")
        self.toggle_staging_btn.setCheckable(True)
        self.toggle_staging_btn.setChecked(False)
        self.toggle_staging_btn.toggled.connect(self._toggle_staging_tray)
        top_bar.addWidget(self.toggle_staging_btn)

        top_bar.addStretch(1)
        root.addLayout(top_bar)

        # Vertical splitter: ExplorePane (top) + collapsible staging tray (bottom)
        self.main_splitter = QSplitter(Qt.Orientation.Vertical)

        self.explore_pane = ExplorePane(self._config, self._monitor_size)
        self.explore_pane.send_to_upscale.connect(self.send_to_upscale.emit)
        self.explore_pane.wallpapers_changed.connect(self.wallpapers_changed.emit)
        self.explore_pane.staging_added.connect(self._on_explore_staging_added)
        self.explore_pane.status_message.connect(self.status_message.emit)
        self.main_splitter.addWidget(self.explore_pane)

        # Collapsible staging tray
        self.files_box = QGroupBox("Bandeja temporal de staging (0 imágenes · 0.0 MB)")
        files_layout = QVBoxLayout(self.files_box)

        tray_split = QSplitter(Qt.Orientation.Horizontal)

        self.files_list = QListWidget()
        self.files_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.files_list.setIconSize(QSize(128, 86))
        self.files_list.setGridSize(QSize(152, 164))
        self.files_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.files_list.setMovement(QListWidget.Movement.Static)
        self.files_list.setWordWrap(True)
        self.files_list.setSpacing(4)
        self.files_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.files_list.setFont(mono_font(8))
        self.files_list.setItemDelegate(BottomCheckThumbDelegate(self.files_list))
        self.files_list.currentItemChanged.connect(self._on_item_selected)
        self.files_list.itemSelectionChanged.connect(self._sync_action_buttons)
        self.files_list.itemChanged.connect(lambda _item: self._sync_action_buttons())
        tray_split.addWidget(self.files_list)

        preview_container = QWidget()
        pc_layout = QVBoxLayout(preview_container)
        pc_layout.setContentsMargins(0, 0, 0, 0)
        pc_layout.setSpacing(4)
        self.preview_panel = ImagePreviewPanel(
            "Selecciona una imagen de la bandeja",
            min_size=(220, 130),
        )
        pc_layout.addWidget(self.preview_panel, 1)

        self.preview_meta_lbl = QLabel("Sin imagen seleccionada.")
        self.preview_meta_lbl.setFont(mono_font(9))
        self.preview_meta_lbl.setWordWrap(True)
        pc_layout.addWidget(self.preview_meta_lbl)
        tray_split.addWidget(preview_container)

        tray_split.setStretchFactor(0, 3)
        tray_split.setStretchFactor(1, 2)
        files_layout.addWidget(tray_split, 1)

        files_btns = QHBoxLayout()
        self.check_all_staging_btn = QPushButton("Marcar todas")
        self.check_all_staging_btn.setEnabled(False)
        self.check_all_staging_btn.clicked.connect(lambda: self._set_all_staging_checked(True))
        files_btns.addWidget(self.check_all_staging_btn)

        self.uncheck_all_staging_btn = QPushButton("Desmarcar")
        self.uncheck_all_staging_btn.setEnabled(False)
        self.uncheck_all_staging_btn.clicked.connect(lambda: self._set_all_staging_checked(False))
        files_btns.addWidget(self.uncheck_all_staging_btn)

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
        files_btns.addStretch(1)
        files_layout.addLayout(files_btns)

        self.files_box.setVisible(False)
        self.main_splitter.addWidget(self.files_box)
        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 2)
        root.addWidget(self.main_splitter, 1)

    def _toggle_staging_tray(self, visible: bool) -> None:
        self.files_box.setVisible(visible)
        self._update_staging_header()

    def _open_batch_dialog(self) -> None:
        if self._batch_dialog is None:
            self._batch_dialog = BatchDownloadDialog(self._config, self)
            self._batch_dialog.file_downloaded.connect(
                lambda p: self._add_downloaded_file(p, auto_preview=False)
            )
            self._batch_dialog.wallpapers_changed.connect(self.wallpapers_changed.emit)
            self._batch_dialog.status_message.connect(self.status_message.emit)
        self._batch_dialog.show()
        self._batch_dialog.raise_()
        self._batch_dialog.activateWindow()

    def focus_search(self) -> None:
        self.explore_pane.focus_search()

    def handle_delete_key(self) -> None:
        if self.files_box.isVisible() and self.files_list.hasFocus():
            self._discard_selected()

    def shutdown(self) -> None:
        self.explore_pane.shutdown()
        if self._staging_worker and self._staging_worker.isRunning():
            self._staging_worker.cancel()
            self._staging_worker.wait(1500)
        if self._batch_dialog is not None:
            self._batch_dialog.shutdown()

    def _on_explore_staging_added(self, paths: list[Path]) -> None:
        for p in paths:
            self._add_downloaded_file(p, auto_preview=False)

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
        self._staging_worker = StagingThumbWorker(existing)
        self._staging_worker.thumb_ready.connect(self._on_staging_thumb_ready)
        self._staging_worker.start()

    def _on_staging_thumb_ready(self, path: Path, img: QImage) -> None:
        item = self._path_to_item.get(path)
        if item is not None and not img.isNull():
            try:
                item.setIcon(QIcon(QPixmap.fromImage(img)))
            except RuntimeError:
                self._path_to_item.pop(path, None)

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
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            orig = reader.size()
            if orig.isValid() and orig.width() > 0 and orig.height() > 0:
                ratio = min(128 / orig.width(), 86 / orig.height())
                reader.setScaledSize(
                    QSize(max(1, int(orig.width() * ratio)), max(1, int(orig.height() * ratio)))
                )
            img = reader.read()
            if not img.isNull():
                icon = QIcon(QPixmap.fromImage(img))

        short_name = path.name if len(path.name) <= 20 else f"{path.name[:17]}..."
        item = QListWidgetItem(icon, short_name)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Unchecked)
        item.setToolTip(path.name)
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        self.files_list.blockSignals(True)
        self.files_list.addItem(item)
        self.files_list.blockSignals(False)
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
            self.preview_panel.set_placeholder("Sin imagen seleccionada")
            self.preview_meta_lbl.setText("Sin imagen seleccionada.")
            self._sync_action_buttons()
            return

        path = Path(current.data(Qt.ItemDataRole.UserRole))
        self.preview_panel.load_path(path)
        try:
            info = inspect_image(path)
            self.preview_meta_lbl.setText(
                f"{path.name} | {info.width}×{info.height} ({info.aspect_label}) | "
                f"{info.fmt} | {info.size_human}"
            )
        except Exception:
            self.preview_meta_lbl.setText(path.name)
        self._sync_action_buttons()

    def _set_all_staging_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.files_list.blockSignals(True)
        for row in range(self.files_list.count()):
            it = self.files_list.item(row)
            if it is not None:
                it.setCheckState(state)
        self.files_list.blockSignals(False)
        self._sync_action_buttons()

    def _checked_staging_items(self) -> list[QListWidgetItem]:
        out: list[QListWidgetItem] = []
        for row in range(self.files_list.count()):
            it = self.files_list.item(row)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                out.append(it)
        return out

    def _target_staging_items(self) -> list[QListWidgetItem]:
        checked = self._checked_staging_items()
        return checked if checked else self.files_list.selectedItems()

    def _sync_action_buttons(self) -> None:
        has_files = bool(self._downloaded_files)
        checked = self._checked_staging_items()
        targets = checked if checked else self.files_list.selectedItems()
        has_sel = bool(targets)
        self.check_all_staging_btn.setEnabled(has_files)
        self.uncheck_all_staging_btn.setEnabled(bool(checked))
        self.send_all_btn.setEnabled(has_files)
        self.send_sel_btn.setEnabled(has_sel)
        self.discard_sel_btn.setEnabled(has_sel)
        self.clear_staging_btn.setEnabled(has_files)
        if len(targets) > 1:
            self.send_sel_btn.setText(f"Enviar {len(targets)} marcadas →")
        else:
            self.send_sel_btn.setText("Enviar seleccionadas →")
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
        arrow = "▴" if self.files_box.isVisible() else "▾"
        self.files_box.setTitle(f"Bandeja temporal de staging ({n} {label} · {mb:.1f} MB)")
        self.toggle_staging_btn.setText(f"Bandeja temporal ({n} {label} · {mb:.1f} MB) {arrow}")

    def remove_path(self, path: Path) -> None:
        resolved = path.resolve()
        for idx in range(self.files_list.count() - 1, -1, -1):
            item = self.files_list.item(idx)
            item_path = Path(item.data(Qt.ItemDataRole.UserRole))
            if item_path.resolve() == resolved:
                self._path_to_item.pop(item_path, None)
                self.files_list.takeItem(idx)
                if item_path in self._downloaded_files:
                    self._downloaded_files.remove(item_path)
        self._path_to_item.pop(path, None)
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
        self._path_to_item.clear()
        self.files_list.clear()
        self._on_item_selected(None, None)
        self._sync_action_buttons()

    def _send_all_to_upscale(self) -> None:
        if self._downloaded_files:
            self.send_to_upscale.emit(list(self._downloaded_files))

    def _send_selected_to_upscale(self) -> None:
        selected = [
            Path(item.data(Qt.ItemDataRole.UserRole))
            for item in self._target_staging_items()
        ]
        if selected:
            self.send_to_upscale.emit(selected)

    def _discard_selected(self) -> None:
        selected_items = self._target_staging_items()
        if not selected_items:
            return
        for item in selected_items:
            path = Path(item.data(Qt.ItemDataRole.UserRole))
            self._path_to_item.pop(path, None)
            if path in self._downloaded_files:
                self._downloaded_files.remove(path)
            try:
                if path.resolve().is_relative_to(self._config.staging_dir.resolve()):
                    path.unlink(missing_ok=True)
            except OSError:
                pass
            row = self.files_list.row(item)
            self.files_list.takeItem(row)
        self._sync_action_buttons()
