"""Ventana transparente que cubre una pantalla y sobre la que se dibuja.

Se crea una superposición por monitor. Así cada una usa el factor de escala
(DPI) de su propia pantalla y los trazos se ven nítidos aunque los monitores
tengan escalados distintos (100 %, 125 %, 150 %...).

Modo zoom: la superposición muestra una captura congelada de su pantalla
ampliada. Todo lo que se dibuja se guarda en coordenadas reales de la
pantalla, así que al salir del zoom los trazos quedan exactamente sobre el
contenido que se señaló.

Efectos de presentación (no forman parte del dibujo ni del historial): cortina
(que se descubre desde arriba, abajo, la izquierda o la derecha), foco, resaltado
del cursor, de los clics y de las teclas, y puntero láser con tinta que se
desvanece. Se dibujan en coordenadas de la ventana, encima de todo.

Modo recorte: la superposición muestra la pantalla congelada y se arrastra un
rectángulo para recortar esa zona como imagen.

Instrumentos de geometría (regla, transportador, compás): se dibujan encima de la hoja, en
coordenadas del lienzo (con zoom se amplían con él). Tampoco forman parte del historial; solo
guían los trazos (ver ``instruments``).
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QPainter, QPen,
)
from PySide6.QtWidgets import QWidget

from . import render, winutil
from .forward import forward
from .overlay_canvas import Canvas
from .overlay_crop import Cropper
from .overlay_curtain import Curtain
from .overlay_drawing import CurrentItem
from .overlay_effects import Effects
from .overlay_instruments import InstrumentHost
from .overlay_part import new_image
from .overlay_pointer import Pointer
from .overlay_selection import Selector
from .overlay_strokes import StrokeEngine
from .overlay_text import TextEditor
from .overlay_touch import Touch
from .overlay_zoom import Zoom
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

_TOUCH_EVENTS = (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd, QEvent.Type.TouchCancel)


class Overlay(QWidget):
    # Lo que vive en las partes (se usa con el mismo nombre)
    show_key = forward("effects")
    effects_tick = forward("effects")
    clear_ripples = forward("effects")
    clear_keys = forward("effects")
    keys_shown = forward("effects")
    _ripples = forward("effects")
    _laser = forward("effects")
    _trails = forward("effects")
    _paint_effects = forward("effects")
    _key_font = forward("effects")
    _laser_press = forward("effects")
    _laser_move = forward("effects")
    _laser_release = forward("effects")
    curtain = forward("screen_curtain")
    curtain_side = forward("screen_curtain")
    curtain_edge = forward("screen_curtain")
    set_curtain = forward("screen_curtain")
    _curtain_drag = forward("screen_curtain")
    _paint_curtain = forward("screen_curtain")
    _curtain_hit = forward("screen_curtain")
    _curtain_press = forward("screen_curtain")
    _curtain_move = forward("screen_curtain")
    crop_active = forward("cropper")
    start_crop = forward("cropper")
    end_crop = forward("cropper")
    crop_image = forward("cropper")
    _crop_from = forward("cropper")
    _crop_press = forward("cropper")
    _crop_move = forward("cropper")
    _crop_release = forward("cropper")
    _paint_crop = forward("cropper")
    zoom_active = forward("zoom_view")
    zoom_factor = forward("zoom_view")
    start_zoom = forward("zoom_view")
    end_zoom = forward("zoom_view")
    set_zoom = forward("zoom_view")
    to_canvas = forward("zoom_view")
    render_view = forward("zoom_view")
    _zoom = forward("zoom_view")
    _zoom_tl = forward("zoom_view")
    _pan_from = forward("zoom_view")
    _zoom_hint = forward("zoom_view")
    _clamp_zoom = forward("zoom_view")
    _view_rect = forward("zoom_view")
    _paint_zoomed = forward("zoom_view")
    _paint_zoom_hint = forward("zoom_view")
    _pan_to = forward("zoom_view")
    _end_pan = forward("zoom_view")
    _touch_pinch = forward("zoom_view")
    instruments = forward("geometry_kit")
    px_per_cm = forward("geometry_kit")
    show_instrument = forward("geometry_kit")
    hide_instrument = forward("geometry_kit")
    instrument_at = forward("geometry_kit")
    guide_at = forward("geometry_kit")
    _inst = forward("geometry_kit")
    _instrument_press = forward("geometry_kit")
    _instrument_move = forward("geometry_kit")
    _instrument_release = forward("geometry_kit")
    _paint_instruments = forward("geometry_kit")
    selection = forward("selector")
    selected_items = forward("selector")
    items_rect = forward("selector")
    selectable_items = forward("selector")
    set_selection = forward("selector")
    clear_selection = forward("selector")
    select_all = forward("selector")
    _sel_mode = forward("selector")
    _lasso = forward("selector")
    _sel_img = forward("selector")
    _handle_rect = forward("selector")
    _cancel_sel_drag = forward("selector")
    _sel_press = forward("selector")
    _sel_drag = forward("selector")
    _sel_finish = forward("selector")
    _paint_selection = forward("selector")
    canvas = forward("surface")
    layer = forward("surface")
    rebuild = forward("surface")
    apply_item = forward("surface")
    pattern_image = forward("surface")
    _dpr = forward("surface")
    _layer_rect = forward("surface")
    _pattern_key = forward("surface")
    _checkpoint = forward("surface")
    _painter = forward("surface")
    _clear_layer = forward("surface")
    _composite_layer = forward("surface")
    text_in_progress = forward("text_editor")
    editing_text = forward("text_editor")
    text_at = forward("text_editor")
    restyle_text = forward("text_editor")
    text_key = forward("text_editor")
    _text = forward("text_editor")
    _caret = forward("text_editor")
    _edit_uid = forward("text_editor")
    _edit_orig = forward("text_editor")
    _text_drag = forward("text_editor")
    _caret_on = forward("text_editor")
    _caret_timer = forward("text_editor")
    _open_text = forward("text_editor")
    _render_text_preview = forward("text_editor")
    _stroke = forward("stroke_engine")
    _state = forward("stroke_engine")
    _smooth = forward("stroke_engine")
    _start_stroke = forward("stroke_engine")
    _add_point = forward("stroke_engine")
    finish_current = forward("current_item")
    cancel_current = forward("current_item")
    busy = forward("current_item")
    drawing_busy = forward("current_item")
    _shape = forward("current_item")
    _press_stamp = forward("current_item")
    _cover = forward("current_item")
    _guided = forward("current_item")
    _begin = forward("current_item")
    _move = forward("current_item")
    _release = forward("current_item")
    _tablet_active = forward("pointer")
    _tablet_btn = forward("pointer")
    _pointer_press = forward("pointer")
    _pointer_move = forward("pointer")
    _pointer_release = forward("pointer")
    _touch_active = forward("touch")
    _touch = forward("touch")
    _touch_blocked = forward("touch")
    _last_touch_ms = forward("touch")
    _abort_for_gesture = forward("touch")
    _touch_event = forward("touch")
    # ---- fin de los reenvíos

    def __init__(self, ctrl: "Controller", screen, key: str):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
            # No roba el foco: la barra de herramientas sigue activa y recibe el teclado,
            # y la superposición nunca se coloca por encima de ella.
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.ctrl = ctrl
        self.key = key
        self._screen = screen
        self.setWindowTitle("Pizarra Virtual - lienzo")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        # Pantallas táctiles: un dedo dibuja; dos dedos a la vez deshacen (o mueven el zoom).
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents)

        self.effects = Effects(self)
        self.screen_curtain = Curtain(self)
        self.cropper = Cropper(self)
        self.zoom_view = Zoom(self)
        self.geometry_kit = InstrumentHost(self)
        self.selector = Selector(self)
        self.surface = Canvas(self)
        self.text_editor = TextEditor(self)
        self.stroke_engine = StrokeEngine(self)
        self.current_item = CurrentItem(self)
        self.pointer = Pointer(self)
        self.touch = Touch(self)
        # ---- fin de las partes

        self.winId()  # crea la ventana nativa para poder asignarle la pantalla
        if self.windowHandle() is not None:
            self.windowHandle().setScreen(screen)
        self.sync_geometry()
        screen.geometryChanged.connect(self.sync_geometry)

    # ------------------------------------------------------------------ geometría / DPI

    @property
    def screen_ref(self):
        return self._screen

    def sync_geometry(self, *_):
        self.setGeometry(self._screen.geometry())
        self._ensure_buffers()

    def _ensure_buffers(self) -> None:
        dpr = self.devicePixelRatioF() or 1.0
        need = QSize(max(1, math.ceil(self.width() * dpr)), max(1, math.ceil(self.height() * dpr)))
        if self.canvas.isNull() or self.canvas.size() != need or abs(self._dpr - dpr) > 1e-6:
            self.finish_current()  # (cambio de resolución o escala: lo que se escribía no se pierde)
            if self._sel_img is not None:  # una selección a medio mover vuelve a su sitio
                self._cancel_sel_drag(rebuild=False)
            self._dpr = dpr
            self.canvas = new_image(need, dpr)
            self._checkpoint = None
            self.layer = new_image(need, dpr)
            self._layer_rect = QRectF()
            self._pattern_key = None
            self._clamp_zoom()
            self.rebuild()

    def event(self, ev):
        t = ev.type()
        if t in _TOUCH_EVENTS:
            self._touch_event(ev)
            return True
        if t in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
            self._ensure_buffers()
            self.ctrl.refresh_cursor(self)
        return super().event(ev)

    def closeEvent(self, ev):  # noqa: N802
        """Alt+F4 sobre esta ventana cierra todo el programa, nunca solo esta ventana."""
        if self.ctrl.shutting_down:
            super().closeEvent(ev)
            return
        ev.ignore()
        self.ctrl.request_close()

    def resizeEvent(self, ev):  # noqa: N802
        self._ensure_buffers()
        super().resizeEvent(ev)

    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        self._ensure_buffers()
        self.apply_input_mode()

    def hideEvent(self, ev):  # noqa: N802
        self.reset_input()  # oculta, ya no llegará el «soltar» de lo que estuviera pulsado
        super().hideEvent(ev)

    def reset_input(self) -> None:
        """Olvida pulsaciones a medias (pluma, dedos, arrastres) cuyo «soltar» puede no llegar
        nunca: al ocultar la pizarra, pasar a «Ratón libre» o empezar un recorte. Si no, la
        pizarra seguiría ignorando el ratón, moviendo la cortina o alargando el láser."""
        self._tablet_active = False
        self._tablet_btn = None
        self._touch_active = False
        self._touch = None
        self._touch_blocked = False
        self._curtain_drag = None
        self._crop_from = None
        self._laser_release()  # el trazo del láser se desvanece como al soltar
        if self._pan_from is not None:
            self._pan_from = None
            if not self.crop_active:
                self.ctrl.refresh_cursor(self)
        if self._sel_mode is not None:  # selección a medio mover: vuelve a su sitio
            self._cancel_sel_drag()

    # ------------------------------------------------------------------ modo de entrada

    def apply_input_mode(self) -> None:
        """Modo dibujo: captura el ratón. Modo ratón libre: los clics atraviesan la ventana."""
        passthrough = not self.ctrl.drawing
        wh = self.windowHandle()
        if wh is not None:
            current = bool(wh.flags() & Qt.WindowType.WindowTransparentForInput)
            if current != passthrough:
                wh.setFlag(Qt.WindowType.WindowTransparentForInput, passthrough)
        if winutil.IS_WINDOWS:
            winutil.set_click_through(int(self.winId()), passthrough)
        if passthrough:
            self.finish_current()
            self.end_zoom()
            self.reset_input()
        self.ctrl.refresh_cursor(self)
        self.update()

    # ------------------------------------------------------------------ pintado

    def _draw_drawing(self, p: QPainter) -> None:
        p.drawImage(QPointF(0, 0), self.canvas)
        active = self._stroke or self._shape or self._text or self._cover
        if active is not None and not render.is_eraser(active):
            p.save()
            p.setOpacity(active.opacity)
            p.drawImage(QPointF(0, 0), self.layer)
            p.restore()
        if self._sel_img is not None:
            p.drawImage(QPointF(0, 0), self._sel_img)
        if self.ctrl.tool == Tool.SELECT:
            self._paint_selection(p)
        if self._text is not None:
            # Marco discontinuo: indica qué texto se está escribiendo/editando (y que se puede arrastrar)
            p.save()
            pen = QPen(QColor(90, 140, 230, 170), 1.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(render.text_hit_rect(self._text).adjusted(2, 2, -2, -2))
            p.restore()
        if self._text is not None and self._caret_on:
            a, b = render.text_caret(self._text, self._caret)
            p.setPen(QPen(QColor(*self._text.rgba), max(1.5, self._text.size / 18)))
            p.drawLine(a, b)

    def paintEvent(self, ev):  # noqa: N802
        if self.canvas.isNull():
            return
        p = QPainter(self)
        if self.crop_active:
            self._paint_crop(p)
            p.end()
            return
        if self.zoom_active:
            self._paint_zoomed(p, QRectF(ev.rect()), True, hint=False)
        else:
            # En «Ratón libre» la hoja (fondo y pauta) se aparta para poder usar el equipo:
            # solo quedan los trazos encima del escritorio. Vuelve al pasar a «Dibujando».
            sheet = self.ctrl.sheet_visible
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(ev.rect(), self.ctrl.background_color(interactive=True) if sheet else QColor(0, 0, 0, 0))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            pattern = self.pattern_image() if sheet else None
            if pattern is not None:
                p.drawImage(QPointF(0, 0), pattern)
            self._draw_drawing(p)
        self._paint_instruments(p)
        self._paint_effects(p, ev.rect())
        if self.zoom_active and self._zoom_hint:
            self._paint_zoom_hint(p)
        p.end()

    def _paint_banner(self, p: QPainter, text: str, y_from_bottom: float = 28) -> None:
        f = QFont(self.font())
        f.setPointSizeF(10.5)
        p.save()
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 28
        th = fm.height() + 14
        box = QRectF((self.width() - tw) / 2, self.height() - th - y_from_bottom, tw, th)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 22, 26, 215))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    # ------------------------------------------------------------------ eventos de entrada

    # (Qt solo llama a estos métodos si están en la propia ventana)

    def mousePressEvent(self, e):  # noqa: N802
        self.pointer.mouse_press(e)

    def mouseMoveEvent(self, e):  # noqa: N802
        self.pointer.mouse_move(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        self.pointer.mouse_release(e)

    def tabletEvent(self, e):  # noqa: N802
        self.pointer.tablet(e)

    def wheelEvent(self, e):  # noqa: N802
        self.pointer.wheel(e)
