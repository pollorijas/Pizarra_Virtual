"""Herramienta elegida y sus opciones: color, grosores, opacidades, sellos, notas y estilo del texto."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QColor

from .controller_part import ControllerPart
from .items import NoteItem, StampItem, resolve_items
from .tools import (
    BRUSH_LABELS, DEFAULT_COLOR, EXTRA_SHAPES, NOTE_COLORS, POLYGON_SIDES, STAMPS, TOOL_SPECS, BrushType, Tool,
    adapt_color,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller


class ToolState(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.tool = Tool.BRUSH
        self.brush_type = BrushType.HARD
        self.color = QColor(DEFAULT_COLOR)
        self.sizes = {t: s.default_size for t, s in TOOL_SPECS.items()}
        self.opacities = {t: s.default_opacity for t, s in TOOL_SPECS.items()}
        self.fill_shapes = False
        self.text_bold = False
        self.stamp_kind = "check"
        self.recognize_shapes = False  # «Formas perfectas»: opción que se activa a voluntad
        self.extra_shape = Tool.HEXAGON  # última figura elegida en «Más figuras»
        self.note_color = "yellow"  # papel de las notas adhesivas nuevas

    def size_for(self, tool: Tool) -> int:
        return self.sizes[tool]

    def opacity_for(self, tool: Tool) -> int:
        return self.opacities[tool]

    def set_tool(self, tool: Tool) -> None:
        tool = Tool(tool)
        if tool in EXTRA_SHAPES:
            self.extra_shape = tool
        if tool != Tool.TEXT:
            self.ctrl._finish_all()
        else:  # (un texto abierto sigue abierto, pero la selección ya no tiene sentido)
            for ov in self.ctrl.overlays.values():
                ov.clear_selection()
        self.tool = tool
        if not self.ctrl.drawing:
            self.ctrl.set_drawing(True)
        self.ctrl._changed(cursor=True, repaint=True)

    def set_stamp_kind(self, kind: str) -> None:
        if kind in STAMPS:
            self.stamp_kind = kind
            self.set_tool(Tool.STAMP)
            self.ctrl._changed(cursor=True)

    def set_recognize_shapes(self, on: bool) -> None:
        self.recognize_shapes = bool(on)
        self.ctrl._changed()

    def toggle_recognize_shapes(self) -> None:
        self.set_recognize_shapes(not self.recognize_shapes)
        self.ctrl.notify("Formas perfectas " + ("activadas" if self.recognize_shapes else "desactivadas"),
                    "Las líneas, círculos, rectángulos y polígonos dibujados a mano se convierten en figuras."
                    if self.recognize_shapes else "Los trazos se quedan tal como los dibujas.")

    def cycle_stamp(self) -> None:
        """Tecla S: elige la herramienta Sellos; si ya está elegida, pasa al siguiente sello."""
        if self.tool != Tool.STAMP:
            self.set_tool(Tool.STAMP)
            return
        order = list(STAMPS)
        self.set_stamp_kind(order[(order.index(self.stamp_kind) + 1) % len(order)])

    def cycle_polygon(self) -> None:
        """Tecla P: pentágono → hexágono → octágono."""
        order = list(POLYGON_SIDES)
        if self.tool in order:
            self.set_tool(order[(order.index(self.tool) + 1) % len(order)])
        else:
            self.set_tool(self.extra_shape if self.extra_shape in order else Tool.HEXAGON)

    def next_stamp_number(self) -> int:
        """Siguiente número para el sello «número» en la página (sigue la cuenta tras deshacer).
        Cuenta los sellos que se ven: no los eliminados ni los de antes de «Borrar todo»."""
        items = resolve_items([item for _, item in self.ctrl.history])
        nums = [int(i.label) for i in items if isinstance(i, StampItem) and i.kind == "number"
                and i.label.isascii() and i.label.isdigit()]
        return max(nums, default=0) + 1

    def make_stamp(self, x: float, y: float) -> StampItem:
        label = str(self.next_stamp_number()) if self.stamp_kind == "number" else ""
        return StampItem(self.stamp_kind, self.color.getRgb(), float(self.sizes[Tool.STAMP]),
                         self.opacities[Tool.STAMP] / 100.0, x, y, label)

    @property
    def note_rgba(self) -> tuple:
        return NOTE_COLORS.get(self.note_color, NOTE_COLORS["yellow"])[1]

    def set_note_color(self, key: str) -> None:
        """Elige el papel de las notas (y cambia el de la nota que se está escribiendo)."""
        if key not in NOTE_COLORS:
            return
        self.note_color = key
        ed = self.ctrl.text_editor
        if ed is not None and isinstance(ed.editing_text, NoteItem):
            ed.editing_text.color = self.note_rgba
            ed.restyle_text(self.color.getRgb(), ed.editing_text.size, ed.editing_text.bold)
        elif self.tool != Tool.NOTE:
            self.set_tool(Tool.NOTE)
        self.ctrl._changed()

    def set_brush_type(self, bt: BrushType) -> None:
        self.brush_type = BrushType(bt)
        if self.tool != Tool.BRUSH:
            self.set_tool(Tool.BRUSH)
        self.ctrl._changed(cursor=True)

    def cycle_brush_type(self) -> None:
        order = list(BRUSH_LABELS)
        nxt = order[(order.index(self.brush_type) + 1) % len(order)] if self.tool == Tool.BRUSH else self.brush_type
        self.set_brush_type(nxt)

    def set_color(self, color: QColor) -> None:
        c = QColor(color)
        c.setAlpha(255)
        self.color = c
        self._restyle_text()
        self.ctrl._changed()

    def set_size(self, value: int) -> None:
        spec = TOOL_SPECS[self.tool]
        self.sizes[self.tool] = max(spec.min_size, min(spec.max_size, int(value)))
        self._restyle_text()
        self.ctrl._changed(cursor=True)

    def step_size(self, direction: int) -> None:
        cur = self.sizes[self.tool]
        step = max(1, round(cur * 0.12))
        self.set_size(cur + step * (1 if direction > 0 else -1))

    def set_opacity(self, value: int) -> None:
        self.opacities[self.tool] = max(5, min(100, int(value)))
        self._restyle_text()
        self.ctrl._changed()

    def step_opacity(self, direction: int) -> None:
        self.set_opacity(self.opacities[self.tool] + (5 if direction > 0 else -5))

    def set_fill(self, on: bool) -> None:
        self.fill_shapes = bool(on)
        self.ctrl._changed()

    def set_text_bold(self, on: bool) -> None:
        self.text_bold = bool(on)
        self._restyle_text()
        self.ctrl._changed()

    def _text_tool_for(self, item) -> Tool:
        """Herramienta cuyo tamaño de letra se usa con ese texto (Texto o Nota adhesiva)."""
        if self.tool in (Tool.TEXT, Tool.NOTE):
            return self.tool
        return Tool.NOTE if isinstance(item, NoteItem) else Tool.TEXT

    def _restyle_text(self) -> None:
        ed = self.ctrl.text_editor
        if ed is not None and ed.editing_text is not None:
            tool = self._text_tool_for(ed.editing_text)
            ed.restyle_text(self.color.getRgb(), float(self.sizes[tool]), self.text_bold,
                            self.opacities[Tool.TEXT] / 100.0)

    def adopt_text_style(self, item) -> None:
        """Al abrir un texto ya escrito, la barra muestra su color, tamaño, opacidad y negrita.

        En una nota adhesiva solo se adoptan el tamaño y la negrita (la letra es siempre oscura).
        """
        tool = self._text_tool_for(item)
        spec = TOOL_SPECS[tool]
        self.sizes[tool] = max(spec.min_size, min(spec.max_size, int(round(item.size))))
        self.text_bold = bool(item.bold)
        if isinstance(item, NoteItem):
            key = next((k for k, (_l, rgba) in NOTE_COLORS.items() if tuple(rgba) == tuple(item.color)), None)
            if key:
                self.note_color = key
        else:
            self.color = QColor(*item.rgba[:3])
            self.opacities[Tool.TEXT] = max(5, min(100, int(round(item.opacity * 100))))
        self.ctrl._changed(cursor=True)

    def _adapt_color(self) -> None:
        """Pasa el color rápido elegido al tono que se lee sobre el fondo de esta página. Solo para
        lo que se dibuje desde ahora: lo ya dibujado no cambia."""
        self.color = QColor(adapt_color(self.color.name(), self.ctrl.background))
