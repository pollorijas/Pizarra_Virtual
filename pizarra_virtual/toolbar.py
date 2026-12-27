"""Barra de herramientas flotante (siempre visible, arrastrable y plegable)."""
from __future__ import annotations

import html
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QBoxLayout, QColorDialog, QMenu, QWidget,
)

from . import icons
from .toolbar_build import ToolbarBuilder
from .toolbar_menus import ToolbarMenus
from .toolbar_placement import ToolbarPlacement
from .toolbar_shortcuts import ToolbarShortcuts
from .toolbar_style import BTN, STYLE, scoped, touch_style
from .tools import (
    BASIC_TOOLS, EXTRA_SHAPES, FILLABLE_SHAPES, RECOGNIZABLE_TOOLS, TOOL_SPECS, UNSIZED_TOOLS, Tool, color_name,
    palette_for,
)

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller


class Toolbar(QWidget):
    def __init__(self, ctrl: "Controller"):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool,
        )
        self.ctrl = ctrl
        self.basic = ctrl.basic_toolbar  # barra básica (lo más usado) o avanzada (todo)
        self.menus = ToolbarMenus(self)
        self.placement = ToolbarPlacement(self)
        self.setWindowTitle("Pizarra Virtual")
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Tamaños (más grandes en el modo táctil)
        k = min(ctrl.toolbar_scale or ctrl.touch_scale, ctrl.touch_scale)
        self.k = k
        self.btn = int(round(BTN * k))
        self.col_width = 3 * self.btn + 2 * 4
        self.setStyleSheet(scoped(STYLE + (touch_style(k / ctrl.touch_scale) if ctrl.touch_mode and k > 1 else "")))
        self._color_css = ""
        self._sync_shape = None
        ToolbarBuilder(self).build()
        self.shortcuts = ToolbarShortcuts(self)
        self.sync()
        self.winId()  # ventana nativa: permite saber cuándo pasa a otro monitor
        self.placement.watch()

    # ------------------------------------------------------------------ acciones

    def pick_color(self) -> None:
        dlg_color = QColorDialog.getColor(self.ctrl.color, self, "Elegir color")
        if dlg_color.isValid():
            self.ctrl.set_color(dlg_color)

    @property
    def collapsed(self) -> bool:
        return self.body.isHidden()

    def set_collapsed(self, collapsed: bool) -> None:
        self.body.setHidden(collapsed)
        self.collapse_btn.setIcon(icons.icon("chevron_down" if collapsed else "chevron_up"))
        self.collapse_btn.setToolTip("Desplegar la barra" if collapsed else "Plegar la barra")
        self.ctrl.settings.setValue("toolbar/collapsed", "true" if collapsed else "false")
        self.update_orientation()

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self.collapsed)

    def _current_screen(self):
        return (QGuiApplication.screenAt(self.frameGeometry().topLeft())
                or QGuiApplication.screenAt(self.frameGeometry().center())
                or self.screen() or QGuiApplication.primaryScreen())

    @property
    def horizontal(self) -> bool:
        return self.body_layout.direction() == QBoxLayout.Direction.LeftToRight

    # ------------------------------------------------------------------ estado

    def sync_title(self) -> None:
        c = self.ctrl
        name = (c.file_name() if c.session_path else "") or "Pizarra"
        dirty = c.dirty
        shown = html.escape(self.title.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, self._name_width))
        dot = " <span style='color:#ffb74d'>●</span>" if dirty else ""
        self.title.setText(f"⠿ {shown}{dot}")
        self.title.setToolTip(f"<p>{html.escape(c.file_state())}</p><p>Arrastra desde aquí para mover la barra</p>")

    def sync(self) -> None:
        self.sync_title()
        widgets = (self.brush_combo, self.size_slider, self.opacity_slider, self.bg_combo, self.pattern_combo)
        for w in widgets:
            w.blockSignals(True)
        try:
            self._sync_tools()
            self._sync_options()
            self._sync_color()
            self._sync_sliders()
            self._sync_page()
        finally:
            for w in widgets:
                w.blockSignals(False)
        # Solo si cambió algo que ocupa lugar (lo que se ve o un texto): la rueda del grosor, los
        # arrastres y demás cambios frecuentes no rehacen la disposición de toda la barra
        shape = (tuple(w.isHidden() for w in self._sync_shaped()),
                 self.page_label.text(), self.size_label.text(), self.opacity_label.text())
        if shape != self._sync_shape:
            self._sync_shape = shape
            self.refit()
        if self.isVisible():
            self.keep_on_screen()

    def _sync_tools(self) -> None:
        """Herramienta activa y estado de la pizarra."""
        c = self.ctrl
        if c.tool in self.tool_buttons:
            self.tool_group.setExclusive(True)
            self.tool_buttons[c.tool].setChecked(True)
        else:  # figura del menú o sello: ningún botón principal marcado
            self.tool_group.setExclusive(False)
            for b in self.tool_buttons.values():
                b.setChecked(False)
        self.more_shapes_btn.setChecked(c.tool in EXTRA_SHAPES)
        self.more_shapes_btn.setIcon(icons.icon(TOOL_SPECS[c.extra_shape].icon if c.tool in EXTRA_SHAPES
                                                else "shapes_more"))
        self.stamp_btn.setChecked(c.tool == Tool.STAMP)
        self.note_btn.setChecked(c.tool == Tool.NOTE)
        self.instruments_btn.setChecked(c.any_instrument)
        self.keys_btn.setChecked(c.show_keys)
        self.touch_btn.setChecked(c.touch_mode)
        self.stamp_btn.setIcon(icons.icon("stamp_" + c.stamp_kind if c.tool == Tool.STAMP else "stamp"))
        self.draw_btn.setChecked(c.visible and c.drawing)
        self.mouse_btn.setChecked(c.visible and not c.drawing)
        self.hide_btn.setChecked(not c.visible)
        self.opts_btn.setEnabled(self.menus.has_options())
        # (de la página 100 en adelante no caben los dos números: solo el actual; el total, al pulsarlo)
        pages = f"{c.page_index + 1}/{len(c.pages)}"
        fits = self.page_btn.fontMetrics().horizontalAdvance(pages) <= self.page_btn.width() - 2
        self.page_btn.setText(pages if fits else str(c.page_index + 1))

    def _sync_options(self) -> None:
        """Opciones de la herramienta."""
        c = self.ctrl
        self.brush_combo.setVisible(c.tool == Tool.BRUSH)
        self.brush_combo.setCurrentIndex(self.brush_combo.findData(c.brush_type.value))

        self.fill_btn.setVisible(c.tool in FILLABLE_SHAPES)
        self.fill_btn.setChecked(c.fill_shapes)
        self.recognize_btn.setVisible(c.tool in RECOGNIZABLE_TOOLS)
        self.recognize_btn.setChecked(c.recognize_shapes)
        self.bold_btn.setVisible(c.tool in (Tool.TEXT, Tool.NOTE))
        self.bold_btn.setChecked(c.text_bold)

    def _sync_color(self) -> None:
        """Color actual y paleta (depende del fondo)."""
        c = self.ctrl
        col = c.color
        text_color = "#000000" if col.lightness() > 140 else "#ffffff"
        css = f"background: {col.name()}; color: {text_color};"
        if css != self._color_css:  # (cambiar la hoja de estilo re-estiliza y repinta el botón)
            self._color_css = css
            self.color_btn.setText(color_name(col.name()))
            self.color_btn.setStyleSheet(css)
        palette = palette_for(c.background)
        if palette != self._swatch_colors:
            self._swatch_colors = palette
            for b, name in zip(self.swatch_buttons, palette):
                b.setToolTip(color_name(name))
                b.setStyleSheet(f"background: {name};")

    def _sync_sliders(self) -> None:
        """Grosor y opacidad."""
        c = self.ctrl
        spec = TOOL_SPECS[c.tool]
        self.size_slider.setRange(spec.min_size, spec.max_size)
        self.size_slider.setValue(int(c.size_for(c.tool)))
        what = {Tool.TEXT: "Letra", Tool.NOTE: "Letra", Tool.LASER: "Tamaño",
                Tool.STAMP: "Tamaño"}.get(c.tool, "Grosor")
        self.size_label.setText(f"{what}: {int(c.size_for(c.tool))} px")
        self.size_label.setToolTip(spec.label)
        sized = c.tool not in UNSIZED_TOOLS  # seleccionar y tapar zona no tienen grosor
        self.size_label.setVisible(sized)
        self.size_slider.setVisible(sized)

        self.opacity_label.setVisible(spec.has_opacity)
        self.opacity_slider.setVisible(spec.has_opacity)
        self.opacity_slider.setValue(int(c.opacity_for(c.tool)))
        self.opacity_label.setText(f"Opacidad: {int(c.opacity_for(c.tool))} %")

    def _sync_page(self) -> None:
        """Fondo, presentación, páginas y zoom."""
        c = self.ctrl
        self.bg_combo.setCurrentIndex(max(0, self.bg_combo.findData(c.background)))
        self.pattern_combo.setCurrentIndex(max(0, self.pattern_combo.findData(c.pattern)))
        self.spot_btn.setChecked(c.spotlight)
        self.curtain_btn.setChecked(c.curtain_active)
        self.highlight_btn.setChecked(c.highlight)
        self.page_label.setText(f"PÁGINA {c.page_index + 1} DE {len(c.pages)}")
        self.prev_btn.setEnabled(c.page_index > 0)
        self.next_btn.setEnabled(c.page_index < len(c.pages) - 1)
        self.more_btn.setChecked(c.tool not in BASIC_TOOLS and c.tool != Tool.NOTE)
        self.zoom_btn.setChecked(c.zoom_active)

    def _sync_shaped(self) -> tuple:
        """Controles que sync() muestra u oculta según la herramienta."""
        return (self.brush_combo, self.fill_btn, self.recognize_btn, self.bold_btn, self.size_label,
                self.size_slider, self.opacity_label, self.opacity_slider)

    # ------------------------------------------------------------------ ventana

    def dispose(self) -> None:
        """La barra se va a sustituir: sus atajos dejan de responder ya (antes de destruirla)."""
        self.shortcuts.disable()

    def closeEvent(self, ev):  # noqa: N802
        """Alt+F4 sobre esta ventana cierra todo el programa, nunca solo esta ventana."""
        if self.ctrl.shutting_down:
            super().closeEvent(ev)
            return
        ev.ignore()
        self.ctrl.request_close()

    def moveEvent(self, e):  # noqa: N802
        super().moveEvent(e)
        self.placement.moved()

    # ------------------------------------------------------------------ tamaño y posición

    def refit(self) -> None:
        self.placement.refit()

    def set_two_columns(self, two: bool) -> None:
        self.placement.set_two_columns(two)

    def update_orientation(self) -> None:
        self.placement.update_orientation()

    def keep_on_screen(self) -> None:
        self.placement.keep_on_screen()

    def restore_position(self) -> None:
        self.placement.restore_position()

    def adopt_position(self, pos: QPoint, user_pos: QPoint | None) -> None:
        self.placement.adopt_position(pos, user_pos)

    def save_position(self) -> None:
        self.placement.save_position()

    # ------------------------------------------------------------------ puentes temporales
    # (nombres de antes de repartir la clase, para las pruebas y el manual; se quitan al final)

    def build_shapes_menu(self) -> QMenu:
        return self.menus.build_shapes_menu()

    def build_timer_menu(self) -> QMenu:
        return self.menus.build_timer_menu()

    def build_notes_menu(self) -> QMenu:
        return self.menus.build_notes_menu()

    def build_curtain_menu(self) -> QMenu:
        return self.menus.build_curtain_menu()

    def build_instruments_menu(self) -> QMenu:
        return self.menus.build_instruments_menu()

    def build_options_menu(self) -> QMenu:
        return self.menus.build_options_menu()

    def build_page_menu(self) -> QMenu:
        return self.menus.build_page_menu()

    def build_basic_menu(self) -> QMenu:
        return self.menus.build_basic_menu()

    def build_templates_menu(self) -> QMenu:
        return self.menus.build_templates_menu()

    def build_spotlight_menu(self) -> QMenu:
        return self.menus.build_spotlight_menu()

    @property
    def _shortcuts(self) -> list:
        return self.shortcuts.items

    @property
    def _user_pos(self) -> QPoint | None:
        return self.placement.user_pos

    @_user_pos.setter
    def _user_pos(self, pos: QPoint | None) -> None:
        self.placement.user_pos = pos

    def _move_auto(self, pos: QPoint) -> None:
        self.placement.move_auto(pos)
