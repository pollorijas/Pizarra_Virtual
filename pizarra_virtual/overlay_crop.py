"""Modo recorte: la pantalla congelada sobre la que se arrastra un rectángulo para recortar esa zona."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

from .overlay_part import OverlayPart

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


CROP_DIM = QColor(0, 0, 0, 120)


class Cropper(OverlayPart):
    """La pantalla congelada y el rectángulo elegido."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        # Recortar zona: pantalla congelada y rectángulo elegido
        self._crop_img: QImage | None = None
        self._crop_from: QPointF | None = None
        self._crop_rect = QRectF()

    @property
    def crop_active(self) -> bool:
        return self._crop_img is not None

    def start_crop(self, screenshot: QImage) -> None:
        """Muestra ``screenshot`` (la pantalla congelada) para elegir la zona que se recorta."""
        self.ov.finish_current()
        self.ov.reset_input()
        self._crop_img = screenshot
        self._crop_from = None
        self._crop_rect = QRectF()
        self.ov.setCursor(Qt.CursorShape.CrossCursor)
        self.ov.update()

    def end_crop(self) -> None:
        if not self.crop_active:
            return
        self._crop_img = None
        self._crop_from = None
        self._crop_rect = QRectF()
        self.ctrl.refresh_cursor(self.ov)
        self.ov.update()

    def crop_image(self, rect: QRectF) -> QImage:
        """La parte de la pantalla congelada que ocupa ``rect`` (coordenadas de la ventana)."""
        img = self._crop_img
        if img is None or rect.isEmpty():
            return QImage()
        sx, sy = img.width() / max(1, self.ov.width()), img.height() / max(1, self.ov.height())
        src = QRectF(rect.x() * sx, rect.y() * sy, rect.width() * sx, rect.height() * sy).toAlignedRect()
        out = img.copy(src.intersected(img.rect()))
        out.setDevicePixelRatio(1.0)
        return out

    def _crop_press(self, view: QPointF) -> None:
        self._crop_from = QPointF(view)
        self._crop_rect = QRectF()
        self.ov.update()

    def _crop_move(self, view: QPointF) -> None:
        if self._crop_from is None:
            return
        bounds = QRectF(0, 0, self.ov.width(), self.ov.height())
        self._crop_rect = QRectF(self._crop_from, view).normalized().intersected(bounds)
        self.ov.update()

    def _crop_release(self, view: QPointF) -> None:
        if self._crop_from is None:
            return
        self._crop_move(view)
        self._crop_from = None
        r = self._crop_rect
        if r.width() >= 4 and r.height() >= 4:
            self.ctrl.crop_finished(self.ov, QRectF(r))
        else:  # un clic sin arrastrar: se sigue esperando el rectángulo
            self._crop_rect = QRectF()
            self.ov.update()

    def _paint_crop(self, p: QPainter) -> None:
        full = QRectF(0, 0, self.ov.width(), self.ov.height())
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(full, self._crop_img, QRectF(self._crop_img.rect()))
        r = self._crop_rect
        dim = QPainterPath()
        dim.addRect(full)
        if not r.isEmpty():
            hole = QPainterPath()
            hole.addRect(r)
            dim = dim.subtracted(hole)
        p.fillPath(dim, CROP_DIM)
        if not r.isEmpty():
            p.setPen(QPen(QColor(255, 255, 255), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            pen = QPen(QColor(30, 136, 229), 1.0, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawRect(r)
            label = f"{round(r.width())} × {round(r.height())}"
            f = QFont(self.ov.font())
            f.setPointSizeF(9.5)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(label) + 14
            box = QRectF(r.left(), r.top() - 24 if r.top() >= 26 else r.bottom() + 4, tw, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 22, 26, 215))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QColor(255, 255, 255))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        self.ov._paint_banner(p, "Arrastra para elegir la zona que quieres recortar   ·   "
                              "Esc o clic derecho: cancelar")
