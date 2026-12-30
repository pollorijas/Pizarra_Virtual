"""Lo que se está haciendo con la herramienta elegida: empezar, seguir, confirmar o descartar."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt

from . import render, shape_recognition
from .items import CoverItem, DeleteItem, NoteItem, ShapeItem, TextEditItem, TextItem
from .overlay_part import OverlayPart
from .tools import GUIDED_TOOLS, NOTE_TEXT_RGBA, RECOGNIZABLE_TOOLS, SHAPE_TOOLS, Tool

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


# Estabilizador de la pluma: fracción del movimiento que se aplica en cada evento.
_PEN_SMOOTHING_MOUSE = 0.45
_PEN_SMOOTHING_TABLET = 0.65
COVER_MIN = 8                     # lado mínimo (px) de una zona tapada; menos es un clic


class CurrentItem(OverlayPart):
    """El elemento en curso (trazo, figura, texto, sello o zona tapada) desde que se pulsa hasta que se suelta."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self._shape: ShapeItem | None = None
        self._press_stamp = None  # (sello puesto al pulsar, rehacer de antes): un gesto lo retira
        # Zona tapada en curso (herramienta «Tapar zona»)
        self._cover_from: QPointF | None = None
        self._cover_hit: str | None = None  # uid de la zona tapada donde empezó el clic
        self._cover: CoverItem | None = None  # vista previa mientras se arrastra
        self._guide = None
        self._guided = False  # el trazo en curso lo guía un instrumento (no se «reconoce» como figura)

    def _begin(self, pos: QPointF, pressure: float | None, t: int, eraser: bool = False,
               eraser_size: float | None = None) -> None:
        """Empieza un trazo, figura, texto… ``eraser_size`` (palma) fija el tamaño de esa goma."""
        if not self.ctrl.drawing:
            return
        if not eraser and self.ctrl.tool == Tool.SELECT:
            self.finish_current()
            self.ov._sel_press(pos)
            return
        if not eraser and self.ctrl.tool in (Tool.TEXT, Tool.NOTE) and self.ov._text is not None \
                and render.text_hit_rect(self.ov._text).contains(pos):
            # Clic dentro del texto que se está escribiendo: mueve el cursor (o arrastra el texto).
            self.ov._caret = render.text_index_at(self.ov._text, pos)
            self.ov._text_drag = (QPointF(pos), self.ov._text.x, self.ov._text.y)
            self.ov._caret_on = True
            self.ov.update(self.ov._view_rect(render.item_rect(self.ov._text)))
            return
        self.finish_current()
        c = self.ctrl
        tool = Tool.ERASER if eraser else c.tool
        size = float(eraser_size if eraser and eraser_size is not None else c.size_for(tool))
        opacity = c.opacity_for(tool) / 100.0
        rgba = c.color.getRgb()
        if tool == Tool.STAMP:
            item = c.make_stamp(pos.x(), pos.y())
            self.ov.apply_item(item, update=False)
            self._press_stamp = (item, list(c.redo_stack))
            c.push(self.ov.key, item)
            self.ov.update(self.ov._view_rect(render.item_rect(item)))
            if item.kind == "number":
                c.refresh_cursor(self.ov)  # el cursor pasa a mostrar el número siguiente
            return
        if tool == Tool.COVER:
            hit = self.cover_at(pos)
            self._cover_from = QPointF(pos)
            self._cover_hit = hit.uid if hit is not None else None
            self._cover = None
            return
        if tool in SHAPE_TOOLS:
            self._shape = ShapeItem(tool, rgba, size, opacity, pos.x(), pos.y(), pos.x(), pos.y(),
                                    filled=c.fill_shapes)
            return
        if tool in (Tool.TEXT, Tool.NOTE):
            hit = self.ov.text_at(pos)
            if hit is not None:
                self.ov._open_text(hit, pos)
                return
            if tool == Tool.NOTE:  # la esquina superior izquierda de la nota queda donde se hizo clic
                pad = max(8.0, size * 0.5)
                self.ov._text = NoteItem(NOTE_TEXT_RGBA, size, 1.0, pos.x() + pad, pos.y() + pad, "", c.text_bold,
                                         color=c.note_rgba)
            else:
                fm_height = size * 1.33
                self.ov._text = TextItem(rgba, size, opacity, pos.x(), pos.y() - fm_height / 2, "", c.text_bold)
            self.ov._caret = 0
            self.ov._edit_uid = self.ov._edit_orig = None
            self.ov._text_drag = None
            self.ov._caret_on = True
            self.ov._caret_timer.start()
            self.ov._render_text_preview()
            c.begin_text_edit(self.ov)
            return
        if tool in GUIDED_TOOLS:  # junto al borde de la regla o del transportador: el trazo lo sigue
            self._guide = self.ov.guide_at(pos, size)
            if self._guide is not None:
                self._guided = True
                pos = self._guide(pos)
        self.ov._start_stroke(tool, rgba, size, opacity, pos, pressure, t)

    def _move(self, pos: QPointF, pressure: float | None, t: int, modifiers) -> None:
        if self.ov._sel_mode is not None:
            self.ov._sel_drag(pos, modifiers)
            return
        if self._cover_from is not None:
            rect = QRectF(self._cover_from, pos).normalized()
            old = QRectF(self.ov._layer_rect)
            self.ov._clear_layer()
            if rect.width() >= COVER_MIN and rect.height() >= COVER_MIN:
                self._cover = CoverItem(rect.x(), rect.y(), rect.width(), rect.height())
                p = self.ov._painter(self.ov.layer)
                render.draw_cover(p, self._cover)
                p.end()
                self.ov._layer_rect = render.item_rect(self._cover)
            else:
                self._cover = None
            self.ov.update(self.ov._view_rect(old.united(self.ov._layer_rect)))
            return
        if self.ov._text is not None and self.ov._text_drag is not None:
            start, x0, y0 = self.ov._text_drag
            dx, dy = pos.x() - start.x(), pos.y() - start.y()
            moved = abs(self.ov._text.x - x0) > 0 or abs(self.ov._text.y - y0) > 0
            if moved or math.hypot(dx, dy) >= 4:  # umbral: un clic con temblor no mueve el texto
                self.ov._text.x, self.ov._text.y = x0 + dx, y0 + dy
                self.ov._render_text_preview()
            return
        if self.ov._stroke is not None:
            if self.ov._stroke.tool == Tool.PEN:
                # Estabilizador: suaviza el temblor del ratón/lápiz sin perder precisión.
                k = _PEN_SMOOTHING_TABLET if pressure is not None else _PEN_SMOOTHING_MOUSE
                self.ov._smooth = QPointF(self.ov._smooth.x() + (pos.x() - self.ov._smooth.x()) * k,
                                          self.ov._smooth.y() + (pos.y() - self.ov._smooth.y()) * k)
                pos = self.ov._smooth
            if self._guide is not None:
                pos = self._guide(pos)
            self.ov._add_point(pos, pressure, t)
        elif self._shape is not None:
            sh = self._shape
            old = render.shape_rect(sh)
            x2, y2 = pos.x(), pos.y()
            if modifiers & Qt.KeyboardModifier.ShiftModifier:
                x2, y2 = render.constrain_shape(sh.tool, sh.x1, sh.y1, x2, y2)
            sh.x2, sh.y2 = x2, y2
            self.ov._clear_layer()
            p = self.ov._painter(self.ov.layer)
            render.draw_shape(p, sh)
            p.end()
            new = render.shape_rect(sh)
            self.ov._layer_rect = new
            self.ov.update(self.ov._view_rect(old.united(new)))

    def _release(self, pos: QPointF, pressure: float | None, t: int, modifiers) -> None:
        if self.ov._sel_mode is not None:
            self.ov._sel_finish(pos, modifiers)
            return
        if self._shape is not None or self._cover_from is not None:
            self._move(pos, pressure, t, modifiers)
        elif self.ov._stroke is not None and self.ov._stroke.tool == Tool.PEN:
            # El trazo termina exactamente donde se levantó la pluma.
            if self._guide is not None:
                pos = self._guide(pos)
            last = self.ov._stroke.points[-1]
            if math.hypot(pos.x() - last[0], pos.y() - last[1]) >= 0.5:
                self.ov._add_point(pos, pressure, t, force=True)
        self.ov._text_drag = None
        if self.ov._text is None:  # el texto sigue en edición tras soltar el clic
            self.finish_current()

    def finish_current(self) -> None:
        """Confirma el trazo, figura o texto en curso y lo añade al historial."""
        self.ov._laser_release()
        if self.ov._inst is not None:
            if self.ov._inst.dragging == "draw" and abs(self.ov._inst.sweep) < 0.5 and self.ov._stroke is not None:
                # Clic en la punta del lápiz sin girarla: no queda un punto suelto en el dibujo
                self.ov._stroke = self.ov._state = None
                self.ov._clear_layer()
            self.ov._inst.release()
            self.ov._inst = None
            self.ov.update()
        guided, self._guided, self._guide = self._guided, False, None
        if self.ov._stroke is not None:
            item = self.ov._stroke
            self.ov._stroke = None
            if self.ctrl.recognize_shapes and item.tool in RECOGNIZABLE_TOOLS and not guided:
                shape = shape_recognition.recognize(item)
                if shape is not None:  # «Formas perfectas»: el trazo se sustituye por la figura
                    old = QRectF(self.ov._layer_rect)
                    self.ov._clear_layer()
                    self.ov.apply_item(shape, update=False)
                    self.ctrl.push(self.ov.key, shape)
                    self.ov.update(self.ov._view_rect(old.united(render.item_rect(shape))))
                    self.ov._state = None
                    return
            if item.tool == Tool.PEN:
                # Afinado final + re-render completo como un único contorno limpio.
                render.finalize_pen(item)
                self.ov._clear_layer()
                p = self.ov._painter(self.ov.layer)
                render.draw_stroke(p, item)
                p.end()
                self.ov._layer_rect = render.stroke_rect(item)
            if item.tool != Tool.ERASER:
                self.ov._composite_layer(item.opacity)
                self.ov._clear_layer()
            self.ctrl.push(self.ov.key, item)
            self.ov.update()
        elif self._shape is not None:
            sh = self._shape
            self._shape = None
            self.ov._clear_layer()
            if math.hypot(sh.x2 - sh.x1, sh.y2 - sh.y1) >= 2 / self.ov.zoom_factor:
                self.ov.apply_item(sh, update=False)
                self.ctrl.push(self.ov.key, sh)
            self.ov.update()
        elif self.ov._text is not None:
            item, uid, orig = self.ov._text, self.ov._edit_uid, self.ov._edit_orig
            self.ov._text = None
            self.ov._edit_uid = self.ov._edit_orig = None
            self.ov._text_drag = None
            self.ov._caret_timer.stop()
            self.ov._clear_layer()
            if uid is None:  # texto nuevo
                if item.text.strip():
                    self.ov.apply_item(item, update=False)
                    self.ctrl.push(self.ov.key, item)
            else:  # texto ya escrito: la edición queda en el historial (se puede deshacer)
                if item != orig:
                    self.ctrl.push(self.ov.key, TextEditItem(uid, item))
                self.ov.rebuild()
            self.ov.update()
            self.ctrl.end_text_edit(self.ov)
        elif self._cover_from is not None:
            cover, hit = self._cover, self._cover_hit
            self._cover_from = self._cover = self._cover_hit = None
            self.ov._clear_layer()
            if cover is not None:  # se arrastró: zona tapada nueva
                self.ov.apply_item(cover, update=False)
                self.ctrl.push(self.ov.key, cover)
            elif hit is not None:  # clic sobre una zona tapada: se descubre (se puede deshacer)
                self.ctrl.push(self.ov.key, DeleteItem([hit]))
                self.ov.rebuild()
            self.ov.update()
        self.ov._state = None

    def cover_at(self, pos: QPointF) -> CoverItem | None:
        """La zona tapada visible (la de más arriba) bajo un punto, o None."""
        for _idx, item, later in reversed(self.ov.selectable_items()):
            if isinstance(item, CoverItem) and render.cover_rect(item).contains(pos) \
                    and render.ink_near(item, later, pos, 2.0):
                return item
        return None

    def cancel_current(self) -> None:
        """Descarta el elemento en curso (la goma ya aplicada se conserva en el historial)."""
        if self.ov._stroke is not None and self.ov._stroke.tool == Tool.ERASER:
            self.finish_current()
            return
        editing_text = self.ov._text is not None
        reopened = self.ov._edit_uid is not None
        if self.ov._inst is not None:
            self.ov._inst.cancel()  # vuelve a donde estaba (p. ej. al apoyar un segundo dedo o la palma)
            self.ov._inst = None
        self._guide, self._guided = None, False
        self.ov._stroke = None
        self._shape = None
        self.ov._text = None
        self._cover_from = self._cover = self._cover_hit = None
        self.ov._edit_uid = self.ov._edit_orig = None
        self.ov._text_drag = None
        self.ov._caret_timer.stop()
        self.ov._state = None
        self.ov._clear_layer()
        if reopened:
            self.ov.rebuild()  # vuelve a mostrar el texto tal como estaba
        self.ov.update()
        if editing_text:
            self.ctrl.end_text_edit(self.ov)

    @property
    def busy(self) -> bool:
        return self.ov._text is not None or self.drawing_busy

    @property
    def drawing_busy(self) -> bool:
        """Se está trazando algo con el ratón, el dedo o la pluma (sin contar un texto abierto)."""
        return (self.ov._stroke is not None or self._shape is not None or self._cover_from is not None
                or self.ov._inst is not None)
