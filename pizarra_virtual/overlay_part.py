"""Piezas de la superposición: cada parte lleva sus propios datos y la superposición reenvía sus nombres."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSize, Qt
from PySide6.QtGui import QImage

if TYPE_CHECKING:  # pragma: no cover
    from .overlay import Overlay

_FMT = QImage.Format.Format_ARGB32_Premultiplied
TRANSPARENT = Qt.GlobalColor.transparent


def now_ms() -> float:
    return time.monotonic() * 1000.0


def new_image(size: QSize, dpr: float) -> QImage:
    img = QImage(size, _FMT)
    img.setDevicePixelRatio(dpr)
    img.fill(TRANSPARENT)
    return img


class OverlayPart(QObject):
    """Parte de la superposición. Es un QObject hijo suyo para que Qt corte sus temporizadores
    cuando la ventana se destruye."""

    def __init__(self, ov: "Overlay"):
        super().__init__(ov)
        self.ov = ov
        self.ctrl = ov.ctrl
