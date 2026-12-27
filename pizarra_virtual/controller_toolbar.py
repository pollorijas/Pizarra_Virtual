"""La barra vista desde el controlador: modo táctil, básica o avanzada, rehacerla y mantenerla encima."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog

from . import winutil
from .controller_part import ControllerPart
from .toolbar import Toolbar

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

TOUCH_SCALE = 1.45  # tamaño de los botones y zonas de agarre en el modo táctil
BASIC_TOOLBAR_BELOW = 900  # px: en pantallas más bajas la barra empieza en su versión básica


class ToolbarHost(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        # Modo táctil: barra con botones grandes. Por defecto, activo si hay pantalla táctil.
        self._touch_chosen = self._basic_chosen = False  # el usuario eligió el modo (si no, se detecta)
        self.touch_mode = winutil.has_touch_screen()
        # Barra básica (lo más usado). Por defecto, en pantallas bajas (p. ej. notebooks de 1366x768),
        # donde la barra completa no cabe en una columna.
        self.basic_toolbar = self._short_screen()
        self.toolbar_scale: float | None = None  # tamaño reducido de la barra en pantallas muy bajas
        self.toolbar_fitted_height = 0
        self._rebuilding = self._refit = False
        self._touch_hint = False  # recién activado el modo táctil: avisar si los botones no caben grandes
        self._rebuild_pending = False

    def _ensure_toolbar_active(self) -> None:
        """Tras ocultar la barra (captura, zoom, recorte) Windows puede dar el foco a otra
        aplicación y negar que se recupere: Esc y lo que se escribe irían a esa otra ventana."""
        if not self.ctrl._shutting_down and self.ctrl.toolbar.isVisible() and self.ctrl.drawing:
            winutil.bring_to_foreground(int(self.ctrl.toolbar.winId()))

    def _keep_toolbar_on_top(self) -> None:
        if not self.ctrl._shutting_down and self.ctrl.toolbar.isVisible():
            self.ctrl.toolbar.raise_()
        if not self.ctrl._shutting_down and self.ctrl.timer_visible:
            self.ctrl.timer_window.raise_()

    @property
    def touch_scale(self) -> float:
        return TOUCH_SCALE if self.touch_mode else 1.0

    def set_touch_mode(self, on: bool) -> None:
        """Modo táctil: barra con botones, letras y menús más grandes, y zonas de agarre más anchas.

        Los gestos (dos dedos: deshacer, tres: rehacer, pellizcar con zoom) funcionan siempre.
        La barra se reconstruye a su nuevo tamaño (después de terminar el clic que lo pidió).
        """
        on = bool(on)
        if on == self.touch_mode:
            return
        self.touch_mode = on
        self._touch_hint = on
        self.toolbar_scale = None
        self._touch_chosen = True
        self.ctrl.settings.setValue("touch_mode", "true" if on else "false")
        self._schedule_toolbar_rebuild()
        self.ctrl._changed(cursor=True, repaint=True)

    def toggle_touch_mode(self) -> None:
        self.set_touch_mode(not self.touch_mode)

    @staticmethod
    def _short_screen() -> bool:
        screen = QGuiApplication.primaryScreen()
        return screen is not None and screen.availableGeometry().height() < BASIC_TOOLBAR_BELOW

    def set_basic_toolbar(self, on: bool) -> None:
        """Barra básica (solo lo más usado, más pequeña) o avanzada (todas las opciones)."""
        on = bool(on)
        if on == self.basic_toolbar:
            return
        self.basic_toolbar = on
        self.toolbar_scale = None
        self._basic_chosen = True
        self.ctrl.settings.setValue("basic_toolbar", "true" if on else "false")
        self._schedule_toolbar_rebuild()
        self.ctrl._changed()

    def toggle_basic_toolbar(self) -> None:
        self.set_basic_toolbar(not self.basic_toolbar)

    def fit_toolbar(self, scale: float, height: int) -> None:
        """La barra pide otro tamaño de botones para caber en una pantalla de ``height`` px útiles."""
        self.toolbar_scale = scale
        self.toolbar_fitted_height = height
        if self._rebuilding:
            self._refit = True  # (_rebuild_toolbar la vuelve a hacer antes de mostrarla)
        else:
            self._schedule_toolbar_rebuild()

    def _schedule_toolbar_rebuild(self) -> None:
        """Reconstruye la barra después de terminar el clic que lo pidió (una sola vez aunque se
        pida varias veces seguidas)."""
        if not self._rebuild_pending:
            self._rebuild_pending = True
            QTimer.singleShot(0, self._rebuild_toolbar)

    def _rebuild_toolbar(self) -> None:
        self._rebuild_pending = False
        if self.ctrl._shutting_down:
            return
        if (QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton
                or any(d.isVisible() for d in self.ctrl.toolbar.findChildren(QDialog))):
            # Se está arrastrando la barra (cambiarla cortaría el arrastre) o tiene un cuadro abierto
            # (p. ej. la pregunta de recuperación), que desaparecería con ella
            self._rebuild_pending = True
            QTimer.singleShot(150, self._rebuild_toolbar)
            return
        visible = self.ctrl.toolbar.isVisible()
        self._rebuilding = True
        try:
            # Se rehace hasta que quepa sin mostrarla entre medias (no parpadea). Las letras no se
            # reducen igual que los botones, así que suelen hacer falta dos o tres intentos.
            for _ in range(6):
                self._refit = False
                self._replace_toolbar()
                if not self._refit:
                    break
        finally:
            self._rebuilding = False
        if visible:
            self.ctrl.toolbar.show()
            self._raise_toolbar(activate=self.ctrl.drawing)
        self.ctrl._changed()
        hint, self._touch_hint = self._touch_hint, False
        if hint and not self.basic_toolbar and self.ctrl.toolbar.k < self.touch_scale * 0.85:
            self.ctrl.notify("Modo táctil", "En esta pantalla la barra avanzada no cabe con botones grandes.\n"
                                       "Con la barra básica (botón de los deslizadores) sí caben.")

    def _replace_toolbar(self) -> None:
        """Cambia la barra por otra nueva (oculta) con los ajustes actuales, en el mismo sitio."""
        old = self.ctrl.toolbar
        pos, user_pos = old.pos(), old.placement.user_pos
        old.save_position()
        old.dispose()  # sus atajos dejan de responder ya, no cuando se destruya
        self.ctrl.state_changed.disconnect(old.sync)
        old.hide()
        old.deleteLater()  # (sin close(): cerrar la barra cerraría el programa)
        self.ctrl.toolbar = Toolbar(self.ctrl)
        self.ctrl.state_changed.connect(self.ctrl.toolbar.sync)
        self.ctrl.toolbar.restore_position()  # (estado plegado)
        self.ctrl.toolbar.adopt_position(pos, user_pos)

    def _raise_toolbar(self, activate: bool = False) -> None:
        if not self.ctrl.toolbar.isVisible():
            self.ctrl.toolbar.show()
        self.ctrl.toolbar.raise_()
        if self.ctrl.timer_visible:
            self.ctrl.timer_window.raise_()
        if activate:
            self.ctrl.toolbar.activateWindow()
            QTimer.singleShot(0, self._ensure_toolbar_active)
        # Windows puede reordenar las ventanas «siempre encima» al procesar un cambio de modo de
        # la pizarra (mostrarla, zoom, recorte): se vuelve a subir la barra después.
        QTimer.singleShot(0, self._keep_toolbar_on_top)
