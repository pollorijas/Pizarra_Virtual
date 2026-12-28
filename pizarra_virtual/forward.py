"""Reenvío de atributos: una clase grande delega en sus partes sin que cambien sus nombres."""
from __future__ import annotations


class forward:  # noqa: N801 (se usa como una función)
    """Atributo que en realidad vive en una de las partes del objeto (se lee y se escribe allí).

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
