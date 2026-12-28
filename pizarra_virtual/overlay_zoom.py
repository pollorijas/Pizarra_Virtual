"""Modo zoom: una captura congelada de la pantalla, ampliada, y el paso de coordenadas entre ventana y lienzo."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRect, QRectF, QTimer
from PySide6.QtGui import QColor, QImage, QPainter

from .overlay_part import OverlayPart, new_image

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


ZOOM_DEFAULT = 2.0
ZOOM_MIN = 1.0
ZOOM_MAX = 10.0
_ZOOM_HINT_MS = 2500


class Zoom(OverlayPart):
    """El aumento, qué parte se ve y cómo se mueve la vista."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        # Zoom
        self._zoom_img: QImage | None = None
        self._zoom = 1.0
        self._zoom_tl = QPointF(0, 0)
        self._pan_from: tuple[QPointF, QPointF] | None = None
        self._zoom_hint = False
        self._hint_timer = QTimer(self)
        self._hint_timer.setSingleShot(True)
        self._hint_timer.timeout.connect(self._hide_zoom_hint)

    @property
    def zoom_active(self) -> bool:
        return self._zoom_img is not None

    @property
    def zoom_factor(self) -> float:
        return self._zoom if self.zoom_active else 1.0

    def start_zoom(self, screenshot: QImage, anchor: QPointF, factor: float = ZOOM_DEFAULT) -> None:
        """Muestra ``screenshot`` (la pantalla sin la pizarra) ampliada alrededor de ``anchor``."""
        self.ov.finish_current()
        self._zoom_img = screenshot
        self._zoom = 1.0
        self._zoom_tl = QPointF(0, 0)
        self.set_zoom(factor, anchor)

    def end_zoom(self) -> None:
        if not self.zoom_active:
            return
        self.ov.finish_current()
        self._zoom_img = None
        self._zoom = 1.0
        self._zoom_tl = QPointF(0, 0)
        self._pan_from = None
        self._zoom_hint = False
        self._hint_timer.stop()
        self.ctrl.refresh_cursor(self.ov)
        self.ov.update()

    def set_zoom(self, factor: float, anchor: QPointF) -> None:
        """Cambia el aumento manteniendo fijo el punto de la pantalla que hay bajo ``anchor``."""
        if not self.zoom_active:
            return
        target = self.to_canvas(anchor)
        self._zoom = max(ZOOM_MIN, min(ZOOM_MAX, factor))
        self._zoom_tl = QPointF(target.x() - anchor.x() / self._zoom, target.y() - anchor.y() / self._zoom)
        self._clamp_zoom()
        self._show_zoom_hint()
        self.ctrl.refresh_cursor(self.ov)
        self.ctrl.zoom_changed(self.ov)
        self.ov.update()

    def _clamp_zoom(self) -> None:
        if not self.zoom_active:
            return
        max_x = max(0.0, self.ov.width() - self.ov.width() / self._zoom)
        max_y = max(0.0, self.ov.height() - self.ov.height() / self._zoom)
        self._zoom_tl = QPointF(min(max(self._zoom_tl.x(), 0.0), max_x), min(max(self._zoom_tl.y(), 0.0), max_y))

    def _show_zoom_hint(self) -> None:
        self._zoom_hint = True
        self._hint_timer.start(_ZOOM_HINT_MS)

    def _hide_zoom_hint(self) -> None:
        self._zoom_hint = False
        self.ov.update()

    def to_canvas(self, pos: QPointF) -> QPointF:
        """Coordenadas de la ventana → coordenadas reales de la pantalla (lienzo)."""
        if not self.zoom_active:
            return QPointF(pos)
        return QPointF(self._zoom_tl.x() + pos.x() / self._zoom, self._zoom_tl.y() + pos.y() / self._zoom)

    def _view_rect(self, rect: QRectF) -> QRect:
        """Rectángulo del lienzo → rectángulo de la ventana (para repintar solo lo necesario)."""
        if not self.zoom_active:
            return rect.toAlignedRect()
        z = self._zoom
        r = QRectF((rect.x() - self._zoom_tl.x()) * z, (rect.y() - self._zoom_tl.y()) * z,
                   rect.width() * z, rect.height() * z)
        return r.toAlignedRect().adjusted(-2, -2, 2, 2)

    def render_view(self, with_drawing: bool = True) -> QImage:
        """Imagen (píxeles físicos, dpr 1) de lo que se ve en modo zoom; se usa para las capturas.
        Sin zoom no hay nada que componer aquí (la pantalla se captura aparte): imagen nula."""
        if not self.zoom_active:
            return QImage()
        img = new_image(self.ov.canvas.size(), self.ov._dpr or 1.0)
        p = QPainter(img)
        self._paint_zoomed(p, QRectF(0, 0, self.ov.width(), self.ov.height()), with_drawing, hint=False)
        p.end()
        img.setDevicePixelRatio(1.0)
        return img

    def _paint_zoomed(self, p: QPainter, rect: QRectF, with_drawing: bool, hint: bool) -> None:
        w, h = float(self.ov.width()), float(self.ov.height())
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(rect, QColor(0, 0, 0))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.save()
        p.scale(self._zoom, self._zoom)
        p.translate(-self._zoom_tl.x(), -self._zoom_tl.y())
        img = self._zoom_img
        p.drawImage(QRectF(0, 0, w, h), img, QRectF(0, 0, img.width(), img.height()))
        bg = self.ctrl.background_color(interactive=False)
        if bg.alpha() > 0:
            p.fillRect(QRectF(0, 0, w, h), bg)
        pattern = self.ov.pattern_image()
        if pattern is not None:
            p.drawImage(QPointF(0, 0), pattern)
        if with_drawing:
            self.ov._draw_drawing(p)
        p.restore()
        if hint:
            self._paint_zoom_hint(p)

    def _paint_zoom_hint(self, p: QPainter) -> None:
        text = (f"Zoom {self._zoom:.1f}×   ·   rueda: acercar/alejar   ·   "
                "clic derecho y arrastrar: mover   ·   Esc: salir")
        self.ov._paint_banner(p, text)

    def _pan_to(self, view: QPointF) -> None:
        start, tl = self._pan_from
        delta = view - start
        self._zoom_tl = QPointF(tl.x() - delta.x() / self._zoom, tl.y() - delta.y() / self._zoom)
        self._clamp_zoom()
        self.ov.update()

    def _end_pan(self) -> None:
        if self._pan_from is not None:
            self._pan_from = None
            self.ctrl.refresh_cursor(self.ov)

    def _touch_pinch(self, g: dict, down) -> None:
        """Con el zoom activo, dos dedos acercan/alejan (pellizcar) y desplazan la vista."""
        a, b = QPointF(down[0].position()), QPointF(down[1].position())
        center = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        dist = max(1.0, math.hypot(a.x() - b.x(), a.y() - b.y()))
        if g["zoom0"] is None:
            g["zoom0"] = (self._zoom, dist, self.to_canvas(center))
            return
        z0, d0, anchor = g["zoom0"]
        self._zoom = max(ZOOM_MIN, min(ZOOM_MAX, z0 * dist / d0))
        if abs(self._zoom / z0 - 1.0) > 0.02:
            g["pinched"] = True  # (ya no cuenta como un toque con dos dedos)
        self._zoom_tl = QPointF(anchor.x() - center.x() / self._zoom, anchor.y() - center.y() / self._zoom)
        self._clamp_zoom()
        self._show_zoom_hint()
        self.ctrl.refresh_cursor(self.ov)  # (el cursor tiene el tamaño del trazo con este aumento)
        self.ctrl.zoom_changed(self.ov)
        self.ov.update()
