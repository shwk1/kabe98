"""Reusable Neo-Win98 sunken image preview panel with automatic resize and bounded decode."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImageReader, QPixmap, QResizeEvent
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class ImagePreviewPanel(QFrame):
    """Sunken preview frame that keeps aspect ratio on resize and scales large images on decode."""

    def __init__(
        self,
        placeholder: str = "Sin selección",
        *,
        min_size: tuple[int, int] = (280, 180),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("sunken", True)
        self._pixmap: QPixmap | None = None
        self._placeholder = placeholder

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self._label = QLabel(placeholder)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setMinimumSize(min_size[0], min_size[1])
        self._label.setWordWrap(True)
        layout.addWidget(self._label)

    def set_placeholder(self, text: str) -> None:
        self._pixmap = None
        self._placeholder = text
        self._label.setPixmap(QPixmap())
        self._label.setText(text)

    def set_pixmap(self, pixmap: QPixmap | None, fallback_text: str = "No se pudo cargar vista previa") -> None:
        if pixmap is None or pixmap.isNull():
            self.set_placeholder(fallback_text)
            return
        self._pixmap = pixmap
        self._render()

    def load_bytes(self, data: bytes, fallback_text: str = "No se pudo decodificar la vista previa") -> bool:
        pix = QPixmap()
        if pix.loadFromData(data):
            self.set_pixmap(pix)
            return True
        self.set_placeholder(fallback_text)
        return False

    def load_path(
        self,
        path: Path,
        *,
        max_dim: int = 1600,
        fallback_text: str = "No se pudo cargar vista previa",
    ) -> bool:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        orig = reader.size()
        if orig.isValid():
            w, h = orig.width(), orig.height()
            if w > max_dim or h > max_dim:
                ratio = min(max_dim / w, max_dim / h)
                reader.setScaledSize(QSize(max(1, int(w * ratio)), max(1, int(h * ratio))))
        img = reader.read()
        if img.isNull():
            self.set_placeholder(fallback_text)
            return False
        self.set_pixmap(QPixmap.fromImage(img))
        return True

    def _render(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        target = self._label.size()
        if target.width() <= 0 or target.height() <= 0:
            return
        scaled = self._pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._label.setPixmap(scaled)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render()
