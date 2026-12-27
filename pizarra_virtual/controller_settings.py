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
        s = self.ctrl.settings

        def flag(key: str) -> bool:
            return str(s.value(key, "false")).lower() == "true"

        def tool():
            self.ctrl.tool = Tool(s.value("tool", self.ctrl.tool.value))
            if self.ctrl.tool == Tool.LASER:
                self.ctrl.tool = Tool.BRUSH  # al arrancar no se oculta el cursor

        def brush():
            self.ctrl.brush_type = BrushType(s.value("brush", self.ctrl.brush_type.value))

        def color():
            col = QColor(str(s.value("color", DEFAULT_COLOR)))
            if col.isValid():
                self.ctrl.color = col

        def amounts(key, store):
            raw = s.value(key)
            if raw:
                for k, v in json.loads(str(raw)).items():
                    if k in Tool._value2member_map_:
                        spec = TOOL_SPECS[Tool(k)]
                        lo, hi = (spec.min_size, spec.max_size) if key == "sizes" else (5, 100)
                        try:
                            store[Tool(k)] = max(lo, min(hi, int(v)))
                        except (TypeError, ValueError):
                            pass

        def flags():
            self.ctrl.fill_shapes = flag("fill")
            self.ctrl.text_bold = flag("text_bold")
            self.ctrl.recognize_shapes = flag("recognize_shapes")

        def stamp():
            kind = str(s.value("stamp_kind", "check"))
            self.ctrl.stamp_kind = kind if kind in STAMPS else "check"

        def extra():
            value = str(s.value("extra_shape", Tool.HEXAGON.value))
            self.ctrl.extra_shape = Tool(value) if value in Tool._value2member_map_ and Tool(value) in EXTRA_SHAPES \
                else Tool.HEXAGON

        def page():
            bg = str(s.value("background", "transparent"))
            self.ctrl.page.background = bg if bg in BACKGROUNDS else "transparent"
            pat = str(s.value("pattern", "none"))
            self.ctrl.page.pattern = pat if pat in PATTERNS else "none"

        def spotlight():
            self.ctrl.spotlight_radius = max(SPOTLIGHT_MIN, min(SPOTLIGHT_MAX, int(s.value("spotlight_radius",
                                                                                    SPOTLIGHT_DEFAULT))))

        def choices():
            shape = str(s.value("spotlight_shape", "circle"))
            self.ctrl.spotlight_shape = shape if shape in SPOTLIGHT_SHAPES else "circle"
            note = str(s.value("note_color", "yellow"))
            self.ctrl.note_color = note if note in NOTE_COLORS else "yellow"
            side = str(s.value("curtain_side", "top"))
            self.ctrl.curtain_side = side if side in CURTAIN_SIDES else "top"

        def modes():
            basic = s.value("basic_toolbar")
            if basic is not None:  # si nunca se eligió, depende del alto de la pantalla
                self.ctrl.basic_toolbar = str(basic).lower() == "true"
                self.ctrl._basic_chosen = True
            touch = s.value("touch_mode")
            if touch is not None:  # si nunca se eligió, depende de si hay pantalla táctil
                self.ctrl.touch_mode = str(touch).lower() == "true"
                self.ctrl._touch_chosen = True

        for step in (tool, brush, color, lambda: amounts("sizes", self.ctrl.sizes),
                     lambda: amounts("opacities", self.ctrl.opacities), flags, stamp, extra, page, spotlight,
                     choices, modes):
            try:
                step()
            except Exception:  # ajuste dañado: se queda el valor por defecto
                log.exception("Ajuste no válido; se usa su valor por defecto")
        self.ctrl._adapt_color()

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
