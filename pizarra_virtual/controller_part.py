"""Piezas del controlador: cada parte lleva sus propios datos y el controlador reenvía sus nombres."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller


class ControllerPart(QObject):
    """Parte del controlador. Es un QObject hijo suyo para que Qt corte sus avisos y temporizadores
    cuando el controlador se destruye."""

    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.ctrl = ctrl
