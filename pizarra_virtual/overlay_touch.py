"""Pantalla táctil: un dedo dibuja, dos o tres hacen gestos y la palma borra."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QEventPoint

from .overlay_part import OverlayPart, now_ms
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


TOUCH_MULTI_MS = 250    # un segundo dedo antes de este tiempo convierte el trazo en gesto
TOUCH_SLOP = 24         # px: más movimiento ya no es un «toque»
TOUCH_TAP_MS = 500      # duración máxima de un toque con dos o tres dedos
PALM_SIZE = 70          # px: un contacto más ancho es la palma (o el canto de la mano) → goma
PALM_LATE_MS = 300      # hasta cuándo se acepta que el tamaño de la palma llegue tarde


class Touch(OverlayPart):
    """El gesto en curso con los dedos."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self._touch_active = False  # gesto táctil en curso (el ratón simulado se ignora)
        self._touch: dict | None = None
        self._touch_blocked = False  # la pluma interrumpió el gesto: se ignora hasta levantar los dedos
        self._last_touch_ms = -1e9

    def _abort_for_gesture(self) -> None:
        """Al apoyar un segundo dedo se descarta lo que empezó el primero (era un gesto)."""
        self.ov._laser = None
        self.ov._curtain_drag = None
        self.ov._crop_from = None
        if self.ov._sel_mode is not None:
            self.ov._sel_mode = None
            self.ov._lasso = []
            self.ov._sel_img = None
            self.ov.rebuild()
        stamp, self.ov._press_stamp = self.ov._press_stamp, None
        hist = self.ctrl.history
        if stamp is not None and hist and hist[-1][1] is stamp[0]:
            # El sello se pone al tocar: si era un gesto, se retira (y vuelve lo que había para rehacer)
            hist.pop()
            self.ctrl.redo_stack[:] = stamp[1]
            self.ov.rebuild()
            self.ctrl.refresh_cursor(self.ov)
        if self.ov._stroke is not None and self.ov._stroke.tool == Tool.ERASER:
            self.ov._stroke = None  # la goma ya borró en el lienzo: se reconstruye sin ella
            self.ov._state = None
            self.ov.rebuild()
        elif self.ov._text is not None:
            self.ov._text_drag = None  # el texto que se está escribiendo se conserva
        else:
            self.ov.cancel_current()
        self.ov.update()

    def _touch_event(self, ev) -> None:
        self._last_touch_ms = now_ms()
        t = ev.type()
        now = ev.timestamp()
        if t == QEvent.Type.TouchBegin:
            self._touch_blocked = self.ov._tablet_active
        if self._touch_blocked or self.ov._tablet_active:
            # Con la pluma apoyada, la mano o los dedos no dibujan ni borran (la pluma manda)
            if t in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
                self._touch_blocked = False
            self._touch = None
            self._touch_active = False
            ev.accept()
            return
        g = self._touch
        if t == QEvent.Type.TouchCancel:
            if g is not None and g["mode"] == "one":
                self._abort_for_gesture()
            self._touch = None
            self._touch_active = False
            ev.accept()
            return
        if t == QEvent.Type.TouchBegin or g is None:
            g = self._touch = {"mode": "one", "t0": now, "start": {}, "cur": {}, "primary": None,
                               "fingers": 0, "moved": 0.0, "zoom0": None, "palm": False,
                               "typing": self.ov._text is not None}
            self._touch_active = True
        for pt in ev.points():
            if pt.state() == QEventPoint.State.Stationary:
                continue  # no se movió (y algunos dispositivos no repiten su posición)
            pid, pos = pt.id(), QPointF(pt.position())
            if pt.state() == QEventPoint.State.Pressed:
                g["start"][pid] = QPointF(pos)
            g["cur"][pid] = pos
            if pid in g["start"]:
                d = g["start"][pid]
                g["moved"] = max(g["moved"], math.hypot(pos.x() - d.x(), pos.y() - d.y()))
        down = [pt for pt in ev.points() if pt.state() != QEventPoint.State.Released]
        g["fingers"] = max(g["fingers"], len(ev.points()))
        mods = ev.modifiers()

        if g["mode"] == "one":
            if g["primary"] is None and len(ev.points()) == 1:
                pt = ev.points()[0]
                g["primary"] = pt.id()
                size = self._contact_size(pt)
                g["palm"] = palm = size >= PALM_SIZE
                self.ov._pointer_press(QPointF(pt.position()), now, eraser=palm, eraser_size=self._palm_size(size))
            elif len(ev.points()) >= 2 and g["primary"] is not None:
                if now - g["t0"] <= TOUCH_MULTI_MS and g["moved"] < TOUCH_SLOP:
                    self._abort_for_gesture()
                    g["mode"] = "multi"
                # (si llega tarde, el segundo dedo se ignora y se sigue dibujando con el primero)
            elif len(ev.points()) >= 2:  # varios dedos a la vez desde el principio
                g["mode"] = "multi"
            if g["mode"] == "one" and g["primary"] is not None:
                prim = next((pt for pt in ev.points() if pt.id() == g["primary"]), None)
                if prim is not None and prim.state() == QEventPoint.State.Released:
                    self.ov._pointer_release(QPointF(prim.position()), now, mods)
                    g["primary"] = -1  # ya soltado
                elif prim is not None and prim.state() == QEventPoint.State.Updated:
                    # Windows a veces informa el tamaño del contacto un instante después de empezar:
                    # lo dibujado hasta ahora se descarta y se borra desde el inicio.
                    size = self._contact_size(prim) if not g["palm"] and now - g["t0"] <= PALM_LATE_MS else 0.0
                    if size >= PALM_SIZE:
                        g["palm"] = True
                        self._abort_for_gesture()
                        self.ov._pointer_press(g["start"].get(g["primary"], QPointF(prim.position())), now,
                                               eraser=True, eraser_size=self._palm_size(size))
                    self.ov._pointer_move(QPointF(prim.position()), now, mods)
        if g["mode"] == "multi" and self.ov.zoom_active and len(down) >= 2:
            self.ov._touch_pinch(g, down)

        if t == QEvent.Type.TouchEnd:
            # (mientras se escribe, durante un recorte o si los dedos cambiaron el zoom, un toque
            # con dos o tres dedos no deshace ni rehace)
            if g["mode"] == "multi" and g["moved"] < TOUCH_SLOP and now - g["t0"] <= TOUCH_TAP_MS \
                    and not g["typing"] and self.ov._text is None and not self.ov.crop_active \
                    and not g.get("pinched"):
                if g["fingers"] == 2:
                    self.ctrl.undo()  # toque con dos dedos: deshacer
                elif g["fingers"] >= 3:
                    self.ctrl.redo()  # toque con tres dedos: rehacer
            elif g["mode"] == "one" and g["primary"] not in (None, -1):
                self.ov._pointer_release(g["cur"].get(g["primary"], QPointF()), now, mods)
            self._touch = None
            self._touch_active = False
        ev.accept()

    def _contact_size(self, pt) -> float:
        """Ancho del contacto (px lógicos): el que da Qt o, en Windows, el que informa el sistema."""
        d = pt.ellipseDiameters()
        return max(d.width(), d.height(), self.ctrl.touch_contact_size() / (self.ov.devicePixelRatioF() or 1.0))

    def _palm_size(self, size: float) -> float:
        """Goma de la palma: del tamaño del contacto (sin cambiar el tamaño elegido para la goma)."""
        return min(250.0, max(size, float(self.ctrl.size_for(Tool.ERASER))))
