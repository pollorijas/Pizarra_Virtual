"""Aspecto de la barra: hojas de estilo y tamaño de los botones."""
from __future__ import annotations

import re

STYLE = """
#panel { background: rgba(30, 32, 37, 245); border: 1px solid #3b3f47; border-radius: 10px; }
QToolButton { border: none; border-radius: 6px; background: transparent; color: #e6e8eb; padding: 2px; }
QToolButton:hover { background: #3a3e47; }
QToolButton:checked { background: #2f6fd1; }
QToolButton#mode { font-weight: 600; text-align: left; padding: 4px 6px; background: #3a3e47; }
QToolButton#mode:checked { background: #2f6fd1; }
QToolButton#seg { font-size: 10px; font-weight: 600; padding: 2px 0px; background: #3a3e47; }
QToolButton#seg:checked { background: #2f6fd1; }
QToolButton::menu-indicator { image: none; }
QLabel { color: #c9ccd1; font-size: 11px; }
QLabel#title { color: #ffffff; font-weight: 600; font-size: 12px; }
QLabel#section { color: #8f949c; font-size: 10px; font-weight: 600; }
QToolButton:disabled { background: transparent; }
QComboBox { background: #2a2d33; color: #e6e8eb; border: 1px solid #454a53; border-radius: 5px;
            padding: 2px 6px; font-size: 11px; }
QComboBox QAbstractItemView { background: #2a2d33; color: #e6e8eb; selection-background-color: #2f6fd1; }
QSlider::groove:horizontal { height: 4px; background: #4a4e57; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #4f9cf9; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: #e6e8eb; }
QPushButton#swatch { border: 1px solid #5a5f69; border-radius: 4px; }
QPushButton#swatch:hover { border: 2px solid #ffffff; }
QPushButton#current { border: 1px solid #5a5f69; border-radius: 5px; font-size: 11px; font-weight: 600; }
QMenu { background: #2a2d33; color: #e6e8eb; border: 1px solid #454a53; }
QMenu::item { padding: 5px 18px; }
QMenu::item:selected { background: #2f6fd1; }
"""

BTN = 32
# Modo táctil: además de los botones más grandes, letras, menús y deslizadores más cómodos para el dedo
TOUCH_STYLE = """
QLabel { font-size: 14px; }
QLabel#title { font-size: 15px; }
QLabel#section { font-size: 12px; }
QComboBox { font-size: 14px; padding: 6px 8px; }
QToolButton { font-size: 13px; }
QToolButton#seg { font-size: 13px; }
QSlider::groove:horizontal { height: 8px; border-radius: 4px; }
QSlider::handle:horizontal { width: 26px; height: 26px; margin: -9px 0; border-radius: 13px; }
QMenu { font-size: 15px; }
QMenu::item { padding: 11px 26px; }
"""


def touch_style(ratio: float) -> str:
    """Estilo táctil; si la barra se redujo para caber, sus letras se reducen con los botones."""
    if ratio >= 1:
        return TOUCH_STYLE
    return re.sub(r"(-?\d+)px", lambda m: f"{round(int(m[1]) * ratio)}px", TOUCH_STYLE)


def scoped(css: str) -> str:
    """Limita el estilo oscuro a los controles de la barra (los que están dentro de «#panel»).

    Los diálogos (guardar cambios, ayuda, eliminar página…) son hijos de la barra y heredarían
    su letra clara sobre el fondo claro de Windows, y no se leerían. Los menús sí se mantienen
    oscuros (también los que se abren fuera del panel).
    """
    return "\n".join("#panel " + line if line.startswith("Q") and not line.startswith("QMenu") else line
                      for line in css.splitlines())
