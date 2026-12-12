"""Main Neo-Win98 window coordinating all 4 tabs, shortcuts, clean shutdown, and GPU telemetry."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
)

from kabe98 import __codename__, __version__
from kabe98.core.config import AppConfig
from kabe98.core.search import close_http_client
from kabe98.core.upscaler import UpscaleEngine, UpscaleResult, query_gpu_status
from kabe98.gui.tabs.compare_tab import CompareTab
from kabe98.gui.tabs.download_tab import DownloadTab
from kabe98.gui.tabs.library_tab import LibraryTab
from kabe98.gui.tabs.upscale_tab import UpscaleTab
from kabe98.gui.theme import apply_neo_win98_theme, mono_font


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self._config = config
        self._engine = UpscaleEngine(use_fp16=config.use_fp16)
        self._monitor_size = self._detect_monitor_size()

        self.setWindowTitle(
            f'kabe98 — Neo-Win98 Wallpaper Studio v{__version__} "{__codename__}"'
        )
        self.resize(1240, 780)

        self._build_menu()
        self._build_tabs()
        self._build_status_bar()
        self._build_shortcuts()

    @staticmethod
    def _detect_monitor_size() -> tuple[int, int]:
        screen = QGuiApplication.primaryScreen()
        if screen:
            geom = screen.size()
            dpr = max(1.0, float(screen.devicePixelRatio()))
            w = round(geom.width() * dpr)
            h = round(geom.height() * dpr)
            if w > 0 and h > 0:
                return (w, h)
        return (1920, 1080)

    def _build_menu(self) -> None:
        mb = self.menuBar()

        file_menu = mb.addMenu("&Archivo")
        open_wall = QAction("Abrir ~/Pictures/Wallpapers", self)
        open_wall.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.wallpapers_dir)))
        )
        file_menu.addAction(open_wall)

        open_models = QAction("Abrir carpeta de modelos GPU", self)
        open_models.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._config.models_dir)))
        )
        file_menu.addAction(open_models)
        file_menu.addSeparator()

        quit_act = QAction("Salir", self)
        quit_act.triggered.connect(self.close)
        file_menu.addAction(quit_act)

        view_menu = mb.addMenu("&Tema Neo-Win98")
        for label, mode in (
            ("Seguir a KDE Plasma (Auto)", "auto"),
            ("Win98Classic (Light)", "light"),
            ("Win98Dark (Dark)", "dark"),
        ):
            act = QAction(label, self)
            act.triggered.connect(lambda _c=False, m=mode: self._switch_theme(m))
            view_menu.addAction(act)

        help_menu = mb.addMenu("A&yuda")
        about_act = QAction("Acerca de kabe98", self)
        about_act.triggered.connect(self._show_about)
        help_menu.addAction(about_act)

    def _build_tabs(self) -> None:
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.download_tab = DownloadTab(self._config, self._monitor_size)
        self.upscale_tab = UpscaleTab(self._config, self._engine, self._monitor_size)
        self.compare_tab = CompareTab(self._config)
        self.library_tab = LibraryTab(self._config)

        self.tabs.addTab(self.download_tab, "1. Explorar / Descargar")
        self.tabs.addTab(self.upscale_tab, "2. Escalar (GPU)")
        self.tabs.addTab(self.compare_tab, "3. Comparar / Aprobar")
        self.tabs.addTab(self.library_tab, "4. Colección")

        # Cross-tab workflow wiring
        self.download_tab.send_to_upscale.connect(self._route_to_upscale)
        self.download_tab.wallpapers_changed.connect(self.library_tab.refresh)
        self.download_tab.status_message.connect(self._show_status_message)

        self.upscale_tab.result_ready.connect(self._on_upscale_ready)
        self.upscale_tab.gpu_activity_changed.connect(self._refresh_gpu_status)
        self.upscale_tab.status_message.connect(self._show_status_message)
        self.upscale_tab.open_compare_requested.connect(
            lambda: self.tabs.setCurrentWidget(self.compare_tab)
        )

        self.compare_tab.wallpaper_approved.connect(self.library_tab.refresh)
        self.compare_tab.staging_item_consumed.connect(self.download_tab.remove_path)
        self.compare_tab.reupscale_requested.connect(
            lambda paths: self._route_to_upscale(paths, reset_done=True)
        )
        self.compare_tab.status_message.connect(self._show_status_message)

        self.library_tab.send_to_upscale.connect(self._route_to_upscale)
        self.library_tab.count_changed.connect(self._on_wallpapers_count)
        self.library_tab.status_message.connect(self._show_status_message)

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        self.gpu_lbl = QLabel("GPU: detectando...")
        self.gpu_lbl.setFont(mono_font(9))
        self.monitor_lbl = QLabel(
            f" Monitor: {self._monitor_size[0]}×{self._monitor_size[1]} "
        )
        self.monitor_lbl.setFont(mono_font(9))
        self.count_lbl = QLabel(" Wallpapers: 0 ")
        self.count_lbl.setFont(mono_font(9))

        sb.addWidget(self.gpu_lbl, 1)
        sb.addPermanentWidget(self.monitor_lbl)
        sb.addPermanentWidget(self.count_lbl)
        self._refresh_gpu_status()

    def _build_shortcuts(self) -> None:
        for idx in range(4):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx + 1}"), self)
            sc.activated.connect(lambda i=idx: self.tabs.setCurrentIndex(i))

        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self._shortcut_focus_search)
        QShortcut(QKeySequence("Delete"), self).activated.connect(self._shortcut_delete)
        QShortcut(QKeySequence("Return"), self).activated.connect(self._shortcut_enter)
        QShortcut(QKeySequence("Enter"), self).activated.connect(self._shortcut_enter)

        for key, zoom in (("0", 0.0), ("1", 1.0), ("2", 2.0)):
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(lambda z=zoom: self._shortcut_compare_zoom(z))

    def _is_text_input_focused(self) -> bool:
        w = QApplication.focusWidget()
        return isinstance(w, (QLineEdit, QPlainTextEdit))

    def _shortcut_focus_search(self) -> None:
        cur = self.tabs.currentWidget()
        if cur is self.download_tab:
            self.download_tab.focus_search()
        elif cur is self.library_tab:
            self.library_tab.focus_search()

    def _shortcut_delete(self) -> None:
        if self._is_text_input_focused():
            return
        cur = self.tabs.currentWidget()
        if cur is self.download_tab:
            self.download_tab.handle_delete_key()
        elif cur is self.upscale_tab:
            self.upscale_tab.remove_selected_rows()
        elif cur is self.compare_tab:
            self.compare_tab.discard_current()
        elif cur is self.library_tab:
            self.library_tab.trash_selected()

    def _shortcut_enter(self) -> None:
        if self._is_text_input_focused():
            return
        if self.tabs.currentWidget() is self.compare_tab:
            self.compare_tab.approve_current(apply_plasma=False)

    def _shortcut_compare_zoom(self, zoom: float) -> None:
        if self._is_text_input_focused():
            return
        if self.tabs.currentWidget() is self.compare_tab:
            self.compare_tab.set_zoom(zoom)

    def _show_status_message(self, msg: str) -> None:
        self.statusBar().showMessage(msg, 4000)

    def _refresh_gpu_status(self) -> None:
        st = query_gpu_status(allow_init=False)
        if not st.initialized:
            self.gpu_lbl.setText(" GPU: En espera (0 MiB VRAM — carga CUDA al escalar) ")
        elif st.available:
            self.gpu_lbl.setText(
                f" GPU: {st.name} (CUDA {st.cuda_version}) | VRAM: {st.used_vram_mb}/{st.total_vram_mb} MiB "
            )
        else:
            self.gpu_lbl.setText(f" {st.name} ")

    def _route_to_upscale(self, paths: list[Path], *, reset_done: bool = False) -> None:
        self.upscale_tab.add_paths(paths, reset_done=reset_done)
        self.tabs.setCurrentWidget(self.upscale_tab)

    def _on_upscale_ready(self, res: UpscaleResult) -> None:
        self.compare_tab.add_result(res)
        self._refresh_gpu_status()

    def _on_wallpapers_count(self, count: int) -> None:
        self.count_lbl.setText(f" Wallpapers: {count} ")

    def _switch_theme(self, mode: str) -> None:
        self._config.theme_mode = mode
        self._config.save()
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_neo_win98_theme(app, mode=mode)

    def _show_about(self) -> None:
        st = query_gpu_status(allow_init=False)
        QMessageBox.about(
            self,
            "Acerca de kabe98",
            f'<b>kabe98 v{__version__} "{__codename__}"</b><br>'
            "Buscador SFW (Wallhaven, Konachan, archive.org / gallery-dl) y Upscaling GPU para cualquier fondo de pantalla.<br><br>"
            f"<b>Estética:</b> Neo-Win98 (Win98Classic / Win98Dark)<br>"
            f"<b>GPU:</b> {st.name}<br>"
            f"<b>Destino:</b> {self._config.wallpapers_dir}<br>"
            "<b>Atajos:</b> Ctrl+1..4 pestañas · Ctrl+F buscar · Supr descartar · 0/1/2 zoom",
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        pending = self.compare_tab.pending_count()
        if pending > 0:
            reply = QMessageBox.question(
                self,
                "Salir de kabe98",
                f"Hay {pending} imagen(es) escalada(s) pendiente(s) en el Comparador.\n"
                "Si sales ahora se descartarán los temporales sin aprobar.\n\n"
                "¿Salir de todos modos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.download_tab.shutdown()
        self.upscale_tab.shutdown()
        self.library_tab.shutdown()
        self._engine.unload()
        close_http_client()
        super().closeEvent(event)
