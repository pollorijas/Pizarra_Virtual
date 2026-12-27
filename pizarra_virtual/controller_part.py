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


class forward:  # noqa: N801 (se usa como una función)
    """Atributo del controlador que en realidad vive en una de sus partes (se lee y se escribe allí).

    ``notify = forward("tray_icon")`` hace que ``ctrl.notify`` sea ``ctrl.tray_icon.notify``.
    """

    def __init__(self, part: str):
        self.part = part

    def __set_name__(self, owner, name: str) -> None:
        self.name = name

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        return getattr(getattr(obj, self.part), self.name)

    def __set__(self, obj, value) -> None:
        setattr(getattr(obj, self.part), self.name, value)
