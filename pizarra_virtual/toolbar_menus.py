"""Menús de la barra de herramientas: se rehacen al abrirlos, para mostrar la opción actual."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMenu

from . import icons, instruments, templates
from .tools import (
    BACKGROUNDS, BRUSH_LABELS, CURTAIN_SIDES, FILLABLE_SHAPES, NOTE_COLORS, PATTERNS, RECOGNIZABLE_TOOLS, STAMPS,
    TOOL_SPECS, Tool,
)

if TYPE_CHECKING:  # pragma: no cover
    from .toolbar import Toolbar

INSTRUMENT_KEYS = {"ruler": "I", "protractor": "Y", "compass": "Mayús+C"}  # (texto de los menús)


class ToolbarMenus:
    def __init__(self, toolbar: "Toolbar"):
        self.tb = toolbar
        self.ctrl = toolbar.ctrl
        self._submenus: dict[str, QMenu] = {}

    def build_shapes_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        groups = ((Tool.PENTAGON, Tool.HEXAGON, Tool.OCTAGON), (Tool.DIAMOND, Tool.STAR, Tool.ROUNDED_RECT),
                  (Tool.AXES, Tool.DOUBLE_ARROW, Tool.CURVED_ARROW, Tool.BRACE))
        for gi, group in enumerate(groups):
            if gi:
                menu.addSeparator()
            for tool in group:
                spec = TOOL_SPECS[tool]
                act = menu.addAction(icons.icon(spec.icon), f"{spec.label}\t{spec.key}")
                act.setCheckable(True)
                act.setChecked(self.ctrl.tool == tool)
                act.triggered.connect(lambda _c=False, t=tool: self.ctrl.set_tool(t))
        return menu

    def build_stamps_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        for kind, label in STAMPS.items():
            act = menu.addAction(icons.icon("stamp_" + kind), label)
            act.setCheckable(True)
            act.setChecked(self.ctrl.tool == Tool.STAMP and self.ctrl.stamp_kind == kind)
            act.triggered.connect(lambda _c=False, k=kind: self.ctrl.set_stamp_kind(k))
        return menu

    def build_timer_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        for minutes in (1, 2, 3, 5, 10, 15, 20, 30):
            act = menu.addAction(f"{minutes} minuto{'s' if minutes > 1 else ''}")
            act.triggered.connect(lambda _c=False, m=minutes: self.ctrl.start_timer(m * 60))
        menu.addAction("Otro tiempo…").triggered.connect(lambda: self.ctrl.ask_timer())
        menu.addSeparator()
        menu.addAction("Cronómetro (cuenta hacia arriba)").triggered.connect(lambda: self.ctrl.start_stopwatch())
        if self.ctrl.timer_visible:
            menu.addAction("Cerrar el temporizador").triggered.connect(lambda: self.ctrl.hide_timer())
        return menu

    def build_notes_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        for key, (label, rgba) in NOTE_COLORS.items():
            act = menu.addAction(icons.swatch_icon(rgba), f"Nota {label.lower()}")
            act.setCheckable(True)
            act.setChecked(self.ctrl.tool == Tool.NOTE and self.ctrl.note_color == key)
            act.triggered.connect(lambda _c=False, k=key: self.ctrl.set_note_color(k))
        return menu

    def build_curtain_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        c = self.ctrl
        for side, label in CURTAIN_SIDES.items():
            act = menu.addAction(f"Cortina: {label.lower()}")
            act.setCheckable(True)
            act.setChecked(c.curtain_active and c.curtain_side == side)
            act.triggered.connect(lambda _c=False, sd=side: c.show_curtain(sd))
        if c.curtain_active:
            menu.addSeparator()
            menu.addAction("Quitar la cortina\tV").triggered.connect(lambda: c.toggle_curtain())
        return menu

    def build_instruments_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        c = self.ctrl
        for kind, label in instruments.INSTRUMENTS.items():
            act = menu.addAction(icons.icon(kind), f"{label}\t{INSTRUMENT_KEYS[kind]}")
            act.setCheckable(True)
            act.setChecked(c.instrument_visible(kind))
            act.triggered.connect(lambda _c=False, k=kind: c.toggle_instrument(k))
        if c.any_instrument:
            menu.addSeparator()
            menu.addAction("Quitar los instrumentos").triggered.connect(lambda: c.hide_instruments())
        return menu

    def _submenu(self, menu: QMenu, key: str, title: str, build, icon_name: str | None = None) -> None:
        """Añade un submenú que se rehace al abrirlo (se crea una vez y se reutiliza)."""
        sub = self._submenus.get(key)
        if sub is None:
            sub = QMenu(title, self.tb)
            if icon_name:
                sub.setIcon(icons.icon(icon_name))
            sub.aboutToShow.connect(lambda m=sub: build(m))
            self._submenus[key] = sub
        menu.addMenu(sub)

    def _choices_menu(self, menu: QMenu, options: dict, current: str, choose) -> QMenu:
        menu.clear()
        for key, label in options.items():
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(current == key)
            act.triggered.connect(lambda _c=False, k=key: choose(k))
        return menu

    def _check(self, menu: QMenu, icon_name: str, text: str, checked: bool, slot) -> None:
        act = menu.addAction(icons.icon(icon_name), text)
        act.setCheckable(True)
        act.setChecked(checked)
        act.triggered.connect(lambda _c=False: slot())

    def build_options_menu(self, menu: QMenu | None = None) -> QMenu:
        """Opciones de la herramienta actual (barra básica)."""
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        c = self.ctrl

        def check(text: str, checked: bool, slot) -> None:
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(checked)
            act.triggered.connect(lambda on: slot(on))

        menu.addAction(TOOL_SPECS[c.tool].label).setEnabled(False)
        menu.addSeparator()
        if c.tool == Tool.BRUSH:
            for bt, label in BRUSH_LABELS.items():
                check(f"Pincel: {label}", c.brush_type == bt, lambda _on, b=bt: c.set_brush_type(b))
            menu.addSeparator()
        if c.tool in RECOGNIZABLE_TOOLS:
            check("Formas perfectas\tG", c.recognize_shapes, c.set_recognize_shapes)
        if c.tool in FILLABLE_SHAPES:
            check("Relleno\tR", c.fill_shapes, c.set_fill)
        if c.tool in (Tool.TEXT, Tool.NOTE):
            check("Negrita", c.text_bold, c.set_text_bold)
        if TOOL_SPECS[c.tool].has_opacity:
            menu.addSeparator()
            now = int(c.opacity_for(c.tool))
            for value in sorted({100, 75, 50, 25, now}, reverse=True):
                check(f"Opacidad: {value} %", value == now, lambda _on, v=value: c.set_opacity(v))
        return menu

    def has_options(self) -> bool:
        tool = self.ctrl.tool
        return (TOOL_SPECS[tool].has_opacity or tool in RECOGNIZABLE_TOOLS or tool in FILLABLE_SHAPES
                or tool in (Tool.TEXT, Tool.NOTE))

    def build_page_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        c = self.ctrl
        menu.addAction(f"Página {c.page_index + 1} de {len(c.pages)}").setEnabled(False)
        menu.addSeparator()
        menu.addAction(icons.icon("page_add"), "Página nueva\tN").triggered.connect(lambda: c.new_page())
        menu.addAction(icons.icon("trash"), "Eliminar esta página…").triggered.connect(lambda: c.confirm_delete_page())
        return menu

    def build_basic_menu(self, menu: QMenu | None = None) -> QMenu:
        """Menú «Más» de la barra básica: todo lo que la barra avanzada muestra con botones."""
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        c = self.ctrl
        self._submenu(menu, "bg", "Fondo de la pizarra",
                      lambda m: self._choices_menu(m, BACKGROUNDS, c.background, c.set_background))
        self._submenu(menu, "pattern", "Pauta",
                      lambda m: self._choices_menu(m, PATTERNS, c.pattern, c.set_pattern))
        menu.addSeparator()
        for tool in (Tool.LINE, Tool.ARROW):
            spec = TOOL_SPECS[tool]
            self._check(menu, spec.icon, f"{spec.label}\t{spec.key}", c.tool == tool, lambda t=tool: c.set_tool(t))
        self._submenu(menu, "shapes", "Más figuras", self.build_shapes_menu, "shapes_more")
        self._submenu(menu, "stamps", "Sellos", self.build_stamps_menu, "stamp")
        self._submenu(menu, "templates", "Plantillas", self.build_templates_menu, "templates")
        self._submenu(menu, "instruments", "Regla, transportador y compás", self.build_instruments_menu, "ruler")
        spec = TOOL_SPECS[Tool.SELECT]
        self._check(menu, spec.icon, "Seleccionar y mover\tA", c.tool == Tool.SELECT,
                    lambda: c.set_tool(Tool.SELECT))
        menu.addAction(icons.icon("paste"), "Pegar imagen o texto\tCtrl+V").triggered.connect(lambda: c.paste())
        menu.addSeparator()
        self._check(menu, "spotlight", "Foco\tF", c.spotlight, c.toggle_spotlight)
        self._submenu(menu, "curtain", "Cortina", self.build_curtain_menu, "curtain")
        spec = TOOL_SPECS[Tool.COVER]
        self._check(menu, spec.icon, "Tapar zona\tH", c.tool == Tool.COVER, lambda: c.set_tool(Tool.COVER))
        self._check(menu, "highlight", "Resaltar cursor y clics\tM", c.highlight, c.toggle_highlight)
        self._check(menu, "keys", "Mostrar teclas pulsadas\tCtrl+Alt+K", c.show_keys, c.toggle_show_keys)
        self._submenu(menu, "timer", "Temporizador", self.build_timer_menu, "timer")
        self._check(menu, "zoom", "Zoom\tZ", c.zoom_active, c.toggle_zoom)
        menu.addSeparator()
        pages = menu.addAction(f"Página {c.page_index + 1} de {len(c.pages)}")
        pages.setEnabled(False)
        prev_act = menu.addAction(icons.icon("page_prev"), "Página anterior\tRePág")
        prev_act.setEnabled(c.page_index > 0)
        prev_act.triggered.connect(lambda: c.prev_page())
        next_act = menu.addAction(icons.icon("page_next"), "Página siguiente\tAvPág")
        next_act.setEnabled(c.page_index < len(c.pages) - 1)
        next_act.triggered.connect(lambda: c.next_page())
        menu.addAction(icons.icon("page_add"), "Página nueva\tN").triggered.connect(lambda: c.new_page())
        menu.addSeparator()
        capture = self.tb.capture_btn.menu()
        capture.setTitle("Captura de pantalla y recortar zona")
        capture.setIcon(icons.icon("camera"))
        menu.addMenu(capture)
        session = self.tb.folder_btn.menu()
        session.setTitle("Sesión y PDF")
        session.setIcon(icons.icon("file"))
        menu.addMenu(session)
        help_menu = self.tb.help_btn.menu()
        help_menu.setTitle("Ayuda")
        help_menu.setIcon(icons.icon("help"))
        menu.addMenu(help_menu)
        menu.addSeparator()
        menu.addAction(icons.icon("options"), "Barra avanzada (todas las opciones)").triggered.connect(
            lambda: c.set_basic_toolbar(False))
        return menu

    def build_templates_menu(self, menu: QMenu | None = None) -> QMenu:
        menu = menu if menu is not None else QMenu(self.tb)
        menu.clear()
        for key, (label, _fn) in templates.TEMPLATES.items():
            act = menu.addAction(label)
            act.triggered.connect(lambda _c=False, k=key: self.ctrl.insert_template(k))
        return menu

    def build_spotlight_menu(self) -> QMenu:
        """Menú con la forma del foco (clic derecho sobre el botón del foco)."""
        from .controller_presentation import SPOTLIGHT_SHAPES

        menu = QMenu(self.tb)
        for key, label in SPOTLIGHT_SHAPES.items():
            act = menu.addAction(f"Foco: {label.lower()}")
            act.setCheckable(True)
            act.setChecked(self.ctrl.spotlight_shape == key)
            act.triggered.connect(lambda _c=False, k=key: self._choose_spotlight_shape(k))
        return menu

    def _choose_spotlight_shape(self, key: str) -> None:
        self.ctrl.set_spotlight_shape(key)
        if not self.ctrl.spotlight:
            self.ctrl.toggle_spotlight()

    def show_spotlight_menu(self, pos) -> None:
        menu = self.build_spotlight_menu()
        menu.exec(self.tb.spot_btn.mapToGlobal(pos))
        menu.deleteLater()  # (se crea uno en cada clic derecho: no se acumulan)
