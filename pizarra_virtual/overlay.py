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
    QColor, QEventPoint, QFont, QInputDevice, QPainter, QPen,
    QPointingDevice,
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
from .overlay_part import new_image, now_ms
from .overlay_selection import Selector
from .overlay_strokes import StrokeEngine
from .overlay_text import TextEditor
from .overlay_zoom import Zoom
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

_TOUCH_EVENTS = (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd, QEvent.Type.TouchCancel)
# Gestos táctiles
TOUCH_MULTI_MS = 250    # un segundo dedo antes de este tiempo convierte el trazo en gesto
TOUCH_SLOP = 24         # px: más movimiento ya no es un «toque»
TOUCH_TAP_MS = 500      # duración máxima de un toque con dos o tres dedos
PALM_SIZE = 70          # px: un contacto más ancho es la palma (o el canto de la mano) → goma
PALM_LATE_MS = 300      # hasta cuándo se acepta que el tamaño de la palma llegue tarde
TOUCH_MOUSE_ECHO_MS = 400  # el ratón que Windows simula de un toque llega justo después de él
ZOOM_STEP = 1.25

WHEEL_NOTCH = 120                 # una muesca de rueda (Qt): un paso de zoom, tamaño u opacidad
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

        self._wheel_acc = 0  # rueda acumulada (alta resolución) hasta una muesca
        self._tablet_pressure = 0.5  # última presión de la pluma (al levantarla llega con 0)
        self._tablet_active = False
        self._tablet_btn = None  # botón lateral de la pluma pulsado al apoyarla (no dibuja)
        self._touch_active = False  # gesto táctil en curso (el ratón simulado se ignora)
        self._touch: dict | None = None
        self._touch_blocked = False  # la pluma interrumpió el gesto: se ignora hasta levantar los dedos
        self._last_touch_ms = -1e9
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

    # Pulsar / arrastrar / soltar con el botón izquierdo, el dedo o el lápiz (sin presión)

    def _pointer_press(self, view: QPointF, t: int, eraser: bool = False,
                       eraser_size: float | None = None) -> None:
        self._press_stamp = None
        if self.crop_active:
            self._crop_press(view)
        elif self._curtain_hit(view) and not self.busy:
            self._curtain_press(view)
        elif not eraser and self._instrument_press(view, t):
            pass
        elif self.ctrl.tool == Tool.LASER and self.ctrl.drawing and not eraser:
            self._laser_press(view)
        elif self._pan_from is None:
            self._begin(self.to_canvas(view), None, t, eraser=eraser, eraser_size=eraser_size)

    def _pointer_move(self, view: QPointF, t: int, modifiers) -> None:
        if self.crop_active:
            self._crop_move(view)
        elif self._curtain_drag is not None:
            self._curtain_move(view)
        elif self._inst is not None:
            self._instrument_move(view, t, modifiers)
        elif self._laser is not None:
            self._laser_move(view)
        else:
            self._move(self.to_canvas(view), None, t, modifiers)

    def _pointer_release(self, view: QPointF, t: int, modifiers) -> None:
        self._press_stamp = None
        if self.crop_active:
            self._crop_release(view)
        elif self._curtain_drag is not None:
            self._curtain_drag = None
        elif self._inst is not None:
            self._instrument_release(view, t, modifiers)
        elif self._laser is not None:
            self._laser_release()
        else:
            self._release(self.to_canvas(view), None, t, modifiers)

    def _mouse_from_touch(self, e) -> bool:
        """Ratón que Windows o Qt simulan a partir de un toque ya atendido como toque: se ignora
        (si no, al levantar el dedo quedaría un punto suelto con la herramienta actual)."""
        return (e.source() != Qt.MouseEventSource.MouseEventNotSynthesized
                and now_ms() - self._last_touch_ms < TOUCH_MOUSE_ECHO_MS)

    def mousePressEvent(self, e):  # noqa: N802
        if self._tablet_active or self._touch_active or self._mouse_from_touch(e):
            return
        btn = e.button()
        view = e.position()
        if btn == Qt.MouseButton.LeftButton:
            self._pointer_press(view, e.timestamp())
        elif self.crop_active:
            if btn == Qt.MouseButton.RightButton:
                self.ctrl.crop_finished(self, None)
        elif btn == Qt.MouseButton.RightButton and self.drawing_busy:
            self.cancel_current()
        elif btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self._sel_mode is not None:
            self._cancel_sel_drag()  # moviendo la selección: vuelve a su sitio (no mueve la vista)
        elif btn == Qt.MouseButton.RightButton and self._text is not None and not self.zoom_active:
            # Clic derecho con un texto abierto: un texto ya escrito vuelve a como estaba (descarta
            # los cambios); uno nuevo se termina, no se pierde. (Con zoom, mueve la vista.)
            if self._edit_uid is not None:
                self.cancel_current()
            else:
                self.finish_current()
        elif btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self.zoom_active:
            self._pan_from = (QPointF(view), QPointF(self._zoom_tl))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._tablet_active or self._touch_active or self._mouse_from_touch(e):
            return
        view = e.position()
        if self._pan_from is not None and not e.buttons() & (Qt.MouseButton.RightButton
                                                             | Qt.MouseButton.MiddleButton):
            self._end_pan()  # se soltó el botón sin que llegara el aviso (p. ej. con la pluma)
        held = self._curtain_drag is not None or self._laser is not None or self._inst is not None
        if self._pan_from is not None:
            self._pan_to(view)
        elif held and not e.buttons() & Qt.MouseButton.LeftButton:
            # Se soltó el botón sin que llegara el aviso (foco, un diálogo del sistema...): la
            # cortina, el instrumento o el láser no siguen pegados al cursor
            self._pointer_release(view, e.timestamp(), e.modifiers())
        elif self.crop_active or held or e.buttons() & Qt.MouseButton.LeftButton:
            self._pointer_move(view, e.timestamp(), e.modifiers())

    def mouseReleaseEvent(self, e):  # noqa: N802
        btn = e.button()
        if btn in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton) and self._pan_from is not None \
                and self._tablet_btn is None:
            self._end_pan()  # (siempre, aunque se esté usando la pluma o el dedo a la vez)
            return
        if self._tablet_active or self._touch_active or self._mouse_from_touch(e):
            return
        if btn == Qt.MouseButton.LeftButton:
            self._pointer_release(e.position(), e.timestamp(), e.modifiers())

    def tabletEvent(self, e):  # noqa: N802
        """Lápiz de tableta / Windows Ink: usa la presión real si el dispositivo la ofrece."""
        dev = e.device()
        has_pressure = bool(dev is not None and dev.capabilities() & QInputDevice.Capability.Pressure)
        pressure = e.pressure() if has_pressure else None
        if pressure is not None:
            if e.type() == QEvent.Type.TabletRelease and pressure <= 0.0:
                pressure = self._tablet_pressure  # al levantarla llega con 0: no adelgaza el final
            else:
                self._tablet_pressure = pressure
        view = e.position()
        pos = self.to_canvas(view)
        t = e.type()
        laser = self.ctrl.tool == Tool.LASER and self.ctrl.drawing
        if t == QEvent.Type.TabletPress and e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            # Botón lateral de la pluma: como el botón derecho del ratón (cancelar, mover el zoom)
            self._tablet_active = True
            self._tablet_btn = e.button()
            if self.crop_active:
                self.ctrl.crop_finished(self, None)
            elif self.drawing_busy:
                self.cancel_current()
            elif self._sel_mode is not None:
                self._cancel_sel_drag()
            elif self._text is not None and not self.zoom_active:
                # Igual que el clic derecho: un texto ya escrito vuelve a como estaba; uno nuevo
                # se termina (no se pierde lo escrito).
                if self._edit_uid is not None:
                    self.cancel_current()
                else:
                    self.finish_current()
            elif self.zoom_active:
                self._pan_from = (QPointF(view), QPointF(self._zoom_tl))
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()
            return
        if self._tablet_btn is not None:
            if t == QEvent.Type.TabletMove and self._pan_from is not None:
                self._pan_to(view)
            elif t == QEvent.Type.TabletRelease:
                self._tablet_btn = None
                self._tablet_active = False
                self._end_pan()
            e.accept()
            return
        if self.crop_active:
            if t == QEvent.Type.TabletPress:
                self._tablet_active = True
                self._crop_press(view)
            elif t == QEvent.Type.TabletMove and self._tablet_active:
                self._crop_move(view)
            elif t == QEvent.Type.TabletRelease:
                self._tablet_active = False
                self._crop_release(view)
            e.accept()
            return
        if t == QEvent.Type.TabletPress:
            eraser = e.pointerType() == QPointingDevice.PointerType.Eraser
            if self._touch is not None:
                # La pluma llega con la mano apoyada: lo que empezó la mano (p. ej. una goma de
                # palma) se descarta y los dedos se ignoran hasta levantarlos
                g = self._touch
                if g["mode"] == "one" and g["primary"] not in (None, -1):
                    self._abort_for_gesture()
                self._touch = None
                self._touch_active = False
                self._touch_blocked = True
            self._tablet_active = True
            if self._curtain_hit(view) and not self.busy:
                self._curtain_press(view)
            elif not eraser and self._instrument_press(view, e.timestamp()):
                pass
            elif laser and not eraser:
                self._laser_press(view)
            else:
                self._begin(pos, pressure, e.timestamp(), eraser=eraser)
        elif t == QEvent.Type.TabletMove:
            if self._tablet_active:
                if self._curtain_drag is not None:
                    self._curtain_move(view)
                elif self._inst is not None:
                    self._instrument_move(view, e.timestamp(), e.modifiers())
                elif self._laser is not None:
                    self._laser_move(view)
                else:
                    self._move(pos, pressure, e.timestamp(), e.modifiers())
        elif t == QEvent.Type.TabletRelease:
            if self._tablet_active:
                if self._curtain_drag is not None:
                    self._curtain_drag = None
                elif self._inst is not None:
                    self._instrument_release(view, e.timestamp(), e.modifiers())
                elif self._laser is not None:
                    self._laser_release()
                else:
                    self._release(pos, pressure, e.timestamp(), e.modifiers())
            self._tablet_active = False
        e.accept()

    # ------------------------------------------------------------------ pantalla táctil

    def _abort_for_gesture(self) -> None:
        """Al apoyar un segundo dedo se descarta lo que empezó el primero (era un gesto)."""
        self._laser = None
        self._curtain_drag = None
        self._crop_from = None
        if self._sel_mode is not None:
            self._sel_mode = None
            self._lasso = []
            self._sel_img = None
            self.rebuild()
        stamp, self._press_stamp = self._press_stamp, None
        hist = self.ctrl.history
        if stamp is not None and hist and hist[-1][1] is stamp[0]:
            # El sello se pone al tocar: si era un gesto, se retira (y vuelve lo que había para rehacer)
            hist.pop()
            self.ctrl.redo_stack[:] = stamp[1]
            self.rebuild()
            self.ctrl.refresh_cursor(self)
        if self._stroke is not None and self._stroke.tool == Tool.ERASER:
            self._stroke = None  # la goma ya borró en el lienzo: se reconstruye sin ella
            self._state = None
            self.rebuild()
        elif self._text is not None:
            self._text_drag = None  # el texto que se está escribiendo se conserva
        else:
            self.cancel_current()
        self.update()

    def _touch_event(self, ev) -> None:
        self._last_touch_ms = now_ms()
        t = ev.type()
        now = ev.timestamp()
        if t == QEvent.Type.TouchBegin:
            self._touch_blocked = self._tablet_active
        if self._touch_blocked or self._tablet_active:
            # Con la pluma apoyada, la mano o los dedos no dibujan ni borran (la pluma manda)
            if t in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
                self._touch_blocked = False
            self._touch = None
            self._touch_active = False
            ev.accept()
            return
        g = self._touch
        if t == QEvent.Type.TouchCancel:
            if g is not None and g["mode"] == "one":
                self._abort_for_gesture()
            self._touch = None
            self._touch_active = False
            ev.accept()
            return
        if t == QEvent.Type.TouchBegin or g is None:
            g = self._touch = {"mode": "one", "t0": now, "start": {}, "cur": {}, "primary": None,
                               "fingers": 0, "moved": 0.0, "zoom0": None, "palm": False,
                               "typing": self._text is not None}
            self._touch_active = True
        for pt in ev.points():
            if pt.state() == QEventPoint.State.Stationary:
                continue  # no se movió (y algunos dispositivos no repiten su posición)
            pid, pos = pt.id(), QPointF(pt.position())
            if pt.state() == QEventPoint.State.Pressed:
                g["start"][pid] = QPointF(pos)
            g["cur"][pid] = pos
            if pid in g["start"]:
                d = g["start"][pid]
                g["moved"] = max(g["moved"], math.hypot(pos.x() - d.x(), pos.y() - d.y()))
        down = [pt for pt in ev.points() if pt.state() != QEventPoint.State.Released]
        g["fingers"] = max(g["fingers"], len(ev.points()))
        mods = ev.modifiers()

        if g["mode"] == "one":
            if g["primary"] is None and len(ev.points()) == 1:
                pt = ev.points()[0]
                g["primary"] = pt.id()
                size = self._contact_size(pt)
                g["palm"] = palm = size >= PALM_SIZE
                self._pointer_press(QPointF(pt.position()), now, eraser=palm, eraser_size=self._palm_size(size))
            elif len(ev.points()) >= 2 and g["primary"] is not None:
                if now - g["t0"] <= TOUCH_MULTI_MS and g["moved"] < TOUCH_SLOP:
                    self._abort_for_gesture()
                    g["mode"] = "multi"
                # (si llega tarde, el segundo dedo se ignora y se sigue dibujando con el primero)
            elif len(ev.points()) >= 2:  # varios dedos a la vez desde el principio
                g["mode"] = "multi"
            if g["mode"] == "one" and g["primary"] is not None:
                prim = next((pt for pt in ev.points() if pt.id() == g["primary"]), None)
                if prim is not None and prim.state() == QEventPoint.State.Released:
                    self._pointer_release(QPointF(prim.position()), now, mods)
                    g["primary"] = -1  # ya soltado
                elif prim is not None and prim.state() == QEventPoint.State.Updated:
                    # Windows a veces informa el tamaño del contacto un instante después de empezar:
                    # lo dibujado hasta ahora se descarta y se borra desde el inicio.
                    size = self._contact_size(prim) if not g["palm"] and now - g["t0"] <= PALM_LATE_MS else 0.0
                    if size >= PALM_SIZE:
                        g["palm"] = True
                        self._abort_for_gesture()
                        self._pointer_press(g["start"].get(g["primary"], QPointF(prim.position())), now,
                                            eraser=True, eraser_size=self._palm_size(size))
                    self._pointer_move(QPointF(prim.position()), now, mods)
        if g["mode"] == "multi" and self.zoom_active and len(down) >= 2:
            self._touch_pinch(g, down)

        if t == QEvent.Type.TouchEnd:
            # (mientras se escribe, durante un recorte o si los dedos cambiaron el zoom, un toque
            # con dos o tres dedos no deshace ni rehace)
            if g["mode"] == "multi" and g["moved"] < TOUCH_SLOP and now - g["t0"] <= TOUCH_TAP_MS \
                    and not g["typing"] and self._text is None and not self.crop_active \
                    and not g.get("pinched"):
                if g["fingers"] == 2:
                    self.ctrl.undo()  # toque con dos dedos: deshacer
                elif g["fingers"] >= 3:
                    self.ctrl.redo()  # toque con tres dedos: rehacer
            elif g["mode"] == "one" and g["primary"] not in (None, -1):
                self._pointer_release(g["cur"].get(g["primary"], QPointF()), now, mods)
            self._touch = None
            self._touch_active = False
        ev.accept()

    def _contact_size(self, pt) -> float:
        """Ancho del contacto (px lógicos): el que da Qt o, en Windows, el que informa el sistema."""
        d = pt.ellipseDiameters()
        return max(d.width(), d.height(), self.ctrl.touch_contact_size() / (self.devicePixelRatioF() or 1.0))

    def _palm_size(self, size: float) -> float:
        """Goma de la palma: del tamaño del contacto (sin cambiar el tamaño elegido para la goma)."""
        return min(250.0, max(size, float(self.ctrl.size_for(Tool.ERASER))))

    def wheelEvent(self, e):  # noqa: N802
        # (horizontal también: con Alt, Qt entrega la rueda como horizontal)
        d = e.angleDelta().y() or e.angleDelta().x()
        if not d:
            return
        if self.crop_active:  # pantalla congelada: la rueda no cambia nada que no se ve
            e.accept()
            return
        # Ruedas de alta resolución y touchpads mandan muchos pasos pequeños: un paso cada 120
        # (una muesca de una rueda normal)
        if (d > 0) != (self._wheel_acc > 0):
            self._wheel_acc = 0
        self._wheel_acc += d
        if abs(self._wheel_acc) < WHEEL_NOTCH:
            e.accept()
            return
        self._wheel_acc -= WHEEL_NOTCH if d > 0 else -WHEEL_NOTCH
        step = 1 if d > 0 else -1
        mods = e.modifiers()
        inst = self.instrument_at(e.position())
        if inst is not None and not self.busy and mods in (Qt.KeyboardModifier.NoModifier,
                                                           Qt.KeyboardModifier.ShiftModifier):
            # Rueda sobre un instrumento: lo gira 1° (con Mayús, 15°)
            old = inst[0].bounds(self.ctrl.touch_scale)
            inst[0].rotate_by(-step * (15 if mods & Qt.KeyboardModifier.ShiftModifier else 1))
            self.update(self._view_rect(old.united(inst[0].bounds(self.ctrl.touch_scale))))
        elif mods & Qt.KeyboardModifier.AltModifier and self.ctrl.spotlight:
            self.ctrl.step_spotlight(step)
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self.ctrl.step_opacity(step)
        elif self.zoom_active and not mods & Qt.KeyboardModifier.ControlModifier:
            if not self.drawing_busy:  # (también con un texto abierto)
                self.set_zoom(self._zoom * (ZOOM_STEP if step > 0 else 1 / ZOOM_STEP), e.position())
        else:
            self.ctrl.step_size(step)
        e.accept()
