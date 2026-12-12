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
    _CHECK_AREA_H = 22
    _TEXT_H = 34
    _GAP = 4
    _PAD = 4

    def _icon_size(self, option: QStyleOptionViewItem) -> tuple[int, int]:
        w = option.decorationSize.width() if option.decorationSize.isValid() else 160
        h = option.decorationSize.height() if option.decorationSize.isValid() else 100
        return w, h

    def sizeHint(  # noqa: N802
        self,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> QSize:
        _ = index
        icon_w, icon_h = self._icon_size(option)
        total_w = icon_w + 2 * self._PAD + 8
        total_h = (
            self._PAD
            + icon_h
            + self._GAP
            + self._TEXT_H
            + self._GAP
            + self._CHECK_AREA_H
            + self._PAD
        )
        return QSize(total_w, total_h)

    def _layout_rects(
        self,
        item_rect: QRect,
        icon_w: int,
        icon_h: int,
    ) -> tuple[QRect, QRect, QRect]:
        thumb_rect = QRect(
            item_rect.left() + (item_rect.width() - icon_w) // 2,
            item_rect.top() + self._PAD,
            icon_w,
            icon_h,
        )
        text_rect = QRect(
            item_rect.left() + self._PAD,
            thumb_rect.bottom() + self._GAP,
            item_rect.width() - 2 * self._PAD,
            self._TEXT_H,
        )
        sz = self._CHECK_BOX_SIZE
        cb_x = item_rect.left() + (item_rect.width() - sz) // 2
        cb_y = text_rect.bottom() + self._GAP + (self._CHECK_AREA_H - sz) // 2
        cb_rect = QRect(cb_x, cb_y, sz, sz)
        return thumb_rect, text_rect, cb_rect

    def _checkbox_rect(self, item_rect: QRect, option: QStyleOptionViewItem | None = None) -> QRect:
        icon_w, icon_h = self._icon_size(option) if option is not None else (160, 100)
        _thumb, _text, cb_rect = self._layout_rects(item_rect, icon_w, icon_h)
        return cb_rect

    def _checkbox_hit_rect(self, item_rect: QRect, option: QStyleOptionViewItem) -> QRect:
        # Generous click target around the bottom checkbox
        return self._checkbox_rect(item_rect, option).adjusted(-10, -4, 10, 6)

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
        icon_w, icon_h = self._icon_size(opt)
        thumb_rect, text_rect, cb_rect = self._layout_rects(rect, icon_w, icon_h)
        is_selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        check_state = index.data(Qt.ItemDataRole.CheckStateRole)
        is_checked = check_state in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)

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
        if not icon.isNull():
            pix = icon.pixmap(QSize(icon_w, icon_h))
            px = thumb_rect.left() + (thumb_rect.width() - pix.width()) // 2
            py = thumb_rect.top() + (thumb_rect.height() - pix.height()) // 2
            painter.drawPixmap(px, py, pix)

        # 2. Title centered below thumbnail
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

        # 3. Native checkbox strictly below title
        if check_state is not None:
            cb_opt = QStyleOptionButton()
            cb_opt.rect = cb_rect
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
                if self._checkbox_hit_rect(option.rect, option).contains(pos):
                    cur = index.data(Qt.ItemDataRole.CheckStateRole)
                    is_checked = cur in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
                    nxt = Qt.CheckState.Unchecked if is_checked else Qt.CheckState.Checked
                    return bool(model.setData(index, nxt, Qt.ItemDataRole.CheckStateRole))
            return False

        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            cur = index.data(Qt.ItemDataRole.CheckStateRole)
            is_checked = cur in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
            nxt = Qt.CheckState.Unchecked if is_checked else Qt.CheckState.Checked
            return bool(model.setData(index, nxt, Qt.ItemDataRole.CheckStateRole))

        return False
