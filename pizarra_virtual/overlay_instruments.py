"""Regla, transportador y compás de una pantalla: mostrarlos, moverlos y usarlos de guía (ver ``instruments``)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainter

from . import instruments
from .overlay_part import OverlayPart
from .tools import GUIDED_TOOLS, Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


COMPASS_PRESSURE = 1.0  # el compás dibuja con presión constante (trazo del grosor elegido)


class InstrumentHost(OverlayPart):
    """Los instrumentos visibles y el que se está arrastrando."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        # Instrumentos de geometría visibles en esta pantalla (tipo -> instrumento), el que se
        # está arrastrando y la guía del trazo en curso (regla o transportador)
        self.instruments: dict[str, instruments.Instrument] = {}
        self._inst: instruments.Instrument | None = None

    def px_per_cm(self) -> float:
        return instruments.px_per_cm(self.ov._screen)

    def show_instrument(self, kind: str) -> instruments.Instrument:
        """Pone el instrumento en el centro de lo que se ve (si ya estaba, lo deja donde está)."""
        inst = self.instruments.get(kind)
        if inst is None:
            center = self.ov.to_canvas(QPointF(self.ov.width() / 2, self.ov.height() / 2))
            z = self.ov.zoom_factor  # con zoom, del tamaño de lo que se ve
            inst = instruments.create(kind, center, self.ov.width() / z, self.ov.height() / z, self.px_per_cm(),
                                      self.ctrl.touch_scale)
            self.instruments[kind] = inst
        self.ov.update(self.ov._view_rect(inst.bounds(self.ctrl.touch_scale)))
        return inst

    def hide_instrument(self, kind: str) -> None:
        inst = self.instruments.get(kind)
        if inst is None:
            return
        if inst is self._inst:
            self.ov.cancel_current()
        del self.instruments[kind]
        self.ov.update(self.ov._view_rect(inst.bounds(self.ctrl.touch_scale)))

    def instrument_at(self, view: QPointF) -> tuple[instruments.Instrument, str] | None:
        """Instrumento (el de más arriba) y parte bajo un punto de la ventana."""
        if not self.instruments or not self.ctrl.drawing:
            return None
        pos, k = self.ov.to_canvas(view), self.ctrl.touch_scale
        for inst in reversed(list(self.instruments.values())):
            part = inst.hit(pos, k)
            if part is not None:
                return inst, part
        return None

    def guide_at(self, pos: QPointF, width: float):
        """Guía para un trazo que empieza en ``pos`` (junto al borde de un instrumento), o None."""
        k = self.ctrl.touch_scale
        for inst in reversed(list(self.instruments.values())):
            guide = inst.guide(pos, k, width)
            if guide is not None:
                return guide
        return None

    def _instrument_press(self, view: QPointF, t: int) -> bool:
        """Pulsación sobre un instrumento: lo mueve, gira, cierra… o, con el compás, dibuja."""
        hit = self.instrument_at(view)
        if hit is None:
            return False
        inst, part = hit
        self.ov.finish_current()
        # El instrumento pasa a estar delante de los demás (el botón de cerrar actúa al soltar)
        self.instruments[inst.kind] = self.instruments.pop(inst.kind)
        pos = self.ov.to_canvas(view)
        inst.press(part, pos)
        self._inst = inst
        if part == "draw":  # compás: el trazo empieza en la punta del lápiz
            c = self.ctrl
            tool = c.tool if c.tool in GUIDED_TOOLS else Tool.BRUSH
            self.ov._guided = True
            self.ov._start_stroke(tool, c.color.getRgb(), float(c.size_for(tool)), c.opacity_for(tool) / 100.0,
                                  inst.pencil(), COMPASS_PRESSURE, t)
        self.ov.update(self.ov._view_rect(inst.bounds(self.ctrl.touch_scale)))
        return True

    def _instrument_move(self, view: QPointF, t: int, modifiers) -> None:
        inst, k = self._inst, self.ctrl.touch_scale
        old = inst.bounds(k)
        for q in inst.drag(self.ov.to_canvas(view), modifiers):
            if self.ov._stroke is not None:
                # Presión fija: el arco tiene el grosor elegido (la pluma no lo afina por la «velocidad»
                # de los muchos puntos que llegan juntos)
                self.ov._add_point(q, COMPASS_PRESSURE, t)
        self.ov.update(self.ov._view_rect(old.united(inst.bounds(k))))

    def _instrument_release(self, view: QPointF, t: int, modifiers) -> None:
        inst = self._inst
        if inst.dragging == "close":
            hit = self.instrument_at(view)
            self.ov.finish_current()
            if hit == (inst, "close"):  # se soltó sobre el mismo botón
                self.hide_instrument(inst.kind)
                self.ctrl.instruments_changed()
            return
        self._instrument_move(view, t, modifiers)
        self.ov.finish_current()

    def _paint_instruments(self, p: QPainter) -> None:
        # En «Ratón libre» se apartan con la hoja (no se podrían mover ni cerrar); vuelven al dibujar
        if not self.instruments or not self.ctrl.sheet_visible:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if self.ov.zoom_active:
            p.scale(self.ov._zoom, self.ov._zoom)
            p.translate(-self.ov._zoom_tl.x(), -self.ov._zoom_tl.y())
        for inst in self.instruments.values():
            inst.paint(p, self.ctrl.touch_scale)
        p.restore()
