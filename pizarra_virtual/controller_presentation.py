"""Ayudas para presentar: foco, cursor resaltado, teclas, cortina, instrumentos y temporizador."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QInputDialog

from . import instruments, keyview, winutil
from .controller_part import ControllerPart
from .overlay_part import now_ms
from .timer import TimerWindow
from .tools import CURTAIN_SIDES, Tool

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

EFFECTS_INTERVAL_MS = 16
SPOTLIGHT_MIN, SPOTLIGHT_MAX, SPOTLIGHT_DEFAULT = 60, 600, 170
SPOTLIGHT_SHAPES = {"circle": "Círculo", "rect": "Rectángulo"}


class Presentation(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.timer_window: TimerWindow | None = None
        self.spotlight_radius = SPOTLIGHT_DEFAULT
        self.spotlight_shape = "circle"  # "circle" o "rect" (franja, p. ej. para leer línea a línea)
        self.curtain_side = "top"  # lado desde el que se descubre la cortina
        self.show_keys = False  # mostrar en pantalla los atajos de teclado que se pulsan
        self.spotlight = False
        self.highlight = False

        # Efectos animados (foco, resaltado del cursor, láser): un único temporizador.
        self._fx_timer = QTimer(self)
        self._fx_timer.setInterval(EFFECTS_INTERVAL_MS)
        self._fx_timer.timeout.connect(self._tick)
        self._prev_buttons = (False, False)
        self.button_state = self._system_buttons
        self.key_state = lambda: winutil.pressed_keys(keyview.KEYS)  # teclas pulsadas (se sustituye en pruebas)
        self._key_watcher = keyview.KeyWatcher()

    def _timer(self) -> TimerWindow:
        if self.timer_window is None:
            self.timer_window = TimerWindow()
        win = self.timer_window
        if not win.isVisible():
            win.place_on(self.ctrl.current_screen())
            win.show()
        win.raise_()
        return win

    def start_timer(self, seconds: float) -> None:
        self._timer().start_countdown(seconds)

    def start_stopwatch(self) -> None:
        self._timer().start_stopwatch()

    def ask_timer(self) -> None:
        minutes, ok = QInputDialog.getInt(self.ctrl.toolbar, "Temporizador", "Minutos:", 5, 1, 300, 1)
        if ok:
            self.start_timer(minutes * 60)

    def hide_timer(self) -> None:
        if self.timer_window is not None:
            self.timer_window.close()

    @property
    def timer_visible(self) -> bool:
        return self.timer_window is not None and self.timer_window.isVisible()

    @property
    def needs_effects(self) -> bool:
        return (self.spotlight or self.highlight or self.show_keys
                or (self.ctrl.tool == Tool.LASER and self.ctrl.drawing and self.ctrl.visible))

    def ensure_ticking(self) -> None:
        if not self._fx_timer.isActive():
            # Lo que esté pulsado ahora (p. ej. el clic que activó «Resaltar») no es un clic nuevo
            self._prev_buttons = self.button_state()
            self._fx_timer.start()
            self._tick()

    @staticmethod
    def _system_buttons() -> tuple[bool, bool]:
        """(izquierdo, derecho) pulsados en todo el sistema, también sobre otras aplicaciones."""
        if winutil.IS_WINDOWS:
            return winutil.mouse_buttons()
        b = QGuiApplication.mouseButtons()
        return bool(b & Qt.MouseButton.LeftButton), bool(b & Qt.MouseButton.RightButton)

    def _tick(self) -> None:
        now = now_ms()
        gpos = QCursor.pos()
        left, right = self.button_state()
        clicks = []
        if left and not self._prev_buttons[0]:
            clicks.append("left")
        if right and not self._prev_buttons[1]:
            clicks.append("right")
        self._prev_buttons = (left, right)
        if self.show_keys:
            keys = self._key_watcher.update(self.key_state())
            if keys:
                ov = self.ctrl.overlay_for_screen(self.ctrl.current_screen())
                if ov is not None:
                    for label in keys:
                        ov.show_key(label, now)
        animating = False
        for ov in self.ctrl.overlays.values():
            if ov.isVisible():
                animating = ov.effects_tick(now, gpos, clicks) or animating
        if not (animating or self.needs_effects):
            self._fx_timer.stop()

    def toggle_spotlight(self) -> None:
        self.spotlight = not self.spotlight
        if self.spotlight and not self.ctrl.visible:
            self.ctrl._set_visible(True)
        self.ctrl._changed(repaint=True)

    def set_spotlight_shape(self, shape: str) -> None:
        if shape in SPOTLIGHT_SHAPES and shape != self.spotlight_shape:
            self.spotlight_shape = shape
            self.ctrl._changed(repaint=True)

    def toggle_spotlight_shape(self) -> None:
        """Cambia la forma del foco (círculo ↔ rectángulo) y lo activa si estaba apagado."""
        self.set_spotlight_shape("rect" if self.spotlight_shape == "circle" else "circle")
        if not self.spotlight:
            self.toggle_spotlight()

    def step_spotlight(self, direction: int) -> None:
        r = self.spotlight_radius * (1.15 if direction > 0 else 1 / 1.15)
        self.spotlight_radius = int(max(SPOTLIGHT_MIN, min(SPOTLIGHT_MAX, r)))
        self.ctrl._changed(repaint=True)

    def toggle_highlight(self) -> None:
        self.highlight = not self.highlight
        if not self.highlight:
            for ov in self.ctrl.overlays.values():
                ov.clear_ripples()
        self.ctrl._changed(repaint=True)

    def toggle_show_keys(self) -> None:
        """Mostrar en pantalla los atajos y teclas especiales que se pulsan (Ctrl + C, Alt + Tab…)."""
        self.show_keys = not self.show_keys
        self._key_watcher.reset()
        # Las teclas que ya están pulsadas (p. ej. el propio Ctrl+Alt+K) no se muestran
        self._key_watcher.update(self.key_state())
        if not self.show_keys:
            for ov in self.ctrl.overlays.values():
                ov.clear_keys()
        elif not self.ctrl.visible:
            self.ctrl._set_visible(True)
        self.ctrl._changed()

    @property
    def curtain_active(self) -> bool:
        return any(ov.curtain is not None for ov in self.ctrl.overlays.values())

    def toggle_curtain(self) -> None:
        """Cortina sobre la pantalla del cursor; se descubre arrastrándola o con las flechas."""
        if self.curtain_active:
            for ov in self.ctrl.overlays.values():
                ov.set_curtain(None)
            self.ctrl._changed()
        else:
            self.show_curtain(self.curtain_side)

    def show_curtain(self, side: str) -> None:
        """Tapa la pantalla del cursor con una cortina que se descubre desde ``side``.

        Si ya había una cortina, empieza de nuevo (toda tapada) desde ese lado.
        """
        if side not in CURTAIN_SIDES:
            return
        self.curtain_side = side
        if not self.ctrl.visible:
            self.ctrl._set_visible(True)
        current = next((ov for ov in self.ctrl.overlays.values() if ov.curtain is not None), None)
        ov = (current or self.ctrl.overlay_for_screen(self.ctrl.current_screen())
              or next(iter(self.ctrl.overlays.values()), None))
        if ov is not None:
            ov.set_curtain(0, side)
        self.ctrl._changed()

    def cycle_curtain_side(self) -> None:
        """Mayús+V: la cortina pasa a descubrirse desde el lado siguiente."""
        order = list(CURTAIN_SIDES)
        self.show_curtain(order[(order.index(self.curtain_side) + 1) % len(order)])

    def curtain_step(self, direction: int) -> None:
        """Descubre (+1) o vuelve a tapar (-1) una décima parte de la pantalla."""
        for ov in self.ctrl.overlays.values():
            if ov.curtain is not None:
                ext = ov.height() if ov.curtain_side in ("top", "bottom") else ov.width()
                ov.set_curtain(ov.curtain + direction * ext * 0.1)

    def curtain_arrow(self, dx: int, dy: int) -> None:
        """Las flechas mueven el borde de la cortina en su dirección (↓ con la de arriba descubre)."""
        for ov in self.ctrl.overlays.values():
            if ov.curtain is None:
                continue
            side = ov.curtain_side
            if side in ("top", "bottom") and dy:
                self.curtain_step(dy if side == "top" else -dy)
            elif side in ("left", "right") and dx:
                self.curtain_step(dx if side == "left" else -dx)
            return

    def instrument_visible(self, kind: str) -> bool:
        return any(kind in ov.instruments for ov in self.ctrl.overlays.values())

    @property
    def any_instrument(self) -> bool:
        return any(ov.instruments for ov in self.ctrl.overlays.values())

    def toggle_instrument(self, kind: str) -> None:
        """Muestra el instrumento (regla, transportador o compás) en la pantalla del cursor, o lo quita."""
        if kind not in instruments.INSTRUMENTS:
            return
        if self.instrument_visible(kind):
            for ov in self.ctrl.overlays.values():
                ov.hide_instrument(kind)
        else:
            if not self.ctrl.drawing or not self.ctrl.visible:
                self.ctrl.set_drawing(True)  # el instrumento se usa dibujando
            ov = (self.ctrl.overlay_for_screen(self.ctrl.current_screen())
                  or next(iter(self.ctrl.overlays.values()), None))
            if ov is not None:
                ov.show_instrument(kind)
        self.ctrl._changed()

    def hide_instruments(self) -> None:
        for ov in self.ctrl.overlays.values():
            for kind in list(ov.instruments):
                ov.hide_instrument(kind)
        self.ctrl._changed()

    def instruments_changed(self) -> None:
        """Un instrumento se cerró desde su propio botón."""
        self.ctrl._changed()
