"""Interactive Before/After split-slider viewer with zoom, pan, and optional crop overlay."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget


class BeforeAfterView(QWidget):
    """Split-screen comparison widget: Original (left) vs Upscaled (right)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(400, 280)
        self.setMouseTracking(True)
        self._before: QPixmap | None = None
        self._after: QPixmap | None = None
        self._before_fit: QPixmap | None = None
        self._after_fit: QPixmap | None = None
        self._fit_cache_size: QSize = QSize()
        self._split: float = 0.5
        self._zoom: float = 0.0  # 0.0 = fit to widget
        self._pan = QPointF(0.0, 0.0)
        self._dragging_split = False
        self._panning = False
        self._last_mouse = QPointF(0.0, 0.0)
        self._crop_box: tuple[float, float, float, float] | None = None

    def _invalidate_fit_cache(self) -> None:
        self._before_fit = None
        self._after_fit = None
        self._fit_cache_size = QSize()

    def _ensure_fit_cache(self, target_size: QSize) -> tuple[QPixmap, QPixmap]:
        assert self._before is not None and self._after is not None
        if (
            self._before_fit is not None
            and self._after_fit is not None
            and self._fit_cache_size == target_size
        ):
            return self._before_fit, self._after_fit
        self._before_fit = self._before.scaled(
            target_size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self._after_fit = self._after.scaled(
            target_size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._fit_cache_size = target_size
        return self._before_fit, self._after_fit

    def set_images(self, before_path: Path, after_path: Path) -> None:
        self._before = QPixmap(str(before_path))
        self._after = QPixmap(str(after_path))
        self._invalidate_fit_cache()
        self._zoom = 0.0
        self._pan = QPointF(0.0, 0.0)
        self._split = 0.5
        self.update()

    def clear_images(self) -> None:
        self._before = None
        self._after = None
        self._invalidate_fit_cache()
        self._crop_box = None
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._invalidate_fit_cache()

    def set_zoom(self, zoom: float) -> None:
        """Set zoom factor (0.0 = fit, 1.0 = 100%, 2.0 = 200%)."""
        self._zoom = max(0.0, min(8.0, zoom))
        if self._zoom == 0.0:
            self._pan = QPointF(0.0, 0.0)
        self.update()

    def set_crop_box(self, box: tuple[float, float, float, float] | None) -> None:
        self._crop_box = box
        self.update()

    def _image_rect(self) -> QRectF:
        if not self._after or self._after.isNull():
            return QRectF()
        img_w = float(self._after.width())
        img_h = float(self._after.height())
        w = float(self.width())
        h = float(self.height())
        if self._zoom <= 0.0:
            scale = min(w / img_w, h / img_h)
            draw_w = img_w * scale
            draw_h = img_h * scale
            return QRectF((w - draw_w) / 2.0, (h - draw_h) / 2.0, draw_w, draw_h)
        draw_w = img_w * self._zoom
        draw_h = img_h * self._zoom
        cx = (w - draw_w) / 2.0 + self._pan.x()
        cy = (h - draw_h) / 2.0 + self._pan.y()
        return QRectF(cx, cy, draw_w, draw_h)

    def paintEvent(self, event) -> None:  # noqa: N802
        _ = event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#141414"))

        if not self._after or self._after.isNull() or not self._before or self._before.isNull():
            painter.setPen(QColor("#888888"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Selecciona una imagen escalada para comparar Antes / Después",
            )
            return

        target = self._image_rect()
        split_x = target.left() + target.width() * self._split

        if self._zoom <= 0.0 and target.width() >= 1.0 and target.height() >= 1.0:
            fit_sz = QSize(max(1, round(target.width())), max(1, round(target.height())))
            before_src, after_src = self._ensure_fit_cache(fit_sz)
        else:
            before_src, after_src = self._before, self._after

        # Left side: Original (Before)
        painter.save()
        painter.setClipRect(QRectF(target.left(), target.top(), split_x - target.left(), target.height()))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawPixmap(target, before_src, QRectF(before_src.rect()))
        painter.restore()

        # Right side: Upscaled (After)
        painter.save()
        painter.setClipRect(QRectF(split_x, target.top(), target.right() - split_x, target.height()))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._zoom > 0.0)
        painter.drawPixmap(target, after_src, QRectF(after_src.rect()))
        painter.restore()

        # Optional crop preview overlay
        if self._crop_box is not None:
            x0, y0, x1, y1 = self._crop_box
            crop_rect = QRectF(
                target.left() + x0 * target.width(),
                target.top() + y0 * target.height(),
                (x1 - x0) * target.width(),
                (y1 - y0) * target.height(),
            )
            shade = QColor(0, 0, 0, 145)
            painter.fillRect(QRectF(target.left(), target.top(), target.width(), crop_rect.top() - target.top()), shade)
            painter.fillRect(QRectF(target.left(), crop_rect.bottom(), target.width(), target.bottom() - crop_rect.bottom()), shade)
            painter.fillRect(QRectF(target.left(), crop_rect.top(), crop_rect.left() - target.left(), crop_rect.height()), shade)
            painter.fillRect(QRectF(crop_rect.right(), crop_rect.top(), target.right() - crop_rect.right(), crop_rect.height()), shade)
            painter.setPen(QPen(QColor("#ffff55"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(crop_rect)

        # Split handle line (Neo-Win98 focus blue + crisp white)
        painter.setPen(QPen(QColor("#000000"), 3))
        painter.drawLine(QPointF(split_x, target.top()), QPointF(split_x, target.bottom()))
        painter.setPen(QPen(QColor("#1084d0"), 1))
        painter.drawLine(QPointF(split_x, target.top()), QPointF(split_x, target.bottom()))

        # Viewport-anchored corner badges (always visible even at >100% zoom)
        self._draw_badge(painter, 8, 8, "ANTES (ORIGINAL)")
        self._draw_badge(painter, max(158, self.width() - 150), 8, "DESPUÉS (GPU)")

    @staticmethod
    def _draw_badge(painter: QPainter, x: int, y: int, text: str) -> None:
        rect = QRectF(x, y, 142, 20)
        painter.fillRect(rect, QColor("#000080"))
        painter.setPen(QColor("#ffffff"))
        painter.drawRect(rect)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._after or self._after.isNull():
            return
        pos = event.position()
        self._last_mouse = pos
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton
            and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self._panning = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging_split = True
            self._update_split(pos.x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if self._panning:
            delta = pos - self._last_mouse
            self._pan += delta
            self._last_mouse = pos
            self.update()
            return
        if self._dragging_split:
            self._update_split(pos.x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        _ = event
        self._dragging_split = False
        self._panning = False
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if not self._after or self._after.isNull():
            return
        delta = event.angleDelta().y()
        if delta == 0:
            return
        if self._zoom > 0.0:
            cur = self._zoom
        else:
            img_w = max(1.0, float(self._after.width()))
            img_h = max(1.0, float(self._after.height()))
            cur = min(self.width() / img_w, self.height() / img_h)
        factor = 1.2 if delta > 0 else 1 / 1.2
        self.set_zoom(max(0.1, min(8.0, cur * factor)))

    def _update_split(self, mouse_x: float) -> None:
        rect = self._image_rect()
        if rect.width() <= 0:
            return
        self._split = max(0.0, min(1.0, (mouse_x - rect.left()) / rect.width()))
        self.update()
