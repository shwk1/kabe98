"""Tab 4: Collection manager for ~/Pictures/Wallpapers (flat directory + NixOS symlink safety)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import AppConfig
from kabe98.core.image_ops import ImageInfo
from kabe98.core.library import apply_plasma_wallpaper, trash_wallpaper
from kabe98.gui.theme import mono_font
from kabe98.gui.widgets.image_preview import ImagePreviewPanel
from kabe98.gui.workers import LibraryScanWorker


class LibraryTab(QWidget):
    send_to_upscale = Signal(list)  # list[Path]
    count_changed = Signal(int)
    status_message = Signal(str)

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._all_items: list[ImageInfo] = []
        self._filtered: list[ImageInfo] = []
        self._scan_worker: LibraryScanWorker | None = None
        self._pending_refresh = False
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # Filter bar
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Filtro:"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("Todos los fondos", "all")
        self.filter_combo.addItem("Baja resolución (< 1920×1080)", "lowres")
        self.filter_combo.addItem("Clásicos 4:3 / 5:4", "43")
        self.filter_combo.addItem("Protegidos por NixOS", "protected")
        self.filter_combo.currentIndexChanged.connect(self._apply_filter)
        bar.addWidget(self.filter_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por nombre...")
        self.search_edit.textChanged.connect(self._apply_filter)
        bar.addWidget(self.search_edit, 1)

        refresh_btn = QPushButton("↻ Actualizar")
        refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(refresh_btn)

        open_dir_btn = QPushButton("Abrir ~/Pictures/Wallpapers")
        open_dir_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.wallpapers_dir)))
        )
        bar.addWidget(open_dir_btn)
        root.addLayout(bar)

        # Splitter: table on left, preview & actions on right
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Archivo", "Resolución", "Aspecto", "Peso", "Estado"]
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setSortingEnabled(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFont(mono_font(9))
        self.table.currentCellChanged.connect(self._on_selection_changed)
        self.table.itemSelectionChanged.connect(self._sync_selection_buttons)
        self.table.itemChanged.connect(lambda _item: self._sync_selection_buttons())
        splitter.addWidget(self.table)

        preview_box = QGroupBox("Vista previa y acciones")
        p_layout = QVBoxLayout(preview_box)

        self.preview_panel = ImagePreviewPanel(
            "Selecciona un fondo de la lista",
            min_size=(320, 200),
        )
        p_layout.addWidget(self.preview_panel, 1)

        self.info_lbl = QLabel("")
        self.info_lbl.setFont(mono_font(9))
        self.info_lbl.setWordWrap(True)
        p_layout.addWidget(self.info_lbl)

        self.upscale_btn = QPushButton("Enviar a Escalar (GPU) →")
        self.upscale_btn.setProperty("primary", True)
        self.upscale_btn.setEnabled(False)
        self.upscale_btn.clicked.connect(self._send_selected_to_upscale)
        p_layout.addWidget(self.upscale_btn)

        self.apply_btn = QPushButton("Fijar como fondo actual en Plasma")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply_selected)
        p_layout.addWidget(self.apply_btn)

        self.trash_btn = QPushButton("Mover a Papelera")
        self.trash_btn.setEnabled(False)
        self.trash_btn.clicked.connect(self.trash_selected)
        p_layout.addWidget(self.trash_btn)

        splitter.addWidget(preview_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

    def focus_search(self) -> None:
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def shutdown(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.wait(1500)

    def refresh(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            self._pending_refresh = True
            return
        self._pending_refresh = False
        self._scan_worker = LibraryScanWorker(self._config.wallpapers_dir)
        self._scan_worker.scan_ready.connect(self._on_scan_ready)
        self._scan_worker.start()

    def _on_scan_ready(self, items: list[ImageInfo]) -> None:
        self._all_items = items
        self.count_changed.emit(len(self._all_items))
        self._apply_filter()
        if self._pending_refresh:
            self.refresh()

    def _apply_filter(self) -> None:
        mode = self.filter_combo.currentData()
        q = self.search_edit.text().strip().lower()
        out: list[ImageInfo] = []
        for info in self._all_items:
            if q and q not in info.path.name.lower():
                continue
            if mode == "lowres" and not info.is_low_res:
                continue
            if mode == "43" and info.aspect_label not in ("4:3", "5:4"):
                continue
            if mode == "protected" and not info.is_protected:
                continue
            out.append(info)

        self._filtered = out
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for row, info in enumerate(self._filtered):
            self.table.insertRow(row)
            status = "NixOS (solo lectura)" if info.is_protected else ("Baja res." if info.is_low_res else "OK")
            name_item = QTableWidgetItem(info.path.name)
            name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            name_item.setCheckState(Qt.CheckState.Unchecked)
            name_item.setData(Qt.ItemDataRole.UserRole, info)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, QTableWidgetItem(f"{info.width}×{info.height}"))
            self.table.setItem(row, 2, QTableWidgetItem(info.aspect_label))
            self.table.setItem(row, 3, QTableWidgetItem(info.size_human))
            self.table.setItem(row, 4, QTableWidgetItem(status))
        self.table.setSortingEnabled(True)
        self.table.blockSignals(False)

        if self._filtered:
            self.table.selectRow(0)
            self._on_selection_changed(0, 0, -1, -1)
        else:
            self._on_selection_changed(-1, 0, -1, 0)

    def _info_at_row(self, row: int) -> ImageInfo | None:
        if row < 0 or row >= self.table.rowCount():
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        info = item.data(Qt.ItemDataRole.UserRole)
        return info if isinstance(info, ImageInfo) else None

    def _current_info(self) -> ImageInfo | None:
        return self._info_at_row(self.table.currentRow())

    def _selected_infos(self) -> list[ImageInfo]:
        checked: list[ImageInfo] = []
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                info = self._info_at_row(row)
                if info is not None:
                    checked.append(info)
        if checked:
            return checked
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        out: list[ImageInfo] = []
        for row in rows:
            info = self._info_at_row(row)
            if info is not None:
                out.append(info)
        return out

    def _sync_selection_buttons(self) -> None:
        selected = self._selected_infos()
        n = len(selected)
        self.upscale_btn.setEnabled(n > 0)
        self.apply_btn.setEnabled(self._current_info() is not None)
        trashable = [info for info in selected if not info.is_protected]
        self.trash_btn.setEnabled(bool(trashable))
        if n > 1:
            self.upscale_btn.setText(f"Enviar {n} fondos a Escalar (GPU) →")
            self.trash_btn.setText(f"Mover {len(trashable)} a Papelera")
        else:
            self.upscale_btn.setText("Enviar a Escalar (GPU) →")
            self.trash_btn.setText("Mover a Papelera")

    def _on_selection_changed(self, row: int, _col: int, _prev_r: int, _prev_c: int) -> None:
        info = self._info_at_row(row)
        if info is None:
            self.preview_panel.set_placeholder("Sin selección")
            self.info_lbl.setText("")
            self._sync_selection_buttons()
            return

        self.preview_panel.load_path(info.path)

        prot_note = "\n[Protegido: symlink de NixOS /nix/store]" if info.is_protected else ""
        self.info_lbl.setText(
            f"Archivo: {info.path.name}\n"
            f"Resolución: {info.width}×{info.height} ({info.aspect_label})\n"
            f"Formato: {info.fmt} | Peso: {info.size_human}{prot_note}"
        )
        self._sync_selection_buttons()

    def _send_selected_to_upscale(self) -> None:
        selected = self._selected_infos()
        if selected:
            self.send_to_upscale.emit([info.path for info in selected])

    def _apply_selected(self) -> None:
        info = self._current_info()
        if not info:
            return
        ok, msg = apply_plasma_wallpaper(info.path)
        if ok:
            self.status_message.emit(msg)
        else:
            QMessageBox.warning(self, "KDE Plasma", msg)

    def trash_selected(self) -> None:
        trashable = [info for info in self._selected_infos() if not info.is_protected]
        if not trashable:
            return
        prompt = (
            f"¿Mover '{trashable[0].path.name}' a la papelera?"
            if len(trashable) == 1
            else f"¿Mover {len(trashable)} fondos seleccionados a la papelera?"
        )
        reply = QMessageBox.question(
            self,
            "Mover a Papelera",
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            for info in trashable:
                trash_wallpaper(info.path)
            msg = (
                f"Movido a Papelera: {trashable[0].path.name}"
                if len(trashable) == 1
                else f"Movidos {len(trashable)} fondos a la Papelera."
            )
            self.status_message.emit(msg)
            self.refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))
