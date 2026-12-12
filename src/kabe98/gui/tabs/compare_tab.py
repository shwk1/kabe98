"""Tab 3: Before/After visual comparator with optional manual aspect crop & approve."""

from __future__ import annotations

from pathlib import Path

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
from kabe98.core.library import apply_plasma_wallpaper, approve_to_wallpapers
from kabe98.core.upscaler import UpscaleResult
from kabe98.gui.theme import mono_font
from kabe98.gui.widgets.compare_view import BeforeAfterView


class CompareTab(QWidget):
    wallpaper_approved = Signal()
    staging_item_consumed = Signal(object)  # Path
    reupscale_requested = Signal(list)  # list[Path]
    status_message = Signal(str)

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

        self.approve_all_btn = QPushButton("Aprobar todo")
        self.approve_all_btn.setEnabled(False)
        self.approve_all_btn.clicked.connect(self._approve_all)
        left_layout.addWidget(self.approve_all_btn)

        splitter.addWidget(left_box)

        # Right comparator + controls
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)

        # Zoom & crop toolbar
        tools = QHBoxLayout()
        tools.addWidget(QLabel("Zoom:"))
        for label, z in (("Ajustar (0)", 0.0), ("100% (1)", 1.0), ("200% (2)", 2.0)):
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

        # Approve / Discard / Re-upscale bar
        actions = QHBoxLayout()
        hint = QLabel("Clic izq.: divisor | Rueda / 0-1-2: zoom | Shift+arrastrar: mover | Enter: aprobar | Supr: descartar")
        hint.setFont(mono_font(8))
        actions.addWidget(hint, 1)

        self.reupscale_btn = QPushButton("Re-escalar con otro modelo")
        self.reupscale_btn.setEnabled(False)
        self.reupscale_btn.clicked.connect(self._reupscale_current)
        actions.addWidget(self.reupscale_btn)

        self.discard_btn = QPushButton("Descartar")
        self.discard_btn.setEnabled(False)
        self.discard_btn.clicked.connect(self.discard_current)
        actions.addWidget(self.discard_btn)

        self.approve_plasma_btn = QPushButton("Aprobar y fijar en Plasma")
        self.approve_plasma_btn.setEnabled(False)
        self.approve_plasma_btn.clicked.connect(lambda: self.approve_current(apply_plasma=True))
        actions.addWidget(self.approve_plasma_btn)

        self.approve_btn = QPushButton("Aprobar y Guardar")
        self.approve_btn.setProperty("primary", True)
        self.approve_btn.setEnabled(False)
        self.approve_btn.clicked.connect(lambda: self.approve_current(apply_plasma=False))
        actions.addWidget(self.approve_btn)
        right_layout.addLayout(actions)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, 1)

    def pending_count(self) -> int:
        return len(self._items)

    def add_result(self, res: UpscaleResult) -> None:
        self._items.append(res)
        item = QListWidgetItem(
            f"{res.src_path.name} ({res.src_size[0]}×{res.src_size[1]} → {res.out_size[0]}×{res.out_size[1]})"
        )
        self.items_list.addItem(item)
        self.approve_all_btn.setEnabled(bool(self._items))
        if self.items_list.currentRow() < 0:
            self.items_list.setCurrentRow(0)

    def set_zoom(self, zoom: float) -> None:
        self.viewer.set_zoom(zoom)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._items):
            self._current = None
            self.viewer.clear_images()
            self.meta_lbl.setText("Sin selección.")
            self.approve_btn.setEnabled(False)
            self.approve_plasma_btn.setEnabled(False)
            self.discard_btn.setEnabled(False)
            self.reupscale_btn.setEnabled(False)
            self.approve_all_btn.setEnabled(bool(self._items))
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
        self.approve_plasma_btn.setEnabled(True)
        self.discard_btn.setEnabled(True)
        self.reupscale_btn.setEnabled(res.src_path.is_file())
        self.approve_all_btn.setEnabled(bool(self._items))
        self._update_crop_preview()

    def _crop_box_for(self, res: UpscaleResult) -> tuple[float, float, float, float] | None:
        target_aspect = float(self.crop_combo.currentData() or 0.0)
        if target_aspect <= 0.0:
            return None
        anchor = self.anchor_slider.value() / 100.0
        w, h = res.out_size
        return compute_aspect_crop_box(w, h, target_aspect, anchor_y=anchor, anchor_x=anchor)

    def _current_crop_box(self) -> tuple[float, float, float, float] | None:
        if not self._current:
            return None
        return self._crop_box_for(self._current)

    def _update_crop_preview(self) -> None:
        box = self._current_crop_box()
        self.anchor_slider.setEnabled(box is not None)
        self.viewer.set_crop_box(box)

    def _save_result(self, res: UpscaleResult, box: tuple[float, float, float, float] | None) -> Path:
        stem = f"{res.src_path.stem}-{res.scale}x"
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
        return saved

    def approve_current(self, *, apply_plasma: bool = False) -> None:
        row = self.items_list.currentRow()
        if row < 0 or not self._current:
            return
        res = self._current
        box = self._current_crop_box()
        try:
            saved = self._save_result(res, box)
        except Exception as exc:
            QMessageBox.critical(self, "Error al guardar", str(exc))
            return

        self._remove_row(row)
        self.wallpaper_approved.emit()

        if apply_plasma:
            ok, msg = apply_plasma_wallpaper(saved)
            self.status_message.emit(msg if ok else f"Guardado {saved.name} ({msg})")
        else:
            self.status_message.emit(f"Guardado en ~/Pictures/Wallpapers: {saved.name}")

    def _approve_all(self) -> None:
        if not self._items:
            return
        if float(self.crop_combo.currentData() or 0.0) > 0.0:
            reply = QMessageBox.question(
                self,
                "Aprobar todo",
                "Tienes un recorte manual activo.\n"
                "«Aprobar todo» guardará cada imagen en su proporción original sin aplicar el recorte actual al resto del lote.\n\n"
                "¿Continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        saved_count = 0
        errors: list[str] = []
        while self._items:
            res = self._items[0]
            try:
                self._save_result(res, None)
                saved_count += 1
            except Exception as exc:
                errors.append(f"{res.src_path.name}: {exc}")
                break
            self._remove_row(0)

        if saved_count > 0:
            self.wallpaper_approved.emit()
            self.status_message.emit(
                f"{saved_count} fondo(s) aprobado(s) y guardado(s) en ~/Pictures/Wallpapers."
            )
        if errors:
            QMessageBox.critical(self, "Error al aprobar lote", "\n".join(errors))

    def _reupscale_current(self) -> None:
        row = self.items_list.currentRow()
        if row < 0 or not self._current:
            return
        res = self._current
        src = res.src_path
        try:
            if res.out_path.resolve().is_relative_to(self._config.upscaled_dir.resolve()):
                res.out_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._remove_row(row)
        if src.is_file():
            self.reupscale_requested.emit([src])
            self.status_message.emit(f"Re-enviado a Escalar (GPU): {src.name}")

    def discard_current(self) -> None:
        row = self.items_list.currentRow()
        if row < 0 or not self._current:
            return
        name = self._current.src_path.name
        self._current.out_path.unlink(missing_ok=True)
        self._remove_row(row)
        self.status_message.emit(f"Descartado: {name}")

    def _remove_row(self, row: int) -> None:
        self._items.pop(row)
        self.items_list.takeItem(row)
        self.approve_all_btn.setEnabled(bool(self._items))
        if self._items:
            self.items_list.setCurrentRow(min(row, len(self._items) - 1))
        else:
            self._on_row_changed(-1)
