"""Tab 3: Before/After visual comparator with optional manual aspect crop & approve."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import AppConfig
from kabe98.core.image_ops import apply_normalized_crop, compute_aspect_crop_box
from kabe98.core.library import approve_to_wallpapers
from kabe98.core.upscaler import UpscaleResult
from kabe98.gui.theme import mono_font
from kabe98.gui.widgets.compare_view import BeforeAfterView


class CompareTab(QWidget):
    wallpaper_approved = Signal()
    staging_item_consumed = Signal(object)  # Path

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = config
        self._items: list[UpscaleResult] = []
        self._current: UpscaleResult | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left list of pending upscaled items
        left_box = QGroupBox("Pendientes de revisión")
        left_layout = QVBoxLayout(left_box)
        self.items_list = QListWidget()
        self.items_list.currentRowChanged.connect(self._on_row_changed)
        left_layout.addWidget(self.items_list)

        self.meta_lbl = QLabel("Sin selección.")
        self.meta_lbl.setFont(mono_font(9))
        self.meta_lbl.setWordWrap(True)
        left_layout.addWidget(self.meta_lbl)

        splitter.addWidget(left_box)

        # Right comparator + controls
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)

        # Zoom & crop toolbar
        tools = QHBoxLayout()
        tools.addWidget(QLabel("Zoom:"))
        for label, z in (("Ajustar", 0.0), ("100%", 1.0), ("200%", 2.0)):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _chk=False, val=z: self.viewer.set_zoom(val))
            tools.addWidget(btn)

        tools.addSpacing(12)
        tools.addWidget(QLabel("Recorte opcional:"))
        self.crop_combo = QComboBox()
        self.crop_combo.addItem("Sin recorte (proporción original)", 0.0)
        self.crop_combo.addItem("16:9 (Widescreen)", 16 / 9)
        self.crop_combo.addItem("16:10 (Laptop)", 16 / 10)
        self.crop_combo.addItem("4:3 (Clásico)", 4 / 3)
        self.crop_combo.currentIndexChanged.connect(self._update_crop_preview)
        tools.addWidget(self.crop_combo)

        tools.addWidget(QLabel("Encuadre:"))
        self.anchor_slider = QSlider(Qt.Orientation.Horizontal)
        self.anchor_slider.setRange(0, 100)
        self.anchor_slider.setValue(50)
        self.anchor_slider.setFixedWidth(120)
        self.anchor_slider.setEnabled(False)
        self.anchor_slider.valueChanged.connect(self._update_crop_preview)
        tools.addWidget(self.anchor_slider)
        tools.addStretch(1)
        right_layout.addLayout(tools)

        self.viewer = BeforeAfterView()
        right_layout.addWidget(self.viewer, 1)

        # Approve / Discard bar
        actions = QHBoxLayout()
        hint = QLabel("Arrastra con clic izq. para mover el divisor | Rueda para zoom | Shift+arrastrar para mover")
        hint.setFont(mono_font(8))
        actions.addWidget(hint, 1)

        self.discard_btn = QPushButton("Descartar")
        self.discard_btn.setEnabled(False)
        self.discard_btn.clicked.connect(self._discard_current)
        actions.addWidget(self.discard_btn)

        self.approve_btn = QPushButton("Aprobar y Guardar en ~/Pictures/Wallpapers")
        self.approve_btn.setProperty("primary", True)
        self.approve_btn.setEnabled(False)
        self.approve_btn.clicked.connect(self._approve_current)
        actions.addWidget(self.approve_btn)
        right_layout.addLayout(actions)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, 1)

    def add_result(self, res: UpscaleResult) -> None:
        self._items.append(res)
        item = QListWidgetItem(
            f"{res.src_path.name} ({res.src_size[0]}×{res.src_size[1]} → {res.out_size[0]}×{res.out_size[1]})"
        )
        self.items_list.addItem(item)
        if self.items_list.currentRow() < 0:
            self.items_list.setCurrentRow(0)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._items):
            self._current = None
            self.viewer.clear_images()
            self.meta_lbl.setText("Sin selección.")
            self.approve_btn.setEnabled(False)
            self.discard_btn.setEnabled(False)
            return

        res = self._items[row]
        self._current = res
        self.viewer.set_images(res.src_path, res.out_path)
        self.meta_lbl.setText(
            f"Original: {res.src_size[0]}×{res.src_size[1]}\n"
            f"GPU ({res.scale}x): {res.out_size[0]}×{res.out_size[1]}\n"
            f"Modelo: {res.model_name}\n"
            f"Tiempo GPU: {res.elapsed_sec:.2f} s"
        )
        self.approve_btn.setEnabled(True)
        self.discard_btn.setEnabled(True)
        self._update_crop_preview()

    def _current_crop_box(self) -> tuple[float, float, float, float] | None:
        if not self._current:
            return None
        target_aspect = float(self.crop_combo.currentData() or 0.0)
        if target_aspect <= 0.0:
            return None
        anchor = self.anchor_slider.value() / 100.0
        w, h = self._current.out_size
        return compute_aspect_crop_box(w, h, target_aspect, anchor_y=anchor, anchor_x=anchor)

    def _update_crop_preview(self) -> None:
        box = self._current_crop_box()
        self.anchor_slider.setEnabled(box is not None)
        self.viewer.set_crop_box(box)

    def _approve_current(self) -> None:
        row = self.items_list.currentRow()
        if row < 0 or not self._current:
            return
        res = self._current
        box = self._current_crop_box()
        stem = f"{res.src_path.stem}-{res.scale}x"
        try:
            if box is not None:
                with Image.open(res.out_path) as img:
                    cropped = apply_normalized_crop(img, box)
                    saved = approve_to_wallpapers(
                        cropped,
                        self._config.wallpapers_dir,
                        stem=stem,
                        fmt=self._config.output_format,
                        quality=self._config.jpeg_quality,
                    )
            else:
                saved = approve_to_wallpapers(
                    res.out_path,
                    self._config.wallpapers_dir,
                    stem=stem,
                    fmt=self._config.output_format,
                    quality=self._config.jpeg_quality,
                )
        except Exception as exc:
            QMessageBox.critical(self, "Error al guardar", str(exc))
            return

        # Clean up temporary upscaled copy (and staging source if it came from staging)
        try:
            if res.out_path.resolve().is_relative_to(self._config.upscaled_dir.resolve()):
                res.out_path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            if res.src_path.resolve().is_relative_to(self._config.staging_dir.resolve()):
                res.src_path.unlink(missing_ok=True)
                self.staging_item_consumed.emit(res.src_path)
        except OSError:
            pass

        self._remove_row(row)
        self.wallpaper_approved.emit()
        QMessageBox.information(
            self,
            "Fondo guardado",
            f"Guardado en ~/Pictures/Wallpapers:\n{saved.name}",
        )

    def _discard_current(self) -> None:
        row = self.items_list.currentRow()
        if row < 0 or not self._current:
            return
        self._current.out_path.unlink(missing_ok=True)
        self._remove_row(row)

    def _remove_row(self, row: int) -> None:
        self._items.pop(row)
        self.items_list.takeItem(row)
        if self._items:
            self.items_list.setCurrentRow(min(row, len(self._items) - 1))
        else:
            self._on_row_changed(-1)
