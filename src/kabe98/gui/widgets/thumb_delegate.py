"""Custom Neo-Win98 thumbnail delegate placing the checkbox cleanly below each item's title."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionViewItem,
)


class BottomCheckThumbDelegate(QStyledItemDelegate):
    """Draws [Thumbnail] -> [Title] -> [Centered Checkbox] inside IconMode QListWidget."""

    _CHECK_BOX_SIZE = 16
    _CHECK_AREA_H = 24
    _TEXT_H = 28
    _PAD = 4

    def _checkbox_rect(self, item_rect: QRect) -> QRect:
        sz = self._CHECK_BOX_SIZE
        x = item_rect.left() + (item_rect.width() - sz) // 2
        y = item_rect.bottom() - self._CHECK_AREA_H + (self._CHECK_AREA_H - sz) // 2
        return QRect(x, y, sz, sz)

    def _checkbox_hit_rect(self, item_rect: QRect) -> QRect:
        # Generous click target around the bottom checkbox
        return self._checkbox_rect(item_rect).adjusted(-8, -4, 8, 4)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()

        rect = opt.rect
        is_selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        check_state = index.data(Qt.ItemDataRole.CheckStateRole)
        is_checked = check_state == Qt.CheckState.Checked

        painter.save()

        # Background highlight (selection or checked accent)
        if is_selected:
            painter.fillRect(rect.adjusted(1, 1, -1, -1), opt.palette.highlight())
        elif is_checked:
            bg = opt.palette.color(QPalette.ColorRole.Highlight)
            bg.setAlpha(45)
            painter.fillRect(rect.adjusted(1, 1, -1, -1), bg)

        if is_checked:
            painter.setPen(opt.palette.color(QPalette.ColorRole.Highlight))
            painter.drawRect(rect.adjusted(1, 1, -2, -2))

        # 1. Thumbnail centered at top
        icon: QIcon = opt.icon
        icon_w = opt.decorationSize.width() if opt.decorationSize.isValid() else 160
        icon_h = opt.decorationSize.height() if opt.decorationSize.isValid() else 100
        thumb_rect = QRect(
            rect.left() + (rect.width() - icon_w) // 2,
            rect.top() + self._PAD,
            icon_w,
            icon_h,
        )
        if not icon.isNull():
            pix = icon.pixmap(QSize(icon_w, icon_h))
            px = thumb_rect.left() + (thumb_rect.width() - pix.width()) // 2
            py = thumb_rect.top() + (thumb_rect.height() - pix.height()) // 2
            painter.drawPixmap(px, py, pix)

        # 2. Title centered below thumbnail
        text_rect = QRect(
            rect.left() + self._PAD,
            thumb_rect.bottom() + 3,
            rect.width() - 2 * self._PAD,
            self._TEXT_H,
        )
        text_color = (
            opt.palette.highlightedText().color()
            if is_selected
            else opt.palette.text().color()
        )
        painter.setPen(text_color)
        painter.setFont(opt.font)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
            opt.text,
        )

        # 3. Native checkbox centered below title
        if check_state is not None:
            cb_opt = QStyleOptionButton()
            cb_opt.rect = self._checkbox_rect(rect)
            cb_opt.state = QStyle.StateFlag.State_Enabled
            if is_checked:
                cb_opt.state |= QStyle.StateFlag.State_On
            else:
                cb_opt.state |= QStyle.StateFlag.State_Off
            style.drawPrimitive(
                QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                cb_opt,
                painter,
                widget,
            )

        painter.restore()

    def editorEvent(  # noqa: N802
        self,
        event: QEvent,
        model,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        flags = model.flags(index)
        if not (flags & Qt.ItemFlag.ItemIsUserCheckable):
            return False

        if event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton:
                pos = event.position().toPoint()
                if self._checkbox_hit_rect(option.rect).contains(pos):
                    cur = index.data(Qt.ItemDataRole.CheckStateRole)
                    nxt = (
                        Qt.CheckState.Unchecked
                        if cur == Qt.CheckState.Checked
                        else Qt.CheckState.Checked
                    )
                    return bool(model.setData(index, nxt, Qt.ItemDataRole.CheckStateRole))
            return False

        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            cur = index.data(Qt.ItemDataRole.CheckStateRole)
            nxt = (
                Qt.CheckState.Unchecked
                if cur == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )
            return bool(model.setData(index, nxt, Qt.ItemDataRole.CheckStateRole))

        return False
