"""Iconos vectoriales dibujados con QPainter (sin archivos externos, nítidos en cualquier DPI)."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient,
)

FG = "#e6e8eb"


def _pen(c: QColor, w: float = 1.8) -> QPen:
    pen = QPen(c, w)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _poly(*pts) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in pts])


# Cada función dibuja en un espacio de 24x24.

def _brush(p, c):
    p.setPen(_pen(c, 2.4))
    p.drawLine(QPointF(20, 4), QPointF(13, 11))
    path = QPainterPath()
    path.moveTo(13.5, 12.5)
    path.quadTo(14.5, 18, 9, 20)
    path.quadTo(5.5, 21.2, 3, 21)
    path.quadTo(5, 19, 5, 16.5)
    path.quadTo(6, 11, 11.5, 10.5)
    path.closeSubpath()
    p.setPen(_pen(c, 1.2))
    p.setBrush(c)
    p.drawPath(path)


def _pencil(p, c):
    p.translate(12, 12)
    p.rotate(45)
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(-3, -10, 6, 14))
    p.drawLine(QPointF(-3, -7), QPointF(3, -7))
    p.drawPolygon(_poly((-3, 4), (3, 4), (0, 10)))
    p.setBrush(c)
    p.drawPolygon(_poly((-1, 8), (1, 8), (0, 10)))


def _pen_nib(p, c):
    p.translate(12, 12)
    p.rotate(45)
    path = QPainterPath()
    path.moveTo(0, 11)
    path.lineTo(-5, 1)
    path.quadTo(-5, -5, -3, -9)
    path.lineTo(3, -9)
    path.quadTo(5, -5, 5, 1)
    path.closeSubpath()
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.drawLine(QPointF(0, 10), QPointF(0, 2))
    p.setBrush(c)
    p.drawEllipse(QPointF(0, 0.5), 1.3, 1.3)


def _highlighter(p, c):
    p.fillRect(QRectF(2, 18.5, 20, 4), QColor(255, 225, 0, 190))
    p.translate(13, 9)
    p.rotate(45)
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(-4, -9, 8, 10))
    p.setBrush(c)
    p.drawPolygon(_poly((-4, 1), (4, 1), (2.5, 6), (-2.5, 6)))


def _eraser(p, c):
    p.setPen(_pen(c, 1.6))
    p.drawLine(QPointF(8, 21), QPointF(21, 21))
    p.translate(12, 12)
    p.rotate(-45)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(-9, -4.5, 18, 9), 1.5, 1.5)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(-9, -4.5, 8, 9), 1.5, 1.5)


def _rect(p, c):
    p.setPen(_pen(c, 2))
    p.drawRect(QRectF(4, 6, 16, 12))


def _ellipse(p, c):
    p.setPen(_pen(c, 2))
    p.drawEllipse(QRectF(3, 5, 18, 14))


def _triangle(p, c):
    p.setPen(_pen(c, 2))
    p.drawPolygon(_poly((12, 4), (21, 19.5), (3, 19.5)))


def _line(p, c):
    p.setPen(_pen(c, 2.2))
    p.drawLine(QPointF(4, 20), QPointF(20, 4))


def _arrow(p, c):
    p.setPen(_pen(c, 2.2))
    p.drawLine(QPointF(4, 20), QPointF(16, 8))
    p.setBrush(c)
    p.setPen(_pen(c, 1.2))
    p.drawPolygon(_poly((20.5, 3.5), (11.5, 6.5), (17.5, 12.5)))


def _undo(p, c):
    path = QPainterPath()
    path.moveTo(5, 10)
    path.lineTo(14, 10)
    path.cubicTo(21, 10, 21, 20, 14, 20)
    path.lineTo(9, 20)
    p.setPen(_pen(c, 2))
    p.drawPath(path)
    p.drawPolyline(_poly((9, 6), (5, 10), (9, 14)))


def _redo(p, c):
    p.translate(24, 0)
    p.scale(-1, 1)
    _undo(p, c)


def _trash(p, c):
    p.setPen(_pen(c, 1.8))
    p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
    p.drawPolyline(_poly((9, 6.5), (9, 4), (15, 4), (15, 6.5)))
    p.drawPolyline(_poly((6, 6.5), (7.5, 20.5), (16.5, 20.5), (18, 6.5)))
    p.drawLine(QPointF(10.3, 10), QPointF(10.6, 17))
    p.drawLine(QPointF(13.7, 10), QPointF(13.4, 17))


def _camera(p, c):
    p.setPen(_pen(c, 1.8))
    p.drawRoundedRect(QRectF(3, 7, 18, 13), 2.5, 2.5)
    p.drawPolyline(_poly((8, 7), (9.5, 4.5), (14.5, 4.5), (16, 7)))
    p.drawEllipse(QPointF(12, 13.5), 3.6, 3.6)


def _folder(p, c):
    p.setPen(_pen(c, 1.8))
    p.drawPolygon(_poly((3, 5.5), (9, 5.5), (11, 8), (21, 8), (21, 19), (3, 19)))


def _eye(p, c):
    path = QPainterPath()
    path.moveTo(2, 12)
    path.quadTo(12, 2, 22, 12)
    path.quadTo(12, 22, 2, 12)
    p.setPen(_pen(c, 1.8))
    p.drawPath(path)
    p.setBrush(c)
    p.drawEllipse(QPointF(12, 12), 3, 3)


def _eye_off(p, c):
    _eye(p, c)
    p.setPen(_pen(c, 2))
    p.drawLine(QPointF(4, 4), QPointF(20, 20))


def _power(p, c):
    p.setPen(_pen(c, 2))
    p.drawArc(QRectF(5, 5.5, 14, 14), 125 * 16, 290 * 16)
    p.drawLine(QPointF(12, 3), QPointF(12, 11))


def _mouse(p, c):
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(_poly((6, 3), (6, 19), (10, 15.2), (12.8, 21), (15.4, 19.8), (12.6, 14.2), (18, 14)))


def _help(p, c):
    p.setPen(_pen(c, 1.8))
    p.drawEllipse(QPointF(12, 12), 9, 9)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(13)
    p.setFont(f)
    p.drawText(QRectF(3, 3, 18, 18), Qt.AlignmentFlag.AlignCenter, "?")


def _zoom(p, c):
    p.setPen(_pen(c, 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(10, 10), 6.5, 6.5)
    p.setPen(_pen(c, 2.8))
    p.drawLine(QPointF(15, 15), QPointF(21, 21))
    p.setPen(_pen(c, 1.7))
    p.drawLine(QPointF(7, 10), QPointF(13, 10))
    p.drawLine(QPointF(10, 7), QPointF(10, 13))


def _text(p, c):
    f = QFont()
    f.setFamilies(["Georgia", "Times New Roman", "serif"])
    f.setBold(True)
    f.setPixelSize(19)
    p.setFont(f)
    p.setPen(c)
    p.drawText(QRectF(2, 1, 20, 22), Qt.AlignmentFlag.AlignCenter, "T")
    p.setPen(_pen(c, 1.4))
    p.drawLine(QPointF(17.5, 15), QPointF(17.5, 22))


def _laser(p, c):
    red = QColor(255, 70, 70)
    g = QRadialGradient(QPointF(12, 12), 7)
    g.setColorAt(0, QColor(255, 255, 255))
    g.setColorAt(0.35, red)
    g.setColorAt(1, QColor(255, 70, 70, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(12, 12), 7, 7)
    p.setPen(_pen(c, 1.6))
    for a, b in (((12, 1.5), (12, 4.5)), ((12, 19.5), (12, 22.5)), ((1.5, 12), (4.5, 12)), ((19.5, 12), (22.5, 12)),
                 ((4.5, 4.5), (6.5, 6.5)), ((17.5, 17.5), (19.5, 19.5)), ((4.5, 19.5), (6.5, 17.5)),
                 ((17.5, 6.5), (19.5, 4.5))):
        p.drawLine(QPointF(*a), QPointF(*b))


def _spotlight(p, c):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c.red(), c.green(), c.blue(), 70))
    p.drawRoundedRect(QRectF(2, 3, 20, 18), 3, 3)
    p.setBrush(QColor(255, 225, 90))
    p.drawEllipse(QPointF(12, 12), 5.5, 5.5)
    p.setPen(_pen(c, 1.4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(2, 3, 20, 18), 3, 3)


def _curtain(p, c):
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(3, 3, 18, 18))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    p.drawRect(QRectF(3, 11, 18, 10))
    p.setBrush(QColor(80, 140, 230))
    p.drawRect(QRectF(3, 10, 18, 2))
    p.setPen(_pen(c, 1.6))
    p.drawPolyline(_poly((9, 6), (12, 8.5), (15, 6)))


def _highlight(p, c):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 220, 0, 120))
    p.drawEllipse(QPointF(10, 10), 8.5, 8.5)
    p.setPen(_pen(c, 1.5))
    p.setBrush(QColor(30, 32, 37))
    p.drawPolygon(_poly((8, 6), (8, 20), (11.5, 16.6), (14, 22), (16.3, 21), (13.8, 15.8), (18.5, 15.5)))


def _page_prev(p, c):
    p.setPen(_pen(c, 2.2))
    p.drawPolyline(_poly((15, 5), (8, 12), (15, 19)))


def _page_next(p, c):
    p.setPen(_pen(c, 2.2))
    p.drawPolyline(_poly((9, 5), (16, 12), (9, 19)))


def _page_add(p, c):
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(_poly((5, 3), (14, 3), (19, 8), (19, 21), (5, 21)))
    p.drawPolyline(_poly((14, 3), (14, 8), (19, 8)))
    p.setPen(_pen(c, 2))
    p.drawLine(QPointF(12, 11), QPointF(12, 18))
    p.drawLine(QPointF(8.5, 14.5), QPointF(15.5, 14.5))


def _file(p, c):
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(_poly((5, 3), (14, 3), (19, 8), (19, 21), (5, 21)))
    p.drawPolyline(_poly((14, 3), (14, 8), (19, 8)))
    for y in (12, 15, 18):
        p.drawLine(QPointF(8, y), QPointF(16, y))


def _save(p, c):
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(_poly((4, 4), (17, 4), (20, 7), (20, 20), (4, 20)))
    p.drawRect(QRectF(8, 4, 8, 5))
    p.drawRect(QRectF(7, 13, 10, 7))


def _pdf(p, c):
    _file(p, c)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(220, 60, 60))
    p.drawRoundedRect(QRectF(2, 12, 15, 8), 2, 2)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(8)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRectF(2, 12, 15, 8), Qt.AlignmentFlag.AlignCenter, "PDF")


def _bold(p, c):
    f = QFont()
    f.setBold(True)
    f.setPixelSize(17)
    p.setFont(f)
    p.setPen(c)
    p.drawText(QRectF(2, 2, 20, 20), Qt.AlignmentFlag.AlignCenter, "B")


def _chevron_up(p, c):
    p.setPen(_pen(c, 2))
    p.drawPolyline(_poly((6, 15), (12, 9), (18, 15)))


def _chevron_down(p, c):
    p.setPen(_pen(c, 2))
    p.drawPolyline(_poly((6, 9), (12, 15), (18, 9)))


def _shape_icon(tool_value: str):
    """Icono de una figura dibujado con el mismo código que la pizarra (a doble escala y reducido,
    para que puntas de flecha y rótulos queden proporcionados en 24 px)."""
    def draw(p, c):
        from .items import ShapeItem
        from .render import draw_shape
        from .tools import LINEAR_SHAPES, Tool

        tool = Tool(tool_value)
        rgba = c.getRgb()
        if tool == Tool.BRACE:
            item = ShapeItem(tool, rgba, 3.4, 1.0, 16, 6, 30, 42)
        elif tool in LINEAR_SHAPES:
            item = ShapeItem(tool, rgba, 2.6, 1.0, 6, 42, 42, 6)
        elif tool == Tool.AXES:
            item = ShapeItem(tool, rgba, 2.0, 1.0, 4, 4, 44, 44)
        else:
            item = ShapeItem(tool, rgba, 3.4, 1.0, 7, 7, 41, 41)
        p.save()
        p.scale(0.5, 0.5)
        draw_shape(p, item)
        p.restore()
    return draw


def _stamp_icon(kind: str):
    def draw(p, c):
        from .items import StampItem
        from .render import draw_stamp

        draw_stamp(p, StampItem(kind, (229, 57, 53, 255), 20, 1.0, 12, 12, "1"))
    return draw


def _shapes_more(p, c):
    """Más figuras: un hexágono con un punto (hay más en el menú)."""
    _shape_icon("hexagon")(p, c)
    p.setPen(_pen(c, 1.4))
    p.setBrush(c)
    p.drawEllipse(QPointF(19.5, 19.5), 2.6, 2.6)


def _stamp(p, c):
    """Sello de goma."""
    p.setPen(_pen(c, 1.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(9, 3, 6, 8), 2, 2)
    p.drawLine(QPointF(12, 11), QPointF(12, 14))
    p.drawRoundedRect(QRectF(4, 14, 16, 4), 1.5, 1.5)
    p.drawLine(QPointF(5, 21), QPointF(19, 21))


def _templates(p, c):
    """Plantilla: recuadro central unido a tres ideas."""
    p.setPen(_pen(c, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(8, 9.5, 8, 5), 1.5, 1.5)
    for x, y in ((2, 2), (16, 2), (2, 17)):
        p.drawRoundedRect(QRectF(x, y, 6, 5), 1.2, 1.2)
    p.drawLine(QPointF(8, 9.5), QPointF(6.5, 7))
    p.drawLine(QPointF(16, 9.5), QPointF(17.5, 7))
    p.drawLine(QPointF(8, 14.5), QPointF(6.5, 17))
    p.setBrush(c)
    p.drawEllipse(QPointF(19, 19.5), 2.2, 2.2)


def _select(p, c):
    """Seleccionar: recuadro discontinuo y flecha del ratón."""
    pen = _pen(c, 1.4)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(2.5, 2.5, 14, 12))
    p.setPen(_pen(c, 1.2))
    p.setBrush(c)
    p.drawPolygon(_poly((11, 9), (11, 22), (14.2, 18.8), (16.6, 23.4), (18.6, 22.4), (16.3, 17.9), (20.5, 17.6)))


def _timer(p, c):
    """Temporizador: cronómetro con aguja."""
    p.setPen(_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12, 13.5), 8, 8)
    p.drawLine(QPointF(10, 2.5), QPointF(14, 2.5))
    p.drawLine(QPointF(12, 2.5), QPointF(12, 5.5))
    p.drawLine(QPointF(18.5, 6), QPointF(20, 4.5))
    p.drawLine(QPointF(12, 13.5), QPointF(15.5, 9.5))
    p.setBrush(c)
    p.drawEllipse(QPointF(12, 13.5), 1.3, 1.3)


def _paste(p, c):
    """Pegar: portapapeles con una imagen."""
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(4, 4, 16, 18), 2, 2)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(8.5, 2, 7, 4), 1.2, 1.2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(7.5, 9.5, 9, 9))
    p.setPen(_pen(c, 1.3))
    p.drawPolyline(_poly((8, 18), (11, 14.5), (13, 16.5), (14.5, 15), (16.5, 18)))


def _shapes_magic(p, c):
    """Formas perfectas: trazo ondulado que se convierte en círculo."""
    p.setPen(_pen(c, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(15, 13), 6.5, 6.5)
    path = QPainterPath()
    path.moveTo(2, 8)
    path.quadTo(4, 4, 6, 8)
    path.quadTo(8, 12, 10, 8)
    p.drawPath(path)
    p.drawLine(QPointF(5.5, 14), QPointF(8, 14))
    p.drawLine(QPointF(7, 12.5), QPointF(8.3, 14))
    p.drawLine(QPointF(7, 15.5), QPointF(8.3, 14))


def _note(p, c):
    """Nota adhesiva: papel amarillo con la esquina doblada y renglones."""
    paper = QPainterPath()
    paper.moveTo(4, 4)
    paper.lineTo(20, 4)
    paper.lineTo(20, 15)
    paper.lineTo(15, 20)
    paper.lineTo(4, 20)
    paper.closeSubpath()
    p.setPen(_pen(c, 1.3))
    p.setBrush(QColor(255, 225, 90))
    p.drawPath(paper)
    p.setBrush(QColor(200, 165, 40))
    p.drawPolygon(_poly((20, 15), (15, 15), (15, 20)))
    p.setPen(_pen(QColor(90, 70, 20), 1.3))
    p.drawLine(QPointF(7, 9), QPointF(17, 9))
    p.drawLine(QPointF(7, 12.5), QPointF(14, 12.5))


def _cover(p, c):
    """Tapar zona: rectángulo azul con un signo de interrogación sobre unas líneas de texto."""
    p.setPen(_pen(c, 1.4))
    for y in (5, 9, 19):
        p.drawLine(QPointF(3, y), QPointF(21, y))
    p.setPen(_pen(c, 1.2))
    p.setBrush(QColor(80, 140, 230))
    p.drawRoundedRect(QRectF(6, 11, 13, 6.5), 1.5, 1.5)
    f = QFont()
    f.setPixelSize(7)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRectF(6, 10.5, 13, 7.5), Qt.AlignmentFlag.AlignCenter, "?")


def _crop(p, c):
    """Recortar zona: dos escuadras cruzadas con un rectángulo discontinuo."""
    p.setPen(_pen(c, 2.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(_poly((6, 2), (6, 18), (22, 18)))
    p.drawPolyline(_poly((2, 6), (18, 6), (18, 22)))
    pen = _pen(QColor(80, 140, 230), 1.2)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.drawRect(QRectF(8.5, 8.5, 7, 7))


def _keys(p, c):
    """Mostrar teclas: dos teclas con «Ctrl» y «C»."""
    p.setPen(_pen(c, 1.3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1.5, 7, 12, 10), 2, 2)
    p.drawRoundedRect(QRectF(15.5, 7, 7, 10), 2, 2)
    f = QFont()
    f.setPixelSize(5)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(1.5, 7, 12, 10), Qt.AlignmentFlag.AlignCenter, "Ctrl")
    f.setPixelSize(7)
    p.setFont(f)
    p.drawText(QRectF(15.5, 7, 7, 10), Qt.AlignmentFlag.AlignCenter, "C")
    p.setPen(_pen(QColor(255, 186, 0), 1.3))
    p.drawLine(QPointF(14.5, 4), QPointF(14.5, 5.5))
    p.drawLine(QPointF(10, 3.5), QPointF(11, 5))
    p.drawLine(QPointF(19, 3.5), QPointF(18, 5))


def _more(p, c):
    """Más: tres puntos."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    for x in (5, 12, 19):
        p.drawEllipse(QPointF(x, 12), 2.3, 2.3)


