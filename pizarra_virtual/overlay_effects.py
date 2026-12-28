"""Efectos de presentación de una pantalla: foco, resaltado del cursor, clics, teclas y puntero láser.

No forman parte del dibujo ni del historial: se dibujan en coordenadas de la ventana, encima de todo.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient

from .overlay_part import OverlayPart, now_ms
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


SPOTLIGHT_DIM = QColor(0, 0, 0, 190)
# Foco rectangular: franja ancha y baja (proporciones respecto al «radio» del foco)
SPOTLIGHT_RECT_W, SPOTLIGHT_RECT_H = 1.9, 0.5
KEY_SHOW_MS = 1600                # cuánto se ve cada tecla pulsada...
KEY_FADE_MS = 400                 # ...y cuánto tarda en desvanecerse
KEY_MAX = 4                       # teclas visibles a la vez
HALO_RADIUS = 24
RIPPLE_MS = 450
LASER_MAX_POINTS = 3000           # puntos que guarda la estela del láser (los últimos)
LASER_TRIM = 500                  # ...y se descartan de a tantos
LASER_HOLD_MS = 900               # la tinta del láser permanece este tiempo tras soltar...
LASER_FADE_MS = 700               # ...y luego se desvanece en este tiempo


def spotlight_rect(center: QPointF, radius: float) -> QRectF:
    w, h = radius * SPOTLIGHT_RECT_W, radius * SPOTLIGHT_RECT_H
    return QRectF(center.x() - w, center.y() - h, 2 * w, 2 * h)


class LaserTrail:
    __slots__ = ("points", "color", "size", "released", "_box")

    def __init__(self, pos: QPointF, color: QColor, size: float):
        self.points = [QPointF(pos)]
        self.color = QColor(color)
        self.size = size
        self.released: float | None = None
        self._box = (pos.x(), pos.y(), pos.x(), pos.y())  # (se actualiza al añadir: rect() es barato)

    def alpha(self, now: float) -> float:
        if self.released is None:
            return 1.0
        age = now - self.released - LASER_HOLD_MS
        return 1.0 if age <= 0 else max(0.0, 1.0 - age / LASER_FADE_MS)

    def rect(self) -> QRectF:
        x0, y0, x1, y1 = self._box
        m = self.size * 2 + 4
        return QRectF(x0 - m, y0 - m, x1 - x0 + 2 * m, y1 - y0 + 2 * m)

    def add(self, pos: QPointF) -> None:
        """Añade un punto. La estela guarda solo los últimos LASER_MAX_POINTS: un láser muy
        largo no se vuelve cada vez más lento (lo más antiguo deja de verse)."""
        self.points.append(QPointF(pos))
        if len(self.points) > LASER_MAX_POINTS + LASER_TRIM:
            del self.points[:LASER_TRIM]
            xs = [p.x() for p in self.points]
            ys = [p.y() for p in self.points]
            self._box = (min(xs), min(ys), max(xs), max(ys))
        else:
            x0, y0, x1, y1 = self._box
            self._box = (min(x0, pos.x()), min(y0, pos.y()), max(x1, pos.x()), max(y1, pos.y()))


class Effects(OverlayPart):
    """Lo que se ve encima del dibujo mientras se explica, y su animación."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self._keys: list[list] = []  # teclas pulsadas visibles: [texto, instante, veces]
        self._cursor_view: QPointF | None = None
        self._ripples: list[tuple[QPointF, float, QColor]] = []
        self._laser: LaserTrail | None = None
        self._trails: list[LaserTrail] = []

    def _paint_effects(self, p: QPainter, rect: QRect) -> None:
        c = self.ctrl
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.ov.curtain is not None:
            self.ov._paint_curtain(p)
        if c.spotlight:
            if self._cursor_view is not None and c.spotlight_shape == "rect":
                hole = spotlight_rect(self._cursor_view, float(c.spotlight_radius))
                dim = QPainterPath()
                dim.addRect(QRectF(rect))
                inner = QPainterPath()
                inner.addRoundedRect(hole, 10, 10)
                p.fillPath(dim.subtracted(inner), SPOTLIGHT_DIM)
                p.setPen(QPen(QColor(255, 255, 255, 90), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(hole, 10, 10)
            elif self._cursor_view is not None:
                r = float(c.spotlight_radius)
                g = QRadialGradient(self._cursor_view, r)
                g.setColorAt(0.0, QColor(0, 0, 0, 0))
                g.setColorAt(max(0.0, (r - 18) / r), QColor(0, 0, 0, 0))
                g.setColorAt(1.0, SPOTLIGHT_DIM)
                p.fillRect(rect, g)  # fuera del radio el degradado se extiende con el color oscuro
            else:
                p.fillRect(rect, SPOTLIGHT_DIM)
        now = now_ms()
        for trail in [*self._trails, *([self._laser] if self._laser else [])]:
            self._paint_trail(p, trail, trail.alpha(now))
        if c.tool == Tool.LASER and c.drawing and self._cursor_view is not None:
            self._paint_laser_dot(p, self._cursor_view, float(c.size_for(Tool.LASER)), c.color)
        if c.highlight and self._cursor_view is not None:
            p.setPen(QPen(QColor(255, 186, 0, 220), 2.0))
            p.setBrush(QColor(255, 225, 0, 85))
            p.drawEllipse(self._cursor_view, HALO_RADIUS, HALO_RADIUS)
        if self._keys:
            self._paint_keys(p, now)
        for pos, t0, color in self._ripples:
            f = min(1.0, (now - t0) / RIPPLE_MS)
            col = QColor(color)
            col.setAlphaF(0.9 * (1 - f))
            p.setPen(QPen(col, 3.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            radius = 8 + 30 * f
            p.drawEllipse(pos, radius, radius)
        p.restore()

    def show_key(self, label: str, now: float) -> None:
        """Muestra una tecla o combinación (p. ej. «Ctrl + C»); si se repite, suma «×2», «×3»…"""
        if self._keys and self._keys[-1][0] == label and now - self._keys[-1][1] < KEY_SHOW_MS:
            self._keys[-1][1] = now
            self._keys[-1][2] += 1
        else:
            self._keys.append([label, now, 1])
            del self._keys[:-KEY_MAX]
        self.ov.update(self._keys_rect())

    @staticmethod
    def _key_alpha(t0: float, now: float) -> float:
        age = now - t0 - KEY_SHOW_MS
        return 1.0 if age <= 0 else max(0.0, 1.0 - age / KEY_FADE_MS)

    def _key_font(self) -> QFont:
        f = QFont(self.ov.font())
        f.setPixelSize(int(26 * self.ctrl.touch_scale ** 0.5))
        f.setBold(True)
        return f

    def _keys_rect(self) -> QRect:
        h = 70 * KEY_MAX * self.ctrl.touch_scale ** 0.5
        return QRectF(0, self.ov.height() - 90 - h, self.ov.width(), h + 90).toAlignedRect()

    def _paint_keys(self, p: QPainter, now: float) -> None:
        p.save()
        p.setFont(self._key_font())
        fm = p.fontMetrics()
        y = self.ov.height() - 90.0
        for label, t0, count in reversed(self._keys):
            alpha = self._key_alpha(t0, now)
            if alpha <= 0:
                continue
            text = label + (f"  ×{count}" if count > 1 else "")
            tw, th = fm.horizontalAdvance(text) + 36, fm.height() + 18
            box = QRectF((self.ov.width() - tw) / 2, y - th, tw, th)
            p.setOpacity(alpha)
            p.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
            p.setBrush(QColor(20, 22, 26, 225))
            p.drawRoundedRect(box, 10, 10)
            p.setPen(QColor(255, 255, 255))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            y -= th + 10
        p.restore()

    @staticmethod
    def _paint_laser_dot(p: QPainter, pos: QPointF, size: float, color: QColor) -> None:
        g = QRadialGradient(pos, size * 1.6)
        core = QColor(color)
        glow = QColor(color)
        glow.setAlpha(110)
        edge = QColor(color)
        edge.setAlpha(0)
        g.setColorAt(0.0, QColor(255, 255, 255))
        g.setColorAt(0.22, core)
        g.setColorAt(0.5, glow)
        g.setColorAt(1.0, edge)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(pos, size * 1.6, size * 1.6)

    @staticmethod
    def _paint_trail(p: QPainter, trail: LaserTrail, alpha: float) -> None:
        if alpha <= 0 or not trail.points:
            return
        path = QPainterPath(trail.points[0])
        for pt in trail.points[1:]:
            path.lineTo(pt)
        if len(trail.points) == 1:
            path.lineTo(trail.points[0] + QPointF(0.01, 0))
        glow = QColor(trail.color)
        glow.setAlphaF(0.30 * alpha)
        core = QColor(trail.color).lighter(130)
        core.setAlphaF(alpha)
        for col, width in ((glow, trail.size * 1.6), (core, max(2.0, trail.size * 0.45))):
            p.setPen(QPen(col, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

    def _effect_rect(self, pos: QPointF | None) -> QRect:
        if pos is None:
            return QRect()
        c = self.ctrl
        r = HALO_RADIUS + 4
        if c.spotlight:
            r = max(r, c.spotlight_radius * (SPOTLIGHT_RECT_W + 0.1 if c.spotlight_shape == "rect" else 1) + 4)
        if c.tool == Tool.LASER:
            r = max(r, c.size_for(Tool.LASER) * 1.6 + 4)
        return QRectF(pos.x() - r, pos.y() - r, 2 * r, 2 * r).toAlignedRect()

    def effects_tick(self, now: float, gpos: QPoint, clicks: list[str]) -> bool:
        """Llamado ~60 veces por segundo mientras haya efectos. Devuelve True si sigue animando."""
        local = QPointF(self.ov.mapFromGlobal(gpos))
        inside = self.ov.rect().contains(local.toPoint())
        new = local if inside else None
        old = self._cursor_view
        moved = (old is None) != (new is None) or (old is not None and new is not None and old != new)
        if moved:
            self._cursor_view = new
            if self.ctrl.spotlight and ((old is None) != (new is None)):
                self.ov.update()  # entra o sale de esta pantalla: cambia toda la oscuridad
            else:
                self.ov.update(self._effect_rect(old).united(self._effect_rect(new)))
        if self.ctrl.highlight and inside:
            for kind in clicks:
                color = QColor(230, 50, 50) if kind == "left" else QColor(50, 120, 240)
                self._ripples.append((QPointF(local), now, color))
        for pos, t0, _ in self._ripples:
            self.ov.update(QRectF(pos.x() - 42, pos.y() - 42, 84, 84).toAlignedRect())
        self._ripples = [r for r in self._ripples if now - r[1] < RIPPLE_MS]
        if self._keys:
            self.ov.update(self._keys_rect())
            self._keys = [k for k in self._keys if self._key_alpha(k[1], now) > 0]
        alive = []
        for trail in self._trails:
            self.ov.update(trail.rect().toAlignedRect())
            if trail.alpha(now) > 0:
                alive.append(trail)
        self._trails = alive
        return bool(self._ripples or self._trails or self._laser or self._keys)

    def clear_ripples(self) -> None:
        self._ripples.clear()
        self.ov.update()

    def clear_keys(self) -> None:
        self._keys.clear()
        self.ov.update()

    @property
    def keys_shown(self) -> list[str]:
        return [label + (f"  ×{count}" if count > 1 else "") for label, _t, count in self._keys]

    def _laser_press(self, view_pos: QPointF) -> None:
        c = self.ctrl
        self._laser = LaserTrail(view_pos, c.color, float(c.size_for(Tool.LASER)))
        self.ov.update(self._laser.rect().toAlignedRect())
        c.ensure_ticking()

    def _laser_move(self, view_pos: QPointF) -> None:
        trail = self._laser
        if trail is None:
            return
        last = trail.points[-1]
        if math.hypot(view_pos.x() - last.x(), view_pos.y() - last.y()) >= 1.0:
            old = trail.rect()
            trail.add(view_pos)
            self.ov.update(old.united(trail.rect()).toAlignedRect())

    def _laser_release(self) -> None:
        if self._laser is not None:
            self._laser.released = now_ms()
            self._trails.append(self._laser)
            self._laser = None
            self.ctrl.ensure_ticking()
