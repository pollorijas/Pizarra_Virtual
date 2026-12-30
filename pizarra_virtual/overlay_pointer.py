"""Entrada de una pantalla: ratón, rueda y lápiz (los dedos están en ``overlay_touch``).

Decide a quién va cada pulsación: recorte, cortina, instrumento, láser, selección o dibujo.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QInputDevice, QPointingDevice

from .overlay_part import OverlayPart, now_ms
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


TOUCH_MOUSE_ECHO_MS = 400  # el ratón que Windows simula de un toque llega justo después de él
ZOOM_STEP = 1.25
WHEEL_NOTCH = 120                 # una muesca de rueda (Qt): un paso de zoom, tamaño u opacidad


class Pointer(OverlayPart):
    """Qué está pulsado con el ratón o el lápiz y a quién se le envía."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self._wheel_acc = 0  # rueda acumulada (alta resolución) hasta una muesca
        self._tablet_pressure = 0.5  # última presión de la pluma (al levantarla llega con 0)
        self._tablet_active = False
        self._tablet_btn = None  # botón lateral de la pluma pulsado al apoyarla (no dibuja)

    # Pulsar / arrastrar / soltar con el botón izquierdo, el dedo o el lápiz (sin presión)

    def _pointer_press(self, view: QPointF, t: int, eraser: bool = False,
                       eraser_size: float | None = None) -> None:
        self.ov._press_stamp = None
        if self.ov.crop_active:
            self.ov._crop_press(view)
        elif self.ov._curtain_hit(view) and not self.ov.busy:
            self.ov._curtain_press(view)
        elif not eraser and self.ov._instrument_press(view, t):
            pass
        elif self.ctrl.tool == Tool.LASER and self.ctrl.drawing and not eraser:
            self.ov._laser_press(view)
        elif self.ov._pan_from is None:
            self.ov._begin(self.ov.to_canvas(view), None, t, eraser=eraser, eraser_size=eraser_size)

    def _pointer_move(self, view: QPointF, t: int, modifiers) -> None:
        if self.ov.crop_active:
            self.ov._crop_move(view)
        elif self.ov._curtain_drag is not None:
            self.ov._curtain_move(view)
        elif self.ov._inst is not None:
            self.ov._instrument_move(view, t, modifiers)
        elif self.ov._laser is not None:
            self.ov._laser_move(view)
        else:
            self.ov._move(self.ov.to_canvas(view), None, t, modifiers)

    def _pointer_release(self, view: QPointF, t: int, modifiers) -> None:
        self.ov._press_stamp = None
        if self.ov.crop_active:
            self.ov._crop_release(view)
        elif self.ov._curtain_drag is not None:
            self.ov._curtain_drag = None
        elif self.ov._inst is not None:
            self.ov._instrument_release(view, t, modifiers)
        elif self.ov._laser is not None:
            self.ov._laser_release()
        else:
            self.ov._release(self.ov.to_canvas(view), None, t, modifiers)

    def _mouse_from_touch(self, e) -> bool:
        """Ratón que Windows o Qt simulan a partir de un toque ya atendido como toque: se ignora
        (si no, al levantar el dedo quedaría un punto suelto con la herramienta actual)."""
        return (e.source() != Qt.MouseEventSource.MouseEventNotSynthesized
                and now_ms() - self.ov._last_touch_ms < TOUCH_MOUSE_ECHO_MS)

    def mouse_press(self, e) -> None:
        if self._tablet_active or self.ov._touch_active or self._mouse_from_touch(e):
            return
        btn = e.button()
        view = e.position()
        if btn == Qt.MouseButton.LeftButton:
            self._pointer_press(view, e.timestamp())
        elif self.ov.crop_active:
            if btn == Qt.MouseButton.RightButton:
                self.ctrl.crop_finished(self.ov, None)
        elif btn == Qt.MouseButton.RightButton and self.ov.drawing_busy:
            self.ov.cancel_current()
        elif btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self.ov._sel_mode is not None:
            self.ov._cancel_sel_drag()  # moviendo la selección: vuelve a su sitio (no mueve la vista)
        elif btn == Qt.MouseButton.RightButton and self.ov._text is not None and not self.ov.zoom_active:
            # Clic derecho con un texto abierto: un texto ya escrito vuelve a como estaba (descarta
            # los cambios); uno nuevo se termina, no se pierde. (Con zoom, mueve la vista.)
            if self.ov._edit_uid is not None:
                self.ov.cancel_current()
            else:
                self.ov.finish_current()
        elif btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self.ov.zoom_active:
            self.ov._pan_from = (QPointF(view), QPointF(self.ov._zoom_tl))
            self.ov.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouse_move(self, e) -> None:
        if self._tablet_active or self.ov._touch_active or self._mouse_from_touch(e):
            return
        view = e.position()
        if self.ov._pan_from is not None and not e.buttons() & (Qt.MouseButton.RightButton
                                                                | Qt.MouseButton.MiddleButton):
            self.ov._end_pan()  # se soltó el botón sin que llegara el aviso (p. ej. con la pluma)
        held = self.ov._curtain_drag is not None or self.ov._laser is not None or self.ov._inst is not None
        if self.ov._pan_from is not None:
            self.ov._pan_to(view)
        elif held and not e.buttons() & Qt.MouseButton.LeftButton:
            # Se soltó el botón sin que llegara el aviso (foco, un diálogo del sistema...): la
            # cortina, el instrumento o el láser no siguen pegados al cursor
            self._pointer_release(view, e.timestamp(), e.modifiers())
        elif self.ov.crop_active or held or e.buttons() & Qt.MouseButton.LeftButton:
            self._pointer_move(view, e.timestamp(), e.modifiers())

    def mouse_release(self, e) -> None:
        btn = e.button()
        if btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self.ov._pan_from is not None \
                and self._tablet_btn is None:
            self.ov._end_pan()  # (siempre, aunque se esté usando la pluma o el dedo a la vez)
            return
        if self._tablet_active or self.ov._touch_active or self._mouse_from_touch(e):
            return
        if btn == Qt.MouseButton.LeftButton:
            self._pointer_release(e.position(), e.timestamp(), e.modifiers())

    def tablet(self, e) -> None:
        """Lápiz de tableta / Windows Ink: usa la presión real si el dispositivo la ofrece."""
        dev = e.device()
        has_pressure = bool(dev is not None and dev.capabilities() & QInputDevice.Capability.Pressure)
        pressure = e.pressure() if has_pressure else None
        if pressure is not None:
            if e.type() == QEvent.Type.TabletRelease and pressure <= 0.0:
                pressure = self._tablet_pressure  # al levantarla llega con 0: no adelgaza el final
            else:
                self._tablet_pressure = pressure
        view = e.position()
        pos = self.ov.to_canvas(view)
        t = e.type()
        laser = self.ctrl.tool == Tool.LASER and self.ctrl.drawing
        if t == QEvent.Type.TabletPress and e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            # Botón lateral de la pluma: como el botón derecho del ratón (cancelar, mover el zoom)
            self._tablet_active = True
            self._tablet_btn = e.button()
            if self.ov.crop_active:
                self.ctrl.crop_finished(self.ov, None)
            elif self.ov.drawing_busy:
                self.ov.cancel_current()
            elif self.ov._sel_mode is not None:
                self.ov._cancel_sel_drag()
            elif self.ov._text is not None and not self.ov.zoom_active:
                # Igual que el clic derecho: un texto ya escrito vuelve a como estaba; uno nuevo
                # se termina (no se pierde lo escrito).
                if self.ov._edit_uid is not None:
                    self.ov.cancel_current()
                else:
                    self.ov.finish_current()
            elif self.ov.zoom_active:
                self.ov._pan_from = (QPointF(view), QPointF(self.ov._zoom_tl))
                self.ov.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()
            return
        if self._tablet_btn is not None:
            if t == QEvent.Type.TabletMove and self.ov._pan_from is not None:
                self.ov._pan_to(view)
            elif t == QEvent.Type.TabletRelease:
                self._tablet_btn = None
                self._tablet_active = False
                self.ov._end_pan()
            e.accept()
            return
        if self.ov.crop_active:
            if t == QEvent.Type.TabletPress:
                self._tablet_active = True
                self.ov._crop_press(view)
            elif t == QEvent.Type.TabletMove and self._tablet_active:
                self.ov._crop_move(view)
            elif t == QEvent.Type.TabletRelease:
                self._tablet_active = False
                self.ov._crop_release(view)
            e.accept()
            return
        if t == QEvent.Type.TabletPress:
            eraser = e.pointerType() == QPointingDevice.PointerType.Eraser
            if self.ov._touch is not None:
                # La pluma llega con la mano apoyada: lo que empezó la mano (p. ej. una goma de
                # palma) se descarta y los dedos se ignoran hasta levantarlos
                g = self.ov._touch
                if g["mode"] == "one" and g["primary"] not in (None, -1):
                    self.ov._abort_for_gesture()
                self.ov._touch = None
                self.ov._touch_active = False
                self.ov._touch_blocked = True
            self._tablet_active = True
            if self.ov._curtain_hit(view) and not self.ov.busy:
                self.ov._curtain_press(view)
            elif not eraser and self.ov._instrument_press(view, e.timestamp()):
                pass
            elif laser and not eraser:
                self.ov._laser_press(view)
            else:
                self.ov._begin(pos, pressure, e.timestamp(), eraser=eraser)
        elif t == QEvent.Type.TabletMove:
            if self._tablet_active:
                if self.ov._curtain_drag is not None:
                    self.ov._curtain_move(view)
                elif self.ov._inst is not None:
                    self.ov._instrument_move(view, e.timestamp(), e.modifiers())
                elif self.ov._laser is not None:
                    self.ov._laser_move(view)
                else:
                    self.ov._move(pos, pressure, e.timestamp(), e.modifiers())
        elif t == QEvent.Type.TabletRelease:
            if self._tablet_active:
                if self.ov._curtain_drag is not None:
                    self.ov._curtain_drag = None
                elif self.ov._inst is not None:
                    self.ov._instrument_release(view, e.timestamp(), e.modifiers())
                elif self.ov._laser is not None:
                    self.ov._laser_release()
                else:
                    self.ov._release(pos, pressure, e.timestamp(), e.modifiers())
            self._tablet_active = False
        e.accept()

    def wheel(self, e) -> None:
        # (horizontal también: con Alt, Qt entrega la rueda como horizontal)
        d = e.angleDelta().y() or e.angleDelta().x()
        if not d:
            return
        if self.ov.crop_active:  # pantalla congelada: la rueda no cambia nada que no se ve
            e.accept()
            return
        # Ruedas de alta resolución y touchpads mandan muchos pasos pequeños: un paso cada 120
        # (una muesca de una rueda normal)
        if (d > 0) != (self._wheel_acc > 0):
            self._wheel_acc = 0
        self._wheel_acc += d
        if abs(self._wheel_acc) < WHEEL_NOTCH:
            e.accept()
            return
        self._wheel_acc -= WHEEL_NOTCH if d > 0 else -WHEEL_NOTCH
        step = 1 if d > 0 else -1
        mods = e.modifiers()
        inst = self.ov.instrument_at(e.position())
        if inst is not None and not self.ov.busy and mods in (Qt.KeyboardModifier.NoModifier,
                                                              Qt.KeyboardModifier.ShiftModifier):
            # Rueda sobre un instrumento: lo gira 1° (con Mayús, 15°)
            old = inst[0].bounds(self.ctrl.touch_scale)
            inst[0].rotate_by(-step * (15 if mods & Qt.KeyboardModifier.ShiftModifier else 1))
            self.ov.update(self.ov._view_rect(old.united(inst[0].bounds(self.ctrl.touch_scale))))
        elif mods & Qt.KeyboardModifier.AltModifier and self.ctrl.spotlight:
            self.ctrl.step_spotlight(step)
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self.ctrl.step_opacity(step)
        elif self.ov.zoom_active and not mods & Qt.KeyboardModifier.ControlModifier:
            if not self.ov.drawing_busy:  # (también con un texto abierto)
                self.ov.set_zoom(self.ov._zoom * (ZOOM_STEP if step > 0 else 1 / ZOOM_STEP), e.position())
        else:
            self.ctrl.step_size(step)
        e.accept()
