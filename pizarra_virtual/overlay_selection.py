"""Herramienta «Seleccionar»: elegir elementos (clic o lazo), moverlos y cambiarles el tamaño."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from . import render
from .items import ClearItem, StrokeItem, TransformItem, transformed
from .overlay_part import TRANSPARENT, OverlayPart

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


def _in_lasso(item, poly: QPolygonF) -> bool:
    """¿Queda el elemento dentro del lazo? (trazos: la mayoría de sus puntos; el resto: su centro)."""
    fill = Qt.FillRule.OddEvenFill
    if isinstance(item, StrokeItem) and item.points:
        inside = sum(poly.containsPoint(QPointF(x, y), fill) for x, y, _w in item.points)
        return inside >= len(item.points) * 0.6
    return poly.containsPoint(render.item_rect(item).center(), fill)


class Selector(OverlayPart):
    """Lo seleccionado en una pantalla y su arrastre en curso."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        # Selección (herramienta Seleccionar)
        self.selection: list[str] = []  # uids seleccionados
        self._sel_mode: str | None = None  # "move", "scale" o "lasso" mientras se arrastra
        self._sel_start = QPointF()
        self._sel_box = QRectF()  # recuadro de la selección al empezar a arrastrar
        self._sel_t = (0.0, 0.0, 1.0)  # (dx, dy, escala) del arrastre en curso
        self._lasso: list[QPointF] = []
        self._sel_img: QImage | None = None  # vista previa de lo que se mueve
        self._sel_items: list = []  # lo seleccionado, mientras se arrastra

    def selected_items(self) -> list:
        chosen = set(self.selection)
        return [i for i in self.ctrl.items_for(self.ov.key) if getattr(i, "uid", None) in chosen]

    @staticmethod
    def items_rect(items) -> QRectF:
        rect = QRectF()
        for it in items:
            rect = rect.united(render.item_rect(it))
        return rect

    def _handle_rect(self, box: QRectF) -> QRectF:
        h = 16.0 * self.ctrl.touch_scale / max(self.ov.zoom_factor, 0.01)
        return QRectF(box.right() - h / 2, box.bottom() - h / 2, h, h)

    def selectable_items(self) -> list[tuple[int, object, list | None]]:
        """(índice, elemento, gomas posteriores) de lo que se ve y se puede seleccionar."""
        items = self.ctrl.items_for(self.ov.key)
        out = []
        later: list = []  # gomas posteriores, recorriendo desde el final (una sola pasada)
        snap: list = []   # copia de ``later``: solo se rehace cuando aparece otra goma
        for idx in range(len(items) - 1, -1, -1):
            item = items[idx]
            if isinstance(item, ClearItem):
                break  # lo anterior a un «Borrar todo» no se ve
            if render.is_eraser(item):
                later.append(item)
                snap = list(later)
            elif getattr(item, "uid", None):
                out.append((idx, item, snap))
        out.reverse()
        return out

    def item_at(self, pos: QPointF):
        """El elemento visible (el de más arriba) cuya tinta está bajo el punto, o None."""
        radius = max(4.0, 8.0 / max(self.ov.zoom_factor, 0.01))
        for _idx, item, later in reversed(self.selectable_items()):
            if render.item_rect(item).adjusted(-radius, -radius, radius, radius).contains(pos) \
                    and render.ink_near(item, later, pos, radius):
                return item
        return None

    def set_selection(self, uids) -> None:
        self.selection = list(uids)
        self.ov.update()
        self.ctrl.selection_changed()

    def _cancel_sel_drag(self, rebuild: bool = True) -> None:
        """Deja de mover la selección (o de trazar el lazo): lo seleccionado vuelve a su sitio."""
        self._sel_mode = None
        self._lasso = []
        self._sel_items = []
        if self._sel_img is not None:
            self._sel_img = None
            if rebuild:
                self.ov.rebuild()
        self.ov.update()

    def clear_selection(self) -> None:
        if self.selection or self._lasso or self._sel_img is not None:
            self._sel_mode = None
            self._lasso = []
            had_preview = self._sel_img is not None
            self._sel_img = None
            self.selection = []
            if had_preview:
                self.ov.rebuild()
            self.ov.update()
            self.ctrl.selection_changed()

    def select_all(self) -> None:
        self.set_selection([item.uid for _i, item, later in self.selectable_items()
                            if render.item_visible(item, later)])

    def _sel_press(self, pos: QPointF) -> None:
        box = self.items_rect(self.selected_items()) if self.selection else QRectF()
        if self.selection and self._handle_rect(box).contains(pos):
            self._sel_mode = "scale"
        elif self.selection and box.contains(pos):
            self._sel_mode = "move"
        else:
            hit = self.item_at(pos)
            if hit is not None:
                self.set_selection([hit.uid])
                box = self.items_rect(self.selected_items())
                self._sel_mode = "move"
            else:
                self.set_selection([])
                self._sel_mode = "lasso"
                self._lasso = [QPointF(pos)]
                return
        self._sel_start = QPointF(pos)
        self._sel_box = QRectF(box)
        self._sel_t = (0.0, 0.0, 1.0)
        self._sel_items = self.selected_items()  # (no cambian mientras se arrastran)
        # Lo seleccionado se oculta del lienzo y se dibuja aparte mientras se arrastra
        self._sel_img = QImage(self.ov.canvas.size(), QImage.Format.Format_ARGB32_Premultiplied)
        self._sel_img.setDevicePixelRatio(self.ov.canvas.devicePixelRatio())
        self._sel_img.fill(TRANSPARENT)
        self.ov.rebuild()
        self._render_sel_preview()

    def _sel_transform(self) -> tuple[float, float, float, float, float]:
        dx, dy, s = self._sel_t
        return dx, dy, s, self._sel_box.left(), self._sel_box.top()

    def _render_sel_preview(self) -> None:
        if self._sel_img is None:
            return
        self._sel_img.fill(TRANSPARENT)
        dx, dy, s, ox, oy = self._sel_transform()
        for item in self._sel_items:
            render.apply_item_to_canvas(self._sel_img, self.ov.layer, transformed(item, dx, dy, s, ox, oy))
        self.ov.update()

    def _sel_drag(self, pos: QPointF, modifiers) -> None:
        if self._sel_mode == "lasso":
            if not self._lasso or math.hypot(pos.x() - self._lasso[-1].x(), pos.y() - self._lasso[-1].y()) >= 2:
                self._lasso.append(QPointF(pos))
                self.ov.update()
            return
        if self._sel_mode == "move":
            dx, dy = pos.x() - self._sel_start.x(), pos.y() - self._sel_start.y()
            if modifiers & Qt.KeyboardModifier.ShiftModifier:  # Mayús: solo en horizontal o vertical
                if abs(dx) >= abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            self._sel_t = (dx, dy, 1.0)
        elif self._sel_mode == "scale":
            o = self._sel_box.topLeft()
            c = self._sel_box.bottomRight()
            vx, vy = c.x() - o.x(), c.y() - o.y()
            d2 = vx * vx + vy * vy
            if d2 > 1:
                s = ((pos.x() - o.x()) * vx + (pos.y() - o.y()) * vy) / d2
                self._sel_t = (0.0, 0.0, max(0.1, min(10.0, s)))
        self._render_sel_preview()

    def _sel_finish(self, pos: QPointF, modifiers) -> None:
        mode, self._sel_mode = self._sel_mode, None
        if mode == "lasso":
            poly = QPolygonF(self._lasso)
            self._lasso = []
            if len(poly) >= 3 and poly.boundingRect().width() + poly.boundingRect().height() > 8:
                self.set_selection([item.uid for _i, item, later in self.selectable_items()
                                    if _in_lasso(item, poly) and render.item_visible(item, later)])
            self.ov.update()
            return
        self._sel_drag(pos, modifiers)
        dx, dy, s, ox, oy = self._sel_transform()
        self._sel_img = None
        self._sel_items = []
        if math.hypot(dx, dy) >= 1.0 or abs(s - 1.0) > 1e-3:
            self.ctrl.push(self.ov.key, TransformItem(list(self.selection), dx, dy, s, ox, oy))
        self.ov.rebuild()
        self.ctrl.selection_changed()

    def _paint_selection(self, p: QPainter) -> None:
        p.save()
        pen = QPen(QColor(30, 136, 229, 230), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self._lasso:
            p.drawPolyline(QPolygonF(self._lasso))
        if self.selection:
            if self._sel_mode in ("move", "scale"):
                dx, dy, s, ox, oy = self._sel_transform()
                b = self._sel_box
                box = QRectF(ox + (b.left() - ox) * s + dx, oy + (b.top() - oy) * s + dy, b.width() * s, b.height() * s)
            else:
                box = self.items_rect(self.selected_items())
            if not box.isEmpty():
                p.drawRect(box)
                p.setPen(QPen(QColor(255, 255, 255), 1.5))
                p.setBrush(QColor(30, 136, 229))
                p.drawRect(self._handle_rect(box))
        p.restore()
