"""Icono junto al reloj: menú, avisos y errores."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from . import __version__, icons
from .controller_part import ControllerPart

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

log = logging.getLogger(__name__)

NOTICE_BOX_MS = 15000  # sin bandeja del sistema, el aviso de error se cierra solo


class TrayIcon(ControllerPart):
    def __init__(self, ctrl: "Controller", wanted: bool):
        super().__init__(ctrl)
        self.tray: QSystemTrayIcon | None = None
        self._tray_wanted = wanted
        self._message_is_capture = False  # el último aviso es de una captura (clic: abre la carpeta)

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(icons.app_icon(), self)
        tray.setToolTip(f"Pizarra Virtual {__version__}")
        menu = QMenu()
        self._tray_draw = QAction("Modo dibujo\tCtrl+Alt+D", menu, checkable=True)
        self._tray_draw.triggered.connect(lambda c: self.ctrl.set_drawing(c))
        self._tray_visible = QAction("Mostrar pizarra\tCtrl+Alt+H", menu, checkable=True)
        self._tray_visible.triggered.connect(lambda _c: self.ctrl.toggle_visible())
        self._tray_spot = QAction("Foco\tCtrl+Alt+F", menu, checkable=True)
        self._tray_spot.triggered.connect(lambda _c: self.ctrl.toggle_spotlight())
        self._tray_spot_rect = QAction("Foco rectangular\tShift+F", menu, checkable=True)
        self._tray_spot_rect.triggered.connect(lambda on: self.ctrl.set_spotlight_shape("rect" if on else "circle"))
        self._tray_highlight = QAction("Resaltar cursor y clics\tCtrl+Alt+M", menu, checkable=True)
        self._tray_highlight.triggered.connect(lambda _c: self.ctrl.toggle_highlight())
        self._tray_keys = QAction("Mostrar teclas pulsadas\tCtrl+Alt+K", menu, checkable=True)
        self._tray_keys.triggered.connect(lambda _c: self.ctrl.toggle_show_keys())
        self._tray_touch = QAction("Modo táctil (botones grandes)", menu, checkable=True)
        self._tray_touch.triggered.connect(lambda c: self.ctrl.set_touch_mode(c))
        self._tray_basic = QAction("Barra básica (menos opciones)", menu, checkable=True)
        self._tray_basic.triggered.connect(lambda c: self.ctrl.set_basic_toolbar(c))
        for act in (self._tray_draw, self._tray_visible, self._tray_spot, self._tray_spot_rect, self._tray_highlight,
                    self._tray_keys, self._tray_touch, self._tray_basic):
            menu.addAction(act)
        zoom_act = QAction("Zoom de pantalla\tCtrl+Alt+Z", menu)
        zoom_act.triggered.connect(self.ctrl.toggle_zoom)
        menu.addAction(zoom_act)
        menu.addSeparator()
        cap_menu = self.ctrl.build_capture_menu(menu, icon_color="#444444")
        cap_menu.setTitle("Captura de pantalla")
        cap_menu.setIcon(icons.icon("camera", "#444444"))
        menu.addMenu(cap_menu)
        file_menu = self.ctrl.build_file_menu(menu, icon_color="#444444")
        file_menu.setTitle("Sesión y PDF")
        menu.addMenu(file_menu)
        clear = QAction("Borrar todo", menu)
        clear.triggered.connect(self.ctrl.clear_all)
        menu.addAction(clear)
        menu.addSeparator()
        help_act = QAction("Ayuda y atajos…", menu)
        help_act.triggered.connect(self.ctrl.show_help)
        menu.addAction(help_act)
        manual_act = QAction("Manual de usuario", menu)
        manual_act.triggered.connect(self.ctrl.open_manual)
        menu.addAction(manual_act)
        quit_act = QAction("Salir", menu)
        quit_act.triggered.connect(self.ctrl.quit)
        menu.addAction(quit_act)
        tray.setContextMenu(menu)
        self._tray_menu = menu
        tray.activated.connect(self._on_tray_activated)
        tray.messageClicked.connect(self._on_message_clicked)
        return tray

    def _update_tray(self) -> None:
        if self.tray is None:
            return
        self._tray_draw.setChecked(self.ctrl.drawing and self.ctrl.visible)
        self._tray_visible.setChecked(self.ctrl.visible)
        self._tray_spot.setChecked(self.ctrl.spotlight)
        self._tray_spot_rect.setChecked(self.ctrl.spotlight_shape == "rect")
        self._tray_highlight.setChecked(self.ctrl.highlight)
        self._tray_keys.setChecked(self.ctrl.show_keys)
        self._tray_touch.setChecked(self.ctrl.touch_mode)
        self._tray_basic.setChecked(self.ctrl.basic_toolbar)

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.ctrl.toggle_drawing()

    def _on_message_clicked(self) -> None:
        if self._message_is_capture and self.ctrl.last_capture:  # (solo el aviso de una captura)
            self.ctrl.open_captures_folder()

    def notify(self, title: str, message: str, error: bool = False, capture: bool = False) -> None:
        """Aviso en un globo junto al reloj. ``capture``: al hacer clic se abre la carpeta."""
        self._message_is_capture = capture
        if self.tray is not None and self.tray.isVisible():
            icon = QSystemTrayIcon.MessageIcon.Critical if error else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(title, message, icon, 4000)
            return
        log.info("%s: %s", title, message)
        if error and self._tray_wanted and not self.ctrl._shutting_down:
            # Sin bandeja del sistema los errores no se pueden perder en el registro: cuadro que
            # no bloquea, siempre encima, y que se cierra solo
            box = QMessageBox(QMessageBox.Icon.Warning, title, message, QMessageBox.StandardButton.Ok,
                              self.ctrl.toolbar)
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.setModal(False)
            box.show()
            QTimer.singleShot(NOTICE_BOX_MS, box.close)
