"""Lienzo de una pantalla: la imagen con lo dibujado, la capa de lo que se está haciendo y la pauta."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter

from . import render
from .overlay_part import TRANSPARENT, OverlayPart, new_image

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


CHECKPOINT_BEHIND = 24  # el punto de control del lienzo queda unos elementos antes del final...
CHECKPOINT_MIN = 40     # ...y solo se usa con historiales largos


def _same_item(a, b) -> bool:
    """¿Es el mismo elemento ya dibujado? (resolver el historial crea copias de lo editado)"""
    return a is b or (type(a) is type(b) and a == b and getattr(a, "mask", None) == getattr(b, "mask", None))


class Canvas(OverlayPart):
    """Las imágenes en memoria de una superposición y cómo se rehacen a partir del historial."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self.canvas = QImage()
        self.layer = QImage()
        self._dpr = 0.0
        self._layer_rect = QRectF()
        self._pattern_img: QImage | None = None
        self._pattern_key = None
        self._checkpoint: tuple[list, QImage] | None = None  # (elementos ya dibujados, lienzo)

    def rebuild(self) -> None:
        """Vuelve a dibujar el lienzo completo a partir del historial de la página actual."""
        if self.canvas.isNull():
            return
        self._clear_layer()
        hidden = set(self.ov.selection) if self.ov._sel_img is not None else set()
        if self.ov._edit_uid is not None:
            hidden.add(self.ov._edit_uid)
        items = self.ctrl.items_for(self.ov.key, exclude_uid=hidden)
        # Punto de control: el lienzo con los primeros elementos ya dibujados. Si siguen siendo
        # los mismos (deshacer, rehacer, editar algo reciente) solo se redibuja lo posterior.
        start = 0
        cp = self._checkpoint
        if cp is not None and len(cp[0]) <= len(items) and all(_same_item(a, b) for a, b in zip(cp[0], items)):
            p = QPainter(self.canvas)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.drawImage(QPointF(0, 0), cp[1])
            p.end()
            start = len(cp[0])
        else:
            self.canvas.fill(TRANSPARENT)
            cp = self._checkpoint = None
        mark = len(items) - CHECKPOINT_BEHIND
        if mark < CHECKPOINT_MIN or (cp is not None and mark - start < CHECKPOINT_BEHIND):
            mark = -1  # pocos elementos, o el punto de control actual ya está cerca del final
        for i in range(start, len(items)):
            render.apply_item_to_canvas(self.canvas, self.layer, items[i])
            if i + 1 == mark:
                self._checkpoint = (items[:mark], self.canvas.copy())
        if self.ov._text is not None:  # el texto en edición se dibuja aparte, en la capa
            self.ov._render_text_preview()
        self.ov.update()

    def apply_item(self, item, update: bool = True) -> None:
        if self.canvas.isNull():
            return
        self._clear_layer()
        render.apply_item_to_canvas(self.canvas, self.layer, item)
        if update:
            self.ov.update()

    @staticmethod
    def _painter(img: QImage) -> QPainter:
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        return p

    def _clear_layer(self) -> None:
        if self._layer_rect.isEmpty() or self.layer.isNull():
            self._layer_rect = QRectF()
            return
        p = QPainter(self.layer)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.fillRect(self._layer_rect.adjusted(-2, -2, 2, 2), TRANSPARENT)
        p.end()
        self._layer_rect = QRectF()

    def _composite_layer(self, opacity: float) -> None:
        if self._layer_rect.isEmpty():
            return
        p = QPainter(self.canvas)
        p.setClipRect(self._layer_rect.adjusted(-2, -2, 2, 2))
        p.setOpacity(max(0.0, min(1.0, opacity)))
        p.drawImage(QPointF(0, 0), self.layer)
        p.end()

    def pattern_image(self) -> QImage | None:
        """Pauta de la página actual, en caché (se regenera al cambiar de pauta, fondo o tamaño)."""
        pattern, bg = self.ctrl.pattern, self.ctrl.background
        if pattern == "none" or self.canvas.isNull():
            return None
        key = (pattern, bg, self.canvas.size().toTuple(), self._dpr)
        if key != self._pattern_key:
            img = new_image(self.canvas.size(), self._dpr)
            p = QPainter(img)
            render.draw_pattern(p, self.ov.width(), self.ov.height(), pattern, bg)
            p.end()
            self._pattern_img = img
            self._pattern_key = key
        return self._pattern_img
