"""Atajos de teclado que responden mientras el programa tiene el teclado."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut

from .tools import TOOL_SPECS

if TYPE_CHECKING:  # pragma: no cover
    from .toolbar import Toolbar


class ToolbarShortcuts:
    def __init__(self, toolbar: "Toolbar"):
        self.items: list[QShortcut] = []
        c = toolbar.ctrl

        def add(seq: str, fn):
            sc = QShortcut(QKeySequence(seq), toolbar)
            sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(fn)
            self.items.append(sc)

        for tool, spec in TOOL_SPECS.items():
            if spec.key not in ("P", "S"):  # P y S tienen su propio ciclo (abajo)
                add(spec.key, lambda t=tool: c.set_tool(t))
        add("P", c.cycle_polygon)
        add("S", c.cycle_stamp)
        add("B", c.cycle_brush_type)
        add("R", lambda: c.set_fill(not c.fill_shapes))
        add("F", c.toggle_spotlight)
        add("Shift+F", c.toggle_spotlight_shape)
        add("V", c.toggle_curtain)
        add("Shift+V", c.cycle_curtain_side)
        add("M", c.toggle_highlight)
        add("Down", lambda: c.curtain_arrow(0, 1))
        add("Up", lambda: c.curtain_arrow(0, -1))
        add("Right", lambda: c.curtain_arrow(1, 0))
        add("Left", lambda: c.curtain_arrow(-1, 0))
        add("X", lambda: c.start_crop())
        add("Ctrl+Alt+R", lambda: c.start_crop())
        add("Ctrl+Alt+K", c.toggle_show_keys)
        add("PgDown", c.next_page)
        add("PgUp", c.prev_page)
        add("N", c.new_page)
        add("Ctrl+S", lambda: c.save_session())
        add("Ctrl+Shift+S", lambda: c.save_session(ask=True))
        add("Ctrl+O", lambda: c.open_session())
        add("Ctrl+N", lambda: c.new_session())
        add("Ctrl+P", lambda: c.export_pdf())
        add("Ctrl+Alt+F", c.toggle_spotlight)
        add("Ctrl+Alt+M", c.toggle_highlight)
        add("C", toolbar.pick_color)
        add("I", lambda: c.toggle_instrument("ruler"))
        add("Y", lambda: c.toggle_instrument("protractor"))
        add("Shift+C", lambda: c.toggle_instrument("compass"))
        add("+", lambda: c.step_size(1))
        add("-", lambda: c.step_size(-1))
        add("]", lambda: c.step_size(1))
        add("[", lambda: c.step_size(-1))
        add("Ctrl+Z", c.undo)
        add("Ctrl+Y", c.redo)
        add("Ctrl+Shift+Z", c.redo)
        add("Del", c.delete_key)
        add("Ctrl+D", c.duplicate_selection)
        add("Ctrl+A", c.select_all)
        add("Ctrl+V", c.paste)
        add("G", c.toggle_recognize_shapes)
        add("Esc", c.escape)
        add("Z", c.toggle_zoom)
        add("Ctrl+Alt+Z", c.toggle_zoom)
        add("F1", c.show_help)
        # Duplicados locales de los atajos globales (útiles si el registro global falla).
        add("Ctrl+Alt+D", c.toggle_drawing)
        add("Ctrl+Alt+H", c.toggle_visible)
        add("Ctrl+Alt+S", lambda: c.capture(with_drawing=True))
        add("Ctrl+Alt+Shift+S", lambda: c.capture(with_drawing=False))

    def disable(self) -> None:
        for sc in self.items:
            sc.setEnabled(False)
