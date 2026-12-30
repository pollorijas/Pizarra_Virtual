"""Escribir en la pizarra: el texto o la nota que se está editando, su cursor y sus teclas."""
from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QGuiApplication

from . import render
from .items import NoteItem, TextEditItem, TextItem, transformed
from .overlay_part import OverlayPart

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay


CARET_BLINK_MS = 530


class TextEditor(OverlayPart):
    """El texto abierto en una pantalla (nuevo o ya escrito) hasta que se confirma o se descarta."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self._text: TextItem | None = None
        self._caret = 0  # posición del cursor dentro del texto en edición
        self._edit_uid: str | None = None  # uid del texto ya escrito que se está editando
        self._edit_orig: TextItem | None = None
        self._edit_erasers: list = []
        self._text_drag: tuple[QPointF, float, float] | None = None  # (inicio, x, y) al arrastrar un texto
        # Texto: cursor parpadeante
        self._caret_on = True
        self._caret_timer = QTimer(self)
        self._caret_timer.setInterval(CARET_BLINK_MS)
        self._caret_timer.timeout.connect(self._blink_caret)

    def text_in_progress(self):
        """Lo que quedaría en el historial si el texto que se está escribiendo terminara ahora (o None)."""
        if self._text is None:
            return None
        item = dataclasses.replace(self._text)
        if self._edit_uid is not None:
            return TextEditItem(self._edit_uid, item) if item != self._edit_orig else None
        return item if item.text.strip() else None

    @property
    def editing_text(self) -> TextItem | None:
        return self._text

    def text_at(self, pos: QPointF) -> TextItem | None:
        """El texto ya escrito (el de más arriba) cuya tinta visible está bajo un punto, o None.

        Solo cuenta lo que se ve: un texto borrado con la goma o con «Borrar todo» no se abre.
        """
        items = self.ctrl.items_for(self.ov.key)
        for idx in range(len(items) - 1, -1, -1):
            item = items[idx]
            if not isinstance(item, TextItem) or not render.text_hit_rect(item).contains(pos):
                continue
            radius = max(6.0, item.size * 0.35)
            if render.ink_near(item, render.erasers_after(items, idx), pos, radius):
                return item
        return None

    def _open_text(self, item: TextItem, pos: QPointF) -> None:
        """Abre un texto ya escrito para editarlo (el original se oculta mientras tanto)."""
        c = self.ctrl
        self._edit_uid = item.uid
        self._edit_orig = item
        items = self.ctrl.items_for(self.ov.key)
        idx = next(i for i, it in enumerate(items) if isinstance(it, TextItem) and it.uid == item.uid)
        # La vista previa respeta la goma aplicada después (lo borrado sigue borrado al editar).
        self._edit_erasers = render.erasers_after(items, idx) or []
        self._text = dataclasses.replace(item)
        self._caret = render.text_index_at(self._text, pos)
        self._text_drag = (QPointF(pos), item.x, item.y)
        self._caret_on = True
        self._caret_timer.start()
        c.adopt_text_style(item)
        self.ov.rebuild()  # sin el original; el texto en edición se dibuja en la capa
        c.begin_text_edit(self.ov)

    def _render_text_preview(self) -> None:
        if self._text is None:
            return
        old = QRectF(self.ov._layer_rect)
        self.ov._clear_layer()
        p = self.ov._painter(self.ov.layer)
        render.draw_text(p, self._text)
        if self._edit_uid is not None:
            # Lo borrado sigue borrado (también si se arrastra el texto: se mueve con él)
            orig = self._edit_orig
            dx, dy = self._text.x - orig.x, self._text.y - orig.y
            erasers = list(getattr(orig, "mask", [])) + list(self._edit_erasers)
            if dx or dy:
                erasers = [transformed(e, dx, dy) for e in erasers]
            render.apply_erasers(p, erasers)
        p.end()
        self.ov._layer_rect = render.item_rect(self._text)
        self.ov.update(self.ov._view_rect(old.united(self.ov._layer_rect)))

    def _blink_caret(self) -> None:
        self._caret_on = not self._caret_on
        if self._text is not None:
            self.ov.update(self.ov._view_rect(render.item_rect(self._text)))

    def restyle_text(self, rgba, size: float, bold: bool, opacity: float | None = None) -> None:
        """Aplica color, tamaño, negrita y opacidad al texto que se está escribiendo."""
        if self._text is None:
            return
        self._text.size, self._text.bold = size, bold
        if not isinstance(self._text, NoteItem):  # la nota conserva su letra oscura y es opaca
            self._text.rgba = tuple(rgba)
            if opacity is not None:
                self._text.opacity = opacity
        self._render_text_preview()

    def text_key(self, ev) -> None:
        """Teclas mientras se escribe un texto (las envía el controlador)."""
        item = self._text
        if item is None:
            return
        key, mods = ev.key(), ev.modifiers()
        # AltGr (@, #, €, [, \ … en teclados españoles) llega en Windows como Ctrl+Alt: no es un atajo
        typed = ev.text()
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        # (una letra igual a la de la tecla con Ctrl+Alt no es AltGr: es un atajo, p. ej. Ctrl+Alt+V)
        plain_letter = Qt.Key.Key_A <= key <= Qt.Key.Key_Z and typed.upper() == chr(key)
        alt_gr = alt and ctrl and bool(typed) and typed.isprintable() and not plain_letter
        ctrl_down = ctrl and not alt_gr
        text, caret = item.text, max(0, min(len(item.text), self._caret))
        if key == Qt.Key.Key_Escape or (ctrl_down and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self.ov.finish_current()
            return

        def insert(s: str) -> None:
            nonlocal text, caret
            s = s[:max(0, render.MAX_TEXT_CHARS - len(text))]
            text = text[:caret] + s + text[caret:]
            caret += len(s)

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            insert("\n")
        elif key == Qt.Key.Key_Backspace:
            if caret > 0:
                text, caret = text[:caret - 1] + text[caret:], caret - 1
        elif key == Qt.Key.Key_Delete:
            text = text[:caret] + text[caret + 1:]
        elif key == Qt.Key.Key_Left:
            caret = max(0, caret - 1)
        elif key == Qt.Key.Key_Right:
            caret = min(len(text), caret + 1)
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            line, _ = render.text_line_col(text, caret)
            if ctrl_down:
                caret = 0 if key == Qt.Key.Key_Home else len(text)
            else:
                caret = render.text_index(text, line, 0 if key == Qt.Key.Key_Home else 10 ** 9)
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            a, _b = render.text_caret(item, caret)
            line, _ = render.text_line_col(text, caret)
            fm_line = render.text_box(dataclasses.replace(item, text="x")).height()
            target = line + (-1 if key == Qt.Key.Key_Up else 1)
            if 0 <= target <= text.count("\n"):
                caret = render.text_index_at(item, QPointF(a.x() - 1, item.y + (target + 0.5) * fm_line))
        elif key == Qt.Key.Key_Tab:
            insert("    ")
        elif ctrl_down and key == Qt.Key.Key_V:
            insert(render.pasteable_text(QGuiApplication.clipboard().text(), len(text)))
        else:
            txt = ev.text()
            if not txt or ctrl_down or not txt.isprintable() or (alt and not alt_gr):
                return  # (Alt+letra es un atajo de menú, no se escribe)
            insert(txt)
        item.text, self._caret = text, caret
        self._caret_on = True
        self._render_text_preview()
