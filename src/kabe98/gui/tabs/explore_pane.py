"""Interactive SFW wallpaper explorer (Wallhaven & Konachan) with thumbnail grid before download."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from kabe98.core.config import AppConfig
from kabe98.core.search import SearchItem, SearchPage, SearchQuery
from kabe98.gui.theme import mono_font
from kabe98.gui.widgets.image_preview import ImagePreviewPanel
from kabe98.gui.widgets.thumb_delegate import BottomCheckThumbDelegate
from kabe98.gui.workers import (
    DirectDownloadWorker,
    PreviewImageWorker,
    SearchWorker,
    ThumbLoaderWorker,
)


class ExplorePane(QWidget):
    send_to_upscale = Signal(list)  # list[Path]
    wallpapers_changed = Signal()
    staging_added = Signal(list)  # list[Path]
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
        self._items: list[SearchItem] = []
        self._current_page = 1
        self._last_page = 1
        self._random_seed: str | None = None
        self._preview_item_id: str | None = None
        self._search_gen = 0
        self._retired_workers: list[object] = []

        self._search_worker: SearchWorker | None = None
        self._thumb_worker: ThumbLoaderWorker | None = None
        self._preview_worker: PreviewImageWorker | None = None
        self._dl_worker: DirectDownloadWorker | None = None

        self._build_ui()

    def _retire_worker(self, worker: object | None) -> None:
        """Keep a cancelled QThread alive until finished so Qt never aborts on GC."""
        if worker is None:
            return
        if hasattr(worker, "cancel"):
            worker.cancel()
        if hasattr(worker, "isRunning") and worker.isRunning():
            self._retired_workers.append(worker)
            worker.finished.connect(
                lambda w=worker: self._retired_workers.remove(w)
                if w in self._retired_workers
                else None
            )

    def shutdown(self) -> None:
        """Cancel and drain all background workers on application exit."""
        workers = [
            self._search_worker,
            self._thumb_worker,
            self._preview_worker,
            self._dl_worker,
            *list(self._retired_workers),
        ]
        for w in workers:
            if w is None:
                continue
            if hasattr(w, "cancel"):
                w.cancel()
        for w in workers:
            if w is not None and hasattr(w, "isRunning") and w.isRunning():
                w.wait(1500)

    def focus_search(self) -> None:
        self.query_edit.setFocus()
        self.query_edit.selectAll()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # Search bar + essential filters
        search_box = QGroupBox("Buscador global SFW (elige miniaturas antes de descargar)")
        sb_layout = QVBoxLayout(search_box)
        sb_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Fuente:"))
        self.source_combo = QComboBox()
        self.source_combo.addItem("Wallhaven (Todo)", "wallhaven")
        self.source_combo.addItem("Konachan (Anime SFW)", "konachan")
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        row1.addWidget(self.source_combo)

        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText(
            "Busca lo que sea: cyberpunk, mountain, forest, minimalist, anime, space, retro..."
        )
        self.query_edit.returnPressed.connect(lambda: self._run_search(page=1))
        row1.addWidget(self.query_edit, 1)

        self.search_btn = QPushButton("Buscar")
        self.search_btn.setProperty("primary", True)
        self.search_btn.clicked.connect(lambda: self._run_search(page=1))
        row1.addWidget(self.search_btn)
        sb_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Categoría:"))
        self.category_combo = QComboBox()
        self.category_combo.addItem("Todo", "all")
        self.category_combo.addItem("General (fotos, paisajes, arte)", "general")
        self.category_combo.addItem("Anime", "anime")
        self.category_combo.addItem("Personas", "people")
        row2.addWidget(self.category_combo)

        row2.addWidget(QLabel("Orden:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Populares", "toplist")
        self.sort_combo.addItem("Relevancia", "relevance")
        self.sort_combo.addItem("Más recientes", "date_added")
        self.sort_combo.addItem("Aleatorio", "random")
        row2.addWidget(self.sort_combo)

        row2.addWidget(QLabel("Resolución mín.:"))
        self.res_combo = QComboBox()
        self.res_combo.addItem("Cualquiera", "")
        self.res_combo.addItem("1080p (1920×1080)", "1920x1080")
        self.res_combo.addItem("1440p (2560×1440)", "2560x1440")
        self.res_combo.addItem("4K (3840×2160)", "3840x2160")
        row2.addWidget(self.res_combo)

        row2.addWidget(QLabel("Orientación:"))
        self.orient_combo = QComboBox()
        self.orient_combo.addItem("Horizontal", "landscape")
        self.orient_combo.addItem("Vertical", "portrait")
        self.orient_combo.addItem("Cualquiera", "any")
        row2.addWidget(self.orient_combo)

        row2.addStretch(1)
        sb_layout.addLayout(row2)
        root.addWidget(search_box)

        # Main splitter: thumbnail grid (left) + large preview & actions (right)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.results_list = QListWidget()
        self.results_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.results_list.setIconSize(QSize(160, 100))
        self.results_list.setGridSize(QSize(176, 160))
        self.results_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.results_list.setMovement(QListWidget.Movement.Static)
        self.results_list.setWordWrap(True)
        self.results_list.setSpacing(6)
        self.results_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.results_list.setFont(mono_font(8))
        self.results_list.setItemDelegate(BottomCheckThumbDelegate(self.results_list))
        self.results_list.currentItemChanged.connect(self._on_selection_changed)
        self.results_list.itemSelectionChanged.connect(self._sync_buttons)
        self.results_list.itemChanged.connect(lambda _item: self._sync_buttons())
        left_layout.addWidget(self.results_list, 1)

        # Pagination + quick check bar
        pager = QHBoxLayout()
        self.check_all_btn = QPushButton("Marcar todos")
        self.check_all_btn.setEnabled(False)
        self.check_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        pager.addWidget(self.check_all_btn)

        self.uncheck_all_btn = QPushButton("Desmarcar")
        self.uncheck_all_btn.setEnabled(False)
        self.uncheck_all_btn.clicked.connect(lambda: self._set_all_checked(False))
        pager.addWidget(self.uncheck_all_btn)

        self.prev_btn = QPushButton("← Anterior")
        self.prev_btn.setEnabled(False)
        self.prev_btn.clicked.connect(lambda: self._run_search(page=max(1, self._current_page - 1)))
        pager.addWidget(self.prev_btn)

        self.page_lbl = QLabel("Escribe un tema o pulsa Buscar para explorar populares.")
        self.page_lbl.setFont(mono_font(9))
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pager.addWidget(self.page_lbl, 1)

        self.next_btn = QPushButton("Siguiente →")
        self.next_btn.setEnabled(False)
        self.next_btn.clicked.connect(lambda: self._run_search(page=self._current_page + 1))
        pager.addWidget(self.next_btn)
        left_layout.addLayout(pager)

        splitter.addWidget(left_widget)

        # Right preview + two quick actions
        right_box = QGroupBox("Vista previa y acción rápida")
        r_layout = QVBoxLayout(right_box)

        self.preview_panel = ImagePreviewPanel(
            "Selecciona una miniatura para previsualizar",
            min_size=(300, 200),
        )
        r_layout.addWidget(self.preview_panel, 1)

        self.meta_lbl = QLabel("Sin selección.")
        self.meta_lbl.setFont(mono_font(9))
        self.meta_lbl.setWordWrap(True)
        r_layout.addWidget(self.meta_lbl)

        self.save_direct_btn = QPushButton("Guardar directo en ~/Pictures/Wallpapers")
        self.save_direct_btn.setProperty("primary", True)
        self.save_direct_btn.setEnabled(False)
        self.save_direct_btn.clicked.connect(lambda: self._download_selected("wallpapers"))
        r_layout.addWidget(self.save_direct_btn)

        self.upscale_btn = QPushButton("Descargar y Escalar (GPU) →")
        self.upscale_btn.setEnabled(False)
        self.upscale_btn.clicked.connect(lambda: self._download_selected("upscale"))
        r_layout.addWidget(self.upscale_btn)

        self.open_web_btn = QPushButton("Abrir página original ↗")
        self.open_web_btn.setEnabled(False)
        self.open_web_btn.clicked.connect(self._open_current_page)
        r_layout.addWidget(self.open_web_btn)

        self.dl_status_lbl = QLabel("")
        self.dl_status_lbl.setFont(mono_font(8))
        r_layout.addWidget(self.dl_status_lbl)

        splitter.addWidget(right_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

    def _meets_monitor(self, item: SearchItem) -> bool:
        mw, mh = self._monitor_size
        return item.width >= mw and item.height >= mh

    def _on_source_changed(self) -> None:
        is_wh = self.source_combo.currentData() == "wallhaven"
        self.category_combo.setEnabled(is_wh)

    def _build_query(self, page: int) -> SearchQuery:
        seed = self._random_seed if (page > 1 and self._random_seed) else ""
        return SearchQuery(
            source=str(self.source_combo.currentData()),
            query=self.query_edit.text().strip(),
            category=str(self.category_combo.currentData()),
            sorting=str(self.sort_combo.currentData()),
            min_resolution=str(self.res_combo.currentData()),
            orientation=str(self.orient_combo.currentData()),
            page=page,
            seed=seed,
        )

    def _run_search(self, page: int = 1) -> None:
        self._retire_worker(self._search_worker)
        self._retire_worker(self._thumb_worker)
        self._retire_worker(self._preview_worker)
        self._thumb_worker = None
        self._preview_worker = None

        if page <= 1:
            self._random_seed = None

        self._search_gen += 1
        gen = self._search_gen
        query = self._build_query(page)
        self.search_btn.setEnabled(False)
        self.prev_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        self.page_lbl.setText(f"Buscando en {query.source} (página {page})...")

        self._search_worker = SearchWorker(query, gen)
        self._search_worker.results_ready.connect(self._on_search_results)
        self._search_worker.failed.connect(self._on_search_failed)
        self._search_worker.start()

    def _on_search_results(self, gen: int, result: SearchPage) -> None:
        if gen != self._search_gen:
            return
        self.search_btn.setEnabled(True)
        self._items = result.items
        self._current_page = result.page
        self._last_page = result.last_page
        if result.seed:
            self._random_seed = result.seed

        self.results_list.blockSignals(True)
        self.results_list.clear()
        for idx, item in enumerate(self._items):
            badge = " ✓≥mon" if self._meets_monitor(item) else ""
            label = f"{item.width}×{item.height}{badge}\n({item.aspect_label})"
            lw_item = QListWidgetItem(label)
            lw_item.setFlags(lw_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            lw_item.setCheckState(Qt.CheckState.Unchecked)
            lw_item.setData(Qt.ItemDataRole.UserRole, idx)
            lw_item.setToolTip(f"{item.filename_stem}{item.ext} — {item.size_human}")
            self.results_list.addItem(lw_item)
        self.results_list.blockSignals(False)
        self.results_list.scrollToTop()
        self._preview_item_id = None
        self.preview_panel.set_placeholder("Selecciona una miniatura para previsualizar")
        self.meta_lbl.setText("Sin selección.")

        self.prev_btn.setEnabled(self._current_page > 1)
        self.next_btn.setEnabled(self._current_page < self._last_page)
        self.page_lbl.setText(
            f"Página {self._current_page} / {self._last_page} — {len(self._items)} resultado(s)"
        )
        self._sync_buttons()

        if self._items:
            self._thumb_worker = ThumbLoaderWorker(
                self._items, self._config.thumbs_dir, gen
            )
            self._thumb_worker.thumb_ready.connect(self._on_thumb_ready)
            self._thumb_worker.start()

    def _on_search_failed(self, gen: int, err: str) -> None:
        if gen != self._search_gen:
            return
        self.search_btn.setEnabled(True)
        self.page_lbl.setText("Error en la búsqueda.")
        QMessageBox.warning(self, "Error de búsqueda", err)

    def _on_thumb_ready(self, gen: int, idx: int, data: bytes) -> None:
        if gen != self._search_gen or idx < 0 or idx >= self.results_list.count():
            return
        pix = QPixmap()
        if not pix.loadFromData(data):
            return
        scaled = pix.scaled(
            QSize(160, 100),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        item = self.results_list.item(idx)
        if item is not None:
            item.setIcon(QIcon(scaled))

    def _on_selection_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._sync_buttons()
            return
        idx = int(current.data(Qt.ItemDataRole.UserRole))
        if idx < 0 or idx >= len(self._items):
            return
        item = self._items[idx]
        self._preview_item_id = item.item_id
        mw, mh = self._monitor_size
        monitor_note = (
            f"✓ ≥ monitor ({mw}×{mh} — listo para guardar directo)"
            if self._meets_monitor(item)
            else f"↓ < monitor ({mw}×{mh} — recomendado escalar en GPU)"
        )
        self.meta_lbl.setText(
            f"Fuente: {item.source} | ID: {item.item_id}\n"
            f"Resolución: {item.width}×{item.height} ({item.aspect_label}) | {item.size_human}\n"
            f"{monitor_note}"
        )
        self.preview_panel.set_placeholder("Cargando vista previa...")

        self._retire_worker(self._preview_worker)
        self._preview_worker = PreviewImageWorker(item, self._config.thumbs_dir)
        self._preview_worker.preview_ready.connect(self._on_preview_ready)
        self._preview_worker.preview_failed.connect(self._on_preview_failed)
        self._preview_worker.start()
        self._sync_buttons()

    def _on_preview_ready(self, item_id: str, data: bytes) -> None:
        if item_id != self._preview_item_id:
            return
        self.preview_panel.load_bytes(data)

    def _on_preview_failed(self, item_id: str, _err: str) -> None:
        if item_id != self._preview_item_id:
            return
        self.preview_panel.set_placeholder("No se pudo cargar la vista previa.")

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.results_list.blockSignals(True)
        for row in range(self.results_list.count()):
            it = self.results_list.item(row)
            if it is not None:
                it.setCheckState(state)
        self.results_list.blockSignals(False)
        self._sync_buttons()

    def _checked_list_items(self) -> list[QListWidgetItem]:
        out: list[QListWidgetItem] = []
        for row in range(self.results_list.count()):
            it = self.results_list.item(row)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                out.append(it)
        return out

    def _selected_search_items(self) -> list[SearchItem]:
        checked = self._checked_list_items()
        source_items = checked if checked else self.results_list.selectedItems()
        out: list[SearchItem] = []
        for lw_item in source_items:
            idx = int(lw_item.data(Qt.ItemDataRole.UserRole))
            if 0 <= idx < len(self._items):
                out.append(self._items[idx])
        return out

    def _open_current_page(self) -> None:
        cur = self.results_list.currentItem()
        if cur is None:
            return
        idx = int(cur.data(Qt.ItemDataRole.UserRole))
        if 0 <= idx < len(self._items) and self._items[idx].page_url:
            QDesktopServices.openUrl(QUrl(self._items[idx].page_url))

    def _sync_buttons(self) -> None:
        busy = bool(self._dl_worker and self._dl_worker.isRunning())
        has_results = self.results_list.count() > 0
        checked = self._checked_list_items()
        n = len(checked) if checked else len(self.results_list.selectedItems())
        self.check_all_btn.setEnabled(has_results)
        self.uncheck_all_btn.setEnabled(bool(checked))
        self.save_direct_btn.setEnabled((not busy) and n > 0)
        self.upscale_btn.setEnabled((not busy) and n > 0)
        cur = self.results_list.currentItem()
        has_url = False
        if cur is not None:
            idx = int(cur.data(Qt.ItemDataRole.UserRole))
            has_url = 0 <= idx < len(self._items) and bool(self._items[idx].page_url)
        self.open_web_btn.setEnabled(has_url)
        if n > 1:
            self.save_direct_btn.setText(f"Guardar {n} fondos directo en ~/Pictures/Wallpapers")
            self.upscale_btn.setText(f"Descargar {n} fondos y Escalar (GPU) →")
        else:
            self.save_direct_btn.setText("Guardar directo en ~/Pictures/Wallpapers")
            self.upscale_btn.setText("Descargar y Escalar (GPU) →")

    def _download_selected(self, mode: str) -> None:
        selected = self._selected_search_items()
        if not selected or (self._dl_worker and self._dl_worker.isRunning()):
            return
        dest_dir = (
            self._config.wallpapers_dir
            if mode == "wallpapers"
            else self._config.staging_dir
        )
        self.save_direct_btn.setEnabled(False)
        self.upscale_btn.setEnabled(False)
        self.dl_status_lbl.setText(f"Descargando {len(selected)} archivo(s)...")

        self._dl_worker = DirectDownloadWorker(selected, dest_dir, mode)
        self._dl_worker.item_progress.connect(
            lambda cur, tot, name: self.dl_status_lbl.setText(f"[{cur}/{tot}] Bajando {name}...")
        )
        self._dl_worker.finished_downloads.connect(self._on_downloads_finished)
        self._dl_worker.failed.connect(self._on_downloads_failed)
        self._dl_worker.start()

    def _on_downloads_finished(self, paths: list[Path], mode: str) -> None:
        self._sync_buttons()
        if mode == "wallpapers":
            msg = f"Guardado(s) {len(paths)} fondo(s) en ~/Pictures/Wallpapers."
            self.dl_status_lbl.setText(msg)
            self.status_message.emit(msg)
            self.wallpapers_changed.emit()
        else:
            msg = f"{len(paths)} fondo(s) enviado(s) al escalador GPU."
            self.dl_status_lbl.setText(msg)
            self.status_message.emit(msg)
            self.staging_added.emit(paths)
            self.send_to_upscale.emit(paths)

    def _on_downloads_failed(self, err: str) -> None:
        self._sync_buttons()
        self.dl_status_lbl.setText("Error al descargar.")
        QMessageBox.critical(self, "Error de descarga", err)