def _options(p, c):
    """Opciones de la barra: tres deslizadores."""
    p.setPen(_pen(c, 1.6))
    for y, x in ((6, 15), (12, 8), (18, 13)):
        p.drawLine(QPointF(3, y), QPointF(21, y))
        p.setBrush(QColor(30, 32, 37))
        p.drawEllipse(QPointF(x, y), 2.4, 2.4)


def _ruler(p, c):
    """Regla inclinada con sus marcas."""
    p.translate(12, 12)
    p.rotate(-35)
    p.setPen(_pen(c, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(-11, -4, 22, 8), 1.5, 1.5)
    p.setPen(_pen(c, 1.2))
    for i, x in enumerate(range(-8, 10, 3)):
        p.drawLine(QPointF(x, -4), QPointF(x, -1 if i % 2 else 0.5))


def _protractor(p, c):
    """Transportador: semicírculo con marcas y la aguja."""
    p.setPen(_pen(c, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(22, 18))
    path.arcTo(QRectF(2, 8, 20, 20), 0, 180)
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(_pen(c, 1.1))
    for deg in range(30, 180, 30):
        a = math.radians(deg)
        p.drawLine(QPointF(12 + 10 * math.cos(a), 18 - 10 * math.sin(a)),
                   QPointF(12 + 7.5 * math.cos(a), 18 - 7.5 * math.sin(a)))
    p.setPen(_pen(QColor(79, 156, 249), 1.6))
    p.drawLine(QPointF(12, 18), QPointF(12 + 9 * math.cos(1.0), 18 - 9 * math.sin(1.0)))


def _compass(p, c):
    """Compás abierto sobre un arco."""
    p.setPen(_pen(QColor(79, 156, 249), 1.3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(-4, 4, 32, 32), 45 * 16, 90 * 16)  # (dentro del cuadro de 24)
    p.setPen(_pen(c, 1.8))
    p.drawLine(QPointF(12, 5), QPointF(5.5, 20))
    p.drawLine(QPointF(12, 5), QPointF(18.5, 20))
    p.setBrush(c)
    p.drawEllipse(QPointF(12, 5), 1.8, 1.8)
    p.drawLine(QPointF(12, 5), QPointF(12, 2))


def _touch(p, c):
    """Modo táctil: mano con el índice extendido y ondas del toque."""
    p.setPen(_pen(QColor(80, 140, 230), 1.3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(6, 1, 8, 8), 20 * 16, 140 * 16)
    p.drawArc(QRectF(3.5, -1.5, 13, 13), 25 * 16, 130 * 16)
    hand = QPainterPath()
    hand.moveTo(8.5, 22)
    hand.lineTo(6.2, 15.5)
    hand.quadTo(5.6, 13.6, 7.3, 13.4)
    hand.lineTo(8.8, 15.2)
    hand.lineTo(8.8, 6.6)
    hand.quadTo(10, 4.8, 11.2, 6.6)
    hand.lineTo(11.2, 11.5)
    hand.quadTo(12.5, 10.5, 13.7, 12)
    hand.quadTo(15, 11, 16.2, 12.6)
    hand.quadTo(17.6, 12, 18.6, 13.6)
    hand.lineTo(18.6, 18)
    hand.lineTo(17, 22)
    hand.closeSubpath()
    p.setPen(_pen(c, 1.3))
    p.setBrush(QColor(30, 32, 37))
    p.drawPath(hand)


_ICONS = {
    "brush": _brush, "pencil": _pencil, "pen": _pen_nib, "highlighter": _highlighter,
    "eraser": _eraser, "rect": _rect, "ellipse": _ellipse, "triangle": _triangle,
    "line": _line, "arrow": _arrow, "undo": _undo, "redo": _redo, "trash": _trash,
    "camera": _camera, "folder": _folder, "eye": _eye, "eye_off": _eye_off, "power": _power,
    "mouse": _mouse, "help": _help, "zoom": _zoom, "text": _text, "laser": _laser, "spotlight": _spotlight,
    "curtain": _curtain, "highlight": _highlight, "page_prev": _page_prev, "page_next": _page_next,
    "page_add": _page_add, "file": _file, "save": _save, "pdf": _pdf, "bold": _bold, "chevron_up": _chevron_up, "chevron_down": _chevron_down,
    "shapes_more": _shapes_more, "stamp": _stamp, "templates": _templates,
    "select": _select, "timer": _timer, "paste": _paste, "shapes_magic": _shapes_magic,
    "note": _note, "cover": _cover, "crop": _crop, "keys": _keys, "touch": _touch,
    "more": _more, "options": _options,
    "ruler": _ruler, "protractor": _protractor, "compass": _compass,
}
for _name in ("pentagon", "hexagon", "octagon", "diamond", "star", "rounded_rect", "axes", "double_arrow",
              "curved_arrow", "brace"):
    _ICONS[_name] = _shape_icon(_name)
for _kind in ("check", "cross", "star", "smiley", "number", "question"):
    _ICONS["stamp_" + _kind] = _stamp_icon(_kind)


def icon_pixmap(name: str, color: str = FG, size: int = 24, scale: int = 3) -> QPixmap:
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)
    p = QPainter(pm)
    try:  # (si un icono falla, el pintor no queda activo y se ve el error real)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 24.0, size / 24.0)
        _ICONS[name](p, QColor(color))
    finally:
        p.end()
    return pm


@lru_cache(maxsize=None)
def icon(name: str, color: str = FG) -> QIcon:
    """Icono vectorial en dos resoluciones: nítido también con botones táctiles a escala 300 %."""
    ic = QIcon()
    for scale in (3, 6):
        ic.addPixmap(icon_pixmap(name, color, scale=scale))
    return ic


@lru_cache(maxsize=None)
def swatch_icon(rgba: tuple) -> QIcon:
    """Muestra de color (p. ej. el papel de una nota adhesiva) para los menús."""
    pm = QPixmap(48, 48)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(2)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(0, 0, 0, 110), 1))
    p.setBrush(QColor(*rgba))
    p.drawRoundedRect(QRectF(3, 3, 18, 18), 3, 3)
    p.end()
    return QIcon(pm)


def app_icon_image(size: int = 256) -> QImage:
    """Icono de la aplicación: pizarra con trazos de colores."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256.0, size / 256.0)

    grad = QLinearGradient(0, 0, 0, 256)
    grad.setColorAt(0, QColor("#2f6fd1"))
    grad.setColorAt(1, QColor("#1b3f7a"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 48, 48)

    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(36, 44, 184, 140), 14, 14)

    hl = QPen(QColor(255, 220, 0, 170), 26, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
    p.setPen(hl)
    p.drawLine(QPointF(60, 150), QPointF(190, 150))

    red = QPen(QColor("#e53935"), 12, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(red)
    path = QPainterPath()
    path.moveTo(60, 120)
    path.cubicTo(80, 60, 105, 60, 120, 105)
    path.cubicTo(135, 150, 165, 140, 195, 75)
    p.drawPath(path)

    p.setPen(QPen(QColor("#ffffff"), 12, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(96, 184), QPointF(80, 224))
    p.drawLine(QPointF(160, 184), QPointF(176, 224))
    p.end()
    return img


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(QPixmap.fromImage(app_icon_image(s)))
    return ic
