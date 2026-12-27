"""Ajustes que se recuerdan de una vez para otra (herramienta, colores, grosores, fondo…)."""
from __future__ import annotations

import json
import logging

from PySide6.QtGui import QColor

from .controller_part import ControllerPart
from .controller_presentation import SPOTLIGHT_DEFAULT, SPOTLIGHT_MAX, SPOTLIGHT_MIN, SPOTLIGHT_SHAPES
from .tools import (
    BACKGROUNDS, CURTAIN_SIDES, DEFAULT_COLOR, EXTRA_SHAPES, NOTE_COLORS, PATTERNS, STAMPS, TOOL_SPECS, BrushType,
    Tool,
)

log = logging.getLogger(__name__)


class SettingsStore(ControllerPart):
    def _load_settings(self) -> None:
        """Lee los ajustes guardados. Cada uno por separado: si uno está dañado (p. ej. al volver a
        una versión anterior) solo ese vuelve a su valor por defecto."""
        for step in (self._load_tool, self._load_brush, self._load_color,
                     lambda: self._load_amounts("sizes", self.ctrl.sizes),
                     lambda: self._load_amounts("opacities", self.ctrl.opacities),
                     self._load_flags, self._load_stamp, self._load_extra, self._load_page, self._load_spotlight,
                     self._load_choices, self._load_modes):
            try:
                step()
            except Exception:  # ajuste dañado: se queda el valor por defecto
                log.exception("Ajuste no válido; se usa su valor por defecto")
        self.ctrl._adapt_color()

    def _flag(self, key: str) -> bool:
        return str(self.ctrl.settings.value(key, "false")).lower() == "true"

    def _load_tool(self) -> None:
        self.ctrl.tool = Tool(self.ctrl.settings.value("tool", self.ctrl.tool.value))
        if self.ctrl.tool == Tool.LASER:
            self.ctrl.tool = Tool.BRUSH  # al arrancar no se oculta el cursor

    def _load_brush(self) -> None:
        self.ctrl.brush_type = BrushType(self.ctrl.settings.value("brush", self.ctrl.brush_type.value))

    def _load_color(self) -> None:
        col = QColor(str(self.ctrl.settings.value("color", DEFAULT_COLOR)))
        if col.isValid():
            self.ctrl.color = col

    def _load_amounts(self, key, store) -> None:
        """Grosores u opacidades: solo las herramientas conocidas, y dentro de sus límites."""
        raw = self.ctrl.settings.value(key)
        if raw:
            for k, v in json.loads(str(raw)).items():
                if k in Tool._value2member_map_:
                    spec = TOOL_SPECS[Tool(k)]
                    lo, hi = (spec.min_size, spec.max_size) if key == "sizes" else (5, 100)
                    try:
                        store[Tool(k)] = max(lo, min(hi, int(v)))
                    except (TypeError, ValueError):
                        pass

    def _load_flags(self) -> None:
        self.ctrl.fill_shapes = self._flag("fill")
        self.ctrl.text_bold = self._flag("text_bold")
        self.ctrl.recognize_shapes = self._flag("recognize_shapes")

    def _load_stamp(self) -> None:
        kind = str(self.ctrl.settings.value("stamp_kind", "check"))
        self.ctrl.stamp_kind = kind if kind in STAMPS else "check"

    def _load_extra(self) -> None:
        value = str(self.ctrl.settings.value("extra_shape", Tool.HEXAGON.value))
        self.ctrl.extra_shape = Tool(value) if value in Tool._value2member_map_ and Tool(value) in EXTRA_SHAPES \
            else Tool.HEXAGON

    def _load_page(self) -> None:
        bg = str(self.ctrl.settings.value("background", "transparent"))
        self.ctrl.page.background = bg if bg in BACKGROUNDS else "transparent"
        pat = str(self.ctrl.settings.value("pattern", "none"))
        self.ctrl.page.pattern = pat if pat in PATTERNS else "none"

    def _load_spotlight(self) -> None:
        self.ctrl.spotlight_radius = max(SPOTLIGHT_MIN, min(SPOTLIGHT_MAX, int(
            self.ctrl.settings.value("spotlight_radius", SPOTLIGHT_DEFAULT))))

    def _load_choices(self) -> None:
        """Forma del foco, papel de las notas y lado de la cortina."""
        shape = str(self.ctrl.settings.value("spotlight_shape", "circle"))
        self.ctrl.spotlight_shape = shape if shape in SPOTLIGHT_SHAPES else "circle"
        note = str(self.ctrl.settings.value("note_color", "yellow"))
        self.ctrl.note_color = note if note in NOTE_COLORS else "yellow"
        side = str(self.ctrl.settings.value("curtain_side", "top"))
        self.ctrl.curtain_side = side if side in CURTAIN_SIDES else "top"

    def _load_modes(self) -> None:
        basic = self.ctrl.settings.value("basic_toolbar")
        if basic is not None:  # si nunca se eligió, depende del alto de la pantalla
            self.ctrl.basic_toolbar = str(basic).lower() == "true"
            self.ctrl._basic_chosen = True
        touch = self.ctrl.settings.value("touch_mode")
        if touch is not None:  # si nunca se eligió, depende de si hay pantalla táctil
            self.ctrl.touch_mode = str(touch).lower() == "true"
            self.ctrl._touch_chosen = True

    def _save_settings(self) -> None:
        s = self.ctrl.settings
        s.setValue("tool", self.ctrl.tool.value)
        s.setValue("brush", self.ctrl.brush_type.value)
        s.setValue("color", self.ctrl.color.name())
        s.setValue("sizes", json.dumps({t.value: v for t, v in self.ctrl.sizes.items()}))
        s.setValue("opacities", json.dumps({t.value: v for t, v in self.ctrl.opacities.items()}))
        s.setValue("fill", "true" if self.ctrl.fill_shapes else "false")
        s.setValue("text_bold", "true" if self.ctrl.text_bold else "false")
        s.setValue("stamp_kind", self.ctrl.stamp_kind)
        s.setValue("recognize_shapes", "true" if self.ctrl.recognize_shapes else "false")
        s.setValue("extra_shape", self.ctrl.extra_shape.value)
        s.setValue("background", self.ctrl.background)
        s.setValue("pattern", self.ctrl.pattern)
        s.setValue("spotlight_radius", self.ctrl.spotlight_radius)
        s.setValue("spotlight_shape", self.ctrl.spotlight_shape)
        s.setValue("note_color", self.ctrl.note_color)
        s.setValue("curtain_side", self.ctrl.curtain_side)
        # Solo si el usuario los eligió: si no, se siguen detectando solos (pantalla táctil, alto)
        if self.ctrl._touch_chosen:
            s.setValue("touch_mode", "true" if self.ctrl.touch_mode else "false")
        if self.ctrl._basic_chosen:
            s.setValue("basic_toolbar", "true" if self.ctrl.basic_toolbar else "false")
        s.sync()
