"""La clase abierta: páginas, historial (deshacer y rehacer), fondo y pauta, y si falta guardar."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMessageBox

from .controller_part import ControllerPart
from .items import ClearItem, DeleteItem, DuplicateItem, TextEditItem, TransformItem
from .session import Page
from .tools import BACKGROUNDS, PATTERNS, Tool

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller


class Document(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        # Páginas (cada una con su historial, fondo y pauta)
        self.pages: list[Page] = [Page()]
        self.page_index = 0
        self._dirty = False
        self._edits = 0  # cambios hechos (para no guardar dos copias de recuperación iguales)

    @property
    def dirty(self) -> bool:
        """Hay cambios sin guardar."""
        return self._dirty

    @dirty.setter
    def dirty(self, value: bool) -> None:
        if value:
            self._edits += 1
        changed = self._dirty != bool(value)
        self._dirty = bool(value)
        if changed:
            self.ctrl._show_file_state()

    def has_content(self) -> bool:
        return any(pg.has_content() for pg in self.pages)

    @property
    def background(self) -> str:
        return self.page.background

    @property
    def pattern(self) -> str:
        return self.page.pattern

    def set_background(self, key: str) -> None:
        if key in BACKGROUNDS and key != self.page.background:
            self.page.background = key
            self.dirty = True
            self.ctrl._adapt_color()
            self.ctrl._changed(repaint=True)

    def set_pattern(self, key: str) -> None:
        if key in PATTERNS and key != self.page.pattern:
            self.page.pattern = key
            self.dirty = True
            self.ctrl._changed(repaint=True)

    def background_color(self, interactive: bool) -> QColor:
        b = self.background
        if b == "white":
            return QColor(255, 255, 255)
        if b == "chalk":
            return QColor(31, 58, 46)
        if b == "dim":
            return QColor(0, 0, 0, 140)
        # Transparente. En modo dibujo se usa alfa 1/255 (invisible) para que Windows
        # entregue los clics a la superposición en lugar de a la ventana de debajo.
        return QColor(0, 0, 0, 1) if interactive else QColor(0, 0, 0, 0)

    @property
    def page(self) -> Page:
        return self.pages[self.page_index]

    @property
    def history(self) -> list:
        return self.page.history

    @property
    def redo_stack(self) -> list:
        return self.page.redo

    def items_for(self, key: str, exclude_uid: str | None = None):
        return self.page.items_for(key, exclude_uid)

    def push(self, key: str, item) -> None:
        self.history.append((key, item))
        self.redo_stack.clear()
        self.dirty = True

    def _rebuild(self, key: str | None) -> None:
        for k, ov in self.ctrl.overlays.items():
            if key is None or key == k:
                ov.rebuild()

    def _shown(self, key: str | None) -> bool:
        """¿Se ve en alguna pantalla conectada? (None = en todas, p. ej. «Borrar todo»)"""
        return key is None or key in self.ctrl.overlays

    def _last_shown_index(self) -> int:
        """Índice en el historial de lo último que se ve. Lo de una pantalla desconectada se queda
        donde está (vuelve a verse al reconectarla) y deshacer no lo cuenta: si no, Ctrl+Z
        parecería no hacer nada."""
        for i in range(len(self.history) - 1, -1, -1):
            if self._shown(self.history[i][0]):
                return i
        return -1

    def undo(self) -> None:
        self.ctrl._finish_all()
        i = self._last_shown_index()
        if i < 0:
            return
        key, item = self.history.pop(i)
        self.redo_stack.append((key, item))
        self.dirty = True
        self._rebuild(key)
        if self.ctrl.tool == Tool.STAMP:  # el cursor muestra el siguiente número
            self.ctrl._changed(cursor=True)

    def redo(self) -> None:
        self.ctrl._finish_all()
        if not self.redo_stack:
            return
        key, item = self.redo_stack.pop()
        self.history.insert(self._last_shown_index() + 1, (key, item))  # donde estaba
        self.dirty = True
        if self.ctrl.tool == Tool.STAMP:
            self.ctrl._changed(cursor=True)
        if isinstance(item, (TextEditItem, TransformItem, DeleteItem, DuplicateItem)) or \
                self.history[-1][1] is not item:
            # Cambian elementos ya dibujados (editar, mover, eliminar, duplicar) o no quedó al final
            # (hay dibujos de una pantalla desconectada después): hay que redibujar
            self._rebuild(key)
            return
        for k, ov in self.ctrl.overlays.items():
            if key is None or key == k:
                ov.apply_item(item)

    def clear_all(self) -> None:
        self.ctrl._finish_all()
        if not self.history or isinstance(self.history[-1][1], ClearItem):
            return
        self.push(None, ClearItem())
        for ov in self.ctrl.overlays.values():
            ov.apply_item(ClearItem())

    def go_to_page(self, index: int) -> None:
        self.ctrl._finish_all()
        index = max(0, min(len(self.pages) - 1, index))
        if index == self.page_index:
            return
        self.page_index = index
        self.ctrl._adapt_color()
        self._rebuild(None)
        self.ctrl._changed(repaint=True)

    def next_page(self) -> None:
        self.go_to_page(self.page_index + 1)

    def prev_page(self) -> None:
        self.go_to_page(self.page_index - 1)

    def new_page(self) -> None:
        """Página nueva en blanco a continuación de la actual (hereda fondo y pauta)."""
        self.ctrl._finish_all()
        self.pages.insert(self.page_index + 1, Page(background=self.page.background, pattern=self.page.pattern))
        self.dirty = True
        self.go_to_page(self.page_index + 1)

    def delete_page(self) -> None:
        self.ctrl._finish_all()
        if len(self.pages) == 1:
            self.pages[0] = Page(background=self.page.background, pattern=self.page.pattern)
        else:
            del self.pages[self.page_index]
            self.page_index = min(self.page_index, len(self.pages) - 1)
        self.ctrl._adapt_color()
        self.dirty = True
        self._rebuild(None)
        self.ctrl._changed(repaint=True)

    def confirm_delete_page(self) -> None:
        if self.page.has_content():
            answer = QMessageBox.question(
                self.ctrl.toolbar, "Eliminar página",
                f"¿Eliminar la página {self.page_index + 1} y todo lo dibujado en ella?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.delete_page()
