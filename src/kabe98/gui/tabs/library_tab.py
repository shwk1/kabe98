"""Tab 4: Collection manager for ~/Pictures/Wallpapers (flat directory + NixOS symlink safety)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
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
from kabe98.core.library import apply_plasma_wallpaper, list_wallpapers, trash_wallpaper
from kabe98.gui.theme import mono_font


class LibraryTab(QWidget):
    send_to_upscale = Signal(list)  # list[Path]
    count_changed = Signal(int)

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._all_items: list[ImageInfo] = []
        self._filtered: list[ImageInfo] = []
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
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setFont(mono_font(9))
        self.table.currentCellChanged.connect(self._on_selection_changed)
        splitter.addWidget(self.table)

        preview_box = QGroupBox("Vista previa y acciones")
        p_layout = QVBoxLayout(preview_box)

        self.preview_frame = QFrame()
        self.preview_frame.setProperty("sunken", True)
        pf_layout = QVBoxLayout(self.preview_frame)
        self.preview_lbl = QLabel("Selecciona un fondo de la lista")
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setMinimumSize(320, 200)
        pf_layout.addWidget(self.preview_lbl)
        p_layout.addWidget(self.preview_frame, 1)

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
        self.trash_btn.clicked.connect(self._trash_selected)
        p_layout.addWidget(self.trash_btn)

        splitter.addWidget(preview_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

    def refresh(self) -> None:
        self._all_items = list_wallpapers(self._config.wallpapers_dir)
        self.count_changed.emit(len(self._all_items))
        self._apply_filter()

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
        self.table.setRowCount(0)
        for row, info in enumerate(self._filtered):
            self.table.insertRow(row)
            status = "NixOS (solo lectura)" if info.is_protected else ("Baja res." if info.is_low_res else "OK")
            self.table.setItem(row, 0, QTableWidgetItem(info.path.name))
            self.table.setItem(row, 1, QTableWidgetItem(f"{info.width}×{info.height}"))
            self.table.setItem(row, 2, QTableWidgetItem(info.aspect_label))
            self.table.setItem(row, 3, QTableWidgetItem(info.size_human))
            self.table.setItem(row, 4, QTableWidgetItem(status))

        if self._filtered:
            self.table.selectRow(0)
        else:
            self._on_selection_changed(-1, 0, -1, 0)

    def _current_info(self) -> ImageInfo | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._filtered):
            return None
        return self._filtered[row]

    def _on_selection_changed(self, row: int, _col: int, _prev_r: int, _prev_c: int) -> None:
        if row < 0 or row >= len(self._filtered):
            self.preview_lbl.setPixmap(QPixmap())
            self.preview_lbl.setText("Sin selección")
            self.info_lbl.setText("")
            self.upscale_btn.setEnabled(False)
            self.apply_btn.setEnabled(False)
            self.trash_btn.setEnabled(False)
            return

        info = self._filtered[row]
        pix = QPixmap(str(info.path))
        if not pix.isNull():
            scaled = pix.scaled(
                self.preview_lbl.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview_lbl.setPixmap(scaled)
        else:
            self.preview_lbl.setText("No se pudo cargar vista previa")

        prot_note = "\n[Protegido: symlink de NixOS /nix/store]" if info.is_protected else ""
        self.info_lbl.setText(
            f"Archivo: {info.path.name}\n"
            f"Resolución: {info.width}×{info.height} ({info.aspect_label})\n"
            f"Formato: {info.fmt} | Peso: {info.size_human}{prot_note}"
        )
        self.upscale_btn.setEnabled(True)
        self.apply_btn.setEnabled(True)
        self.trash_btn.setEnabled(not info.is_protected)

    def _send_selected_to_upscale(self) -> None:
        info = self._current_info()
        if info:
            self.send_to_upscale.emit([info.path])

    def _apply_selected(self) -> None:
        info = self._current_info()
        if not info:
            return
        ok, msg = apply_plasma_wallpaper(info.path)
        if ok:
            QMessageBox.information(self, "KDE Plasma", msg)
        else:
            QMessageBox.warning(self, "KDE Plasma", msg)

    def _trash_selected(self) -> None:
        info = self._current_info()
        if not info or info.is_protected:
            return
        reply = QMessageBox.question(
            self,
            "Mover a Papelera",
            f"¿Mover '{info.path.name}' a la papelera?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            trash_wallpaper(info.path)
            self.refresh()
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))
