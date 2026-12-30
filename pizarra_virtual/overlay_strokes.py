"""Trazos: añade los puntos del pincel, la pluma o la goma y calcula su grosor."""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainter

from . import render
from .items import StrokeItem
from .overlay_part import OverlayPart
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


_MIN_POINT_DISTANCE = 0.75


class StrokeEngine(OverlayPart):
    """El trazo en curso y el estado de la pluma (presión, velocidad, dirección y afinado)."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        # Elemento en curso
        self._stroke: StrokeItem | None = None
        self._state: render.StrokeState | None = None
        self._last_pos = QPointF()
        self._last_t = 0
        # Estado de la pluma
        self._smooth = QPointF()
        self._speed_f = 1.0
        self._dir_f = 0.85
        self._press = 0.5
        self._travel = 0.0

    def _start_stroke(self, tool: Tool, rgba, size: float, opacity: float, pos: QPointF,
                      pressure: float | None, t: int) -> None:
        seed = random.getrandbits(31)
        self._stroke = StrokeItem(tool, rgba, size, opacity, self.ctrl.brush_type, seed)
        self._state = render.StrokeState(seed)
        self._last_pos = QPointF(pos)
        self._last_t = t
        self._smooth = QPointF(pos)
        self._speed_f = 1.0
        self._dir_f = 0.85
        self._press = pressure if pressure is not None else 0.5
        self._travel = 0.0
        self._add_point(pos, pressure, t, force=True)

    def _pen_width(self, pos: QPointF, pressure: float | None, t: int) -> float:
        """Grosor de la pluma: presión real o velocidad, dirección del plumín y afinado inicial."""
        size = self._stroke.size
        dx, dy = pos.x() - self._last_pos.x(), pos.y() - self._last_pos.y()
        d = math.hypot(dx, dy)
        self._travel += d
        if d > 0.2:
            theta = math.atan2(dy, dx)
            target = (1.0 - render.PEN_DIRECTION_RANGE) + render.PEN_DIRECTION_RANGE * abs(
                math.sin(theta - render.PEN_NIB_ANGLE))
            self._dir_f += (target - self._dir_f) * 0.25
        if pressure is not None:
            self._press += (max(0.0, min(1.0, pressure)) - self._press) * 0.5
            f = 0.2 + 0.8 * self._press ** 0.8
        else:
            # Sin sensor de presión se simula con la velocidad (en píxeles de la vista):
            # despacio = trazo pleno, rápido = trazo más fino. Cambia de forma gradual.
            dt = max(1, t - self._last_t)
            v = d * self.ov.zoom_factor / dt  # px/ms
            target = 1.0 - 0.45 * min(1.0, v / 2.5)
            self._speed_f += (target - self._speed_f) * 0.2
            f = self._speed_f
        taper = 0.35 + 0.65 * min(1.0, self._travel / render.pen_taper_length(size))
        return max(0.5, size * f * self._dir_f * taper)

    def _width_for(self, pos: QPointF, pressure: float | None, t: int) -> float:
        item = self._stroke
        if item.tool == Tool.PEN:
            return self._pen_width(pos, pressure, t)
        if pressure is not None and item.tool in (Tool.BRUSH, Tool.PENCIL, Tool.HIGHLIGHTER):
            return max(0.5, item.size * (0.35 + 0.65 * max(0.0, min(1.0, pressure))))
        return item.size

    def _add_point(self, pos: QPointF, pressure: float | None, t: int, force: bool = False) -> None:
        item = self._stroke
        pts = item.points
        min_d = _MIN_POINT_DISTANCE / self.ov.zoom_factor
        if not force and pts and math.hypot(pos.x() - pts[-1][0], pos.y() - pts[-1][1]) < min_d:
            return
        w = self._width_for(pos, pressure, t)
        pts.append((pos.x(), pos.y(), w))
        i = len(pts) - 1
        rect = render.segment_rect(item, i)
        if item.tool == Tool.ERASER:
            p = self.ov._painter(self.ov.canvas)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        else:
            p = self.ov._painter(self.ov.layer)
            self.ov._layer_rect = self.ov._layer_rect.united(rect)
        render.draw_segment(p, item, i, self._state)
        p.end()
        self._last_pos = QPointF(pos)
        self._last_t = t
        self.ov.update(self.ov._view_rect(rect))
