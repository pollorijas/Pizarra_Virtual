"""Cortina de una pantalla: tapa la hoja y se descubre desde arriba, abajo, la izquierda o la derecha."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter

from .overlay_part import OverlayPart

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


CURTAIN_COLOR = QColor(30, 32, 38)
CURTAIN_GRAB = 22                 # px alrededor del borde de la cortina para arrastrarla
CURTAIN_HINTS = {"top": "▼ arrastra o ↓ ↑", "bottom": "▲ arrastra o ↑ ↓",
                 "left": "▶ arrastra o → ←", "right": "◀ arrastra o ← →"}


class Curtain(OverlayPart):
    """La cortina: cuánto se ha descubierto, desde qué lado y cómo se arrastra."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self.curtain: float | None = None  # cuánto se ha descubierto (px); None = sin cortina
        self.curtain_side = "top"  # lado desde el que se descubre: top, bottom, left o right
        self._curtain_drag: float | None = None  # desplazamiento entre el ratón y el borde

    def _paint_curtain(self, p: QPainter) -> None:
        w, h = float(self.ov.width()), float(self.ov.height())
        side, e = self.curtain_side, self.curtain_edge()
        p.fillRect(self.curtain_rect(), CURTAIN_COLOR)
        edge = {"top": QRectF(0, e, w, 3), "bottom": QRectF(0, e - 3, w, 3),
                "left": QRectF(e, 0, 3, h), "right": QRectF(e - 3, 0, 3, h)}[side]
        p.fillRect(edge, QColor(80, 140, 230))
        covered = {"top": h - e, "bottom": e, "left": w - e, "right": e}[side]
        if covered > (40 if side in ("top", "bottom") else 160):
            pill = {"top": QRectF(w / 2 - 70, e + 8, 140, 24), "bottom": QRectF(w / 2 - 70, e - 32, 140, 24),
                    "left": QRectF(e + 8, h / 2 - 12, 140, 24), "right": QRectF(e - 148, h / 2 - 12, 140, 24)}[side]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(70, 74, 84))
            p.drawRoundedRect(pill, 12, 12)
            p.setPen(QColor(220, 223, 228))
            f = QFont(self.ov.font())
            f.setPointSizeF(9.5)
            p.setFont(f)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, CURTAIN_HINTS[side])

    @property
    def _curtain_vertical(self) -> bool:
        return self.curtain_side in ("top", "bottom")

    def _curtain_extent(self) -> float:
        return float(self.ov.height() if self._curtain_vertical else self.ov.width())

    def _curtain_axis(self, pos: QPointF) -> float:
        return pos.y() if self._curtain_vertical else pos.x()

    def curtain_edge(self) -> float:
        """Coordenada (y o x) del borde de la cortina."""
        ext = self._curtain_extent()
        r = max(0.0, min(ext, self.curtain or 0.0))
        return r if self.curtain_side in ("top", "left") else ext - r

    def curtain_rect(self) -> QRectF:
        """Parte de la pantalla que la cortina todavía tapa."""
        w, h, e = float(self.ov.width()), float(self.ov.height()), self.curtain_edge()
        return {"top": QRectF(0, e, w, h - e), "bottom": QRectF(0, 0, w, e),
                "left": QRectF(e, 0, w - e, h), "right": QRectF(0, 0, e, h)}[self.curtain_side]

    def set_curtain(self, revealed: float | None, side: str | None = None) -> None:
        """Cortina descubierta ``revealed`` píxeles desde su lado (None la quita)."""
        if side is not None:
            self.curtain_side = side
        self.curtain = None if revealed is None else max(0.0, min(self._curtain_extent(), float(revealed)))
        if revealed is None:
            self._curtain_drag = None  # (quitada a mitad de arrastre: no debe reaparecer)
        self.ov.update()

    def move_curtain_edge(self, coord: float) -> None:
        """Coloca el borde de la cortina en la coordenada ``coord`` (y o x, según el lado)."""
        ext = self._curtain_extent()
        self.set_curtain(coord if self.curtain_side in ("top", "left") else ext - coord)

    def _curtain_hit(self, pos: QPointF) -> bool:
        if self.curtain is None:
            return False
        g = CURTAIN_GRAB * self.ctrl.touch_scale
        grow = {"top": (0, -g, 0, 0), "bottom": (0, 0, 0, g), "left": (-g, 0, 0, 0), "right": (0, 0, g, 0)}
        return self.curtain_rect().adjusted(*grow[self.curtain_side]).contains(pos)

    def _curtain_press(self, view: QPointF) -> None:
        self._curtain_drag = self.curtain_edge() - self._curtain_axis(view)

    def _curtain_move(self, view: QPointF) -> None:
        self.move_curtain_edge(self._curtain_axis(view) + self._curtain_drag)
