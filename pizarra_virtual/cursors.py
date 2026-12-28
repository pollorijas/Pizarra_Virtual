"""Cursores del lienzo: muestran el tamaño real de la herramienta o la vista previa del sello."""
from __future__ import annotations

import dataclasses
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPen, QPixmap

from . import render
from .overlay_part import TRANSPARENT
from .tools import SHAPE_TOOLS, Tool


def make_stamp_cursor(stamp, view_size: float, dpr: float) -> QCursor:
    """Cursor con la vista previa del sello (semitransparente), centrado en el punto del clic."""
    d = max(12.0, min(float(view_size), 200.0))
    side = int(math.ceil(d * 1.3)) | 1
    pm = QPixmap(max(1, int(math.ceil(side * dpr))), max(1, int(math.ceil(side * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(TRANSPARENT)
    p = QPainter(pm)
    p.setOpacity(0.6)
    render.draw_stamp(p, dataclasses.replace(stamp, size=d, x=side / 2, y=side / 2))
    p.end()
    return QCursor(pm, side // 2, side // 2)


def make_tool_cursor(tool: Tool, size: float, dpr: float) -> QCursor:
    """Cursor que muestra el tamaño real del pincel / goma (``size`` ya en píxeles de la vista).

    Hasta 180 px: un trazo o una goma más grandes se muestran con un círculo de 180 px (los
    cursores muy grandes no se dibujan bien en todos los sistemas).
    """
    if tool in SHAPE_TOOLS or tool in (Tool.STAMP, Tool.COVER):
        return QCursor(Qt.CursorShape.CrossCursor)
    if tool == Tool.SELECT:
        return QCursor(Qt.CursorShape.ArrowCursor)
    if tool in (Tool.TEXT, Tool.NOTE):
        return QCursor(Qt.CursorShape.IBeamCursor)
    if tool == Tool.LASER:
        return QCursor(Qt.CursorShape.BlankCursor)  # el punto láser lo dibuja la pizarra
    d = max(4.0, min(float(size), 180.0))
    side = int(math.ceil(d + 6))
    if tool in (Tool.PEN, Tool.PENCIL):
        side = max(side, 21)  # cruz de precisión visible aunque el trazo sea fino
    if side % 2 == 0:
        side += 1
    pm = QPixmap(max(1, int(math.ceil(side * dpr))), max(1, int(math.ceil(side * dpr))))
    pm.setDevicePixelRatio(dpr)
    pm.fill(TRANSPARENT)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = side / 2.0
    if tool == Tool.HIGHLIGHTER:
        hw = max(2.0, d * render.HIGHLIGHTER_RATIO)
        rect = QRectF(c - hw / 2, c - d / 2, hw, d)
    else:
        rect = QRectF(c - d / 2, c - d / 2, d, d)
    for color, width in ((QColor(255, 255, 255, 230), 3.0), (QColor(0, 0, 0, 230), 1.2)):
        p.setPen(QPen(color, width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if tool == Tool.HIGHLIGHTER:
            p.drawRect(rect)
        else:
            p.drawEllipse(rect)
        if tool in (Tool.PEN, Tool.PENCIL):
            gap = d / 2 + 2
            for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p.drawLine(QPointF(c + sx * gap, c + sy * gap), QPointF(c + sx * (c - 1), c + sy * (c - 1)))
    # punto central para precisión
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 200))
    p.drawEllipse(QPointF(c, c), 1.0, 1.0)
    p.end()
    return QCursor(pm, int(c), int(c))
