"""Red de seguridad: lo que las demás pruebas no tocaban (bandeja, cuadros de diálogo, lo que se
pinta al seleccionar y recortar, y el lápiz con cada herramienta). Solo usa lo que se ve desde fuera,
para que siga valiendo aunque se reparta el interior de las clases."""
import os

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QInputDevice, QMouseEvent, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox, QSystemTrayIcon

from pizarra_virtual import app as app_mod
from pizarra_virtual import capture, controller_captures, controller_help, overlay_zoom, templates, winutil
from pizarra_virtual.items import CoverItem, ImageItem, StrokeItem, TextItem
from pizarra_virtual.tools import BrushType, Tool

L, R, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
NOMOD = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
_PEN = None


def _ov(ctrl):
    return next(iter(ctrl.overlays.values()))


def _tablet(ov, kind, x, y, button=L, buttons=None):
    global _PEN
    if _PEN is None:
        _PEN = QPointingDevice("lápiz de la red", 83, QInputDevice.DeviceType.Stylus,
                               QPointingDevice.PointerType.Pen,
                               QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    pos = QPointF(x, y)
    QApplication.sendEvent(ov, QTabletEvent(kind, _PEN, pos, QPointF(ov.mapToGlobal(pos)), 0.6, 0, 0, 0, 0, 0, NOMOD,
                                            button, button if buttons is None else buttons))


def _pen(ov, *pts, button=L):
    _tablet(ov, QEvent.Type.TabletPress, *pts[0], button=button)
    for q in pts[1:]:
        _tablet(ov, QEvent.Type.TabletMove, *q, button=NONE, buttons=button)
    _tablet(ov, QEvent.Type.TabletRelease, *pts[-1], button=button, buttons=NONE)


def _stroke(ctrl, y=100, color=(0, 0, 0, 255)):
    ov = _ov(ctrl)
    item = StrokeItem(Tool.BRUSH, color, 8.0, points=[(100.0, y, 8.0), (200.0, y, 8.0)])
    ctrl.push(ov.key, item)
    ov.apply_item(item)
    return item


def _screen(monkeypatch, color="#ffffff"):
    screen = QApplication.primaryScreen()  # (del tamaño de la pantalla de verdad, como la captura real)
    img = QImage(screen.size() * screen.devicePixelRatio(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(color))
    monkeypatch.setattr(capture, "grab_screen", lambda _s: img)


def _crop(ctrl, monkeypatch):
    _screen(monkeypatch)
    ctrl.start_crop()
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 80)
    assert ctrl.crop_active


# ---------------------------------------------------------------------- icono junto al reloj


@pytest.fixture
def tray(qapp, tmp_path, monkeypatch):
    """Programa con icono en la bandeja; devuelve (controlador, avisos mostrados)."""
    shown = []
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(QSystemTrayIcon, "isVisible", lambda self: True)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda self, title, text, *_a: shown.append((title, text)))
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    settings.setValue("basic_toolbar", "false")
    settings.setValue("touch_mode", "false")
    c = app_mod.Controller(qapp, settings=settings, enable_hotkeys=False, enable_tray=True)
    c.start()
    qapp.processEvents()
    yield c, shown
    c.shutdown()
    qapp.processEvents()


def _entry(ctrl, text):
    return next(a for a in ctrl.tray.contextMenu().actions() if a.text().split("\t")[0] == text)


def test_tray_menu_controls_and_shows_every_mode(tray):
    c, _ = tray
    for text, state in (("Modo dibujo", lambda: c.drawing), ("Mostrar pizarra", lambda: c.visible),
                        ("Foco", lambda: c.spotlight), ("Foco rectangular", lambda: c.spotlight_shape == "rect"),
                        ("Resaltar cursor y clics", lambda: c.highlight),
                        ("Mostrar teclas pulsadas", lambda: c.show_keys),
                        ("Modo táctil (botones grandes)", lambda: c.touch_mode),
                        ("Barra básica (menos opciones)", lambda: c.basic_toolbar)):
        before = state()
        assert _entry(c, text).isChecked() == before, text
        for expected in (not before, before):
            _entry(c, text).trigger()
            QTest.qWait(20)
            assert state() == expected and _entry(c, text).isChecked() == expected, text


def test_tray_menu_actions(tray, monkeypatch):
    c, _ = tray
    texts = [a.text().split("\t")[0] for a in c.tray.contextMenu().actions() if not a.isSeparator()]
    assert texts[8:] == ["Zoom de pantalla", "Captura de pantalla", "Sesión y PDF", "Borrar todo", "Ayuda y atajos…",
                         "Manual de usuario", "Salir"]
    _stroke(c)
    _entry(c, "Borrar todo").trigger()
    assert not c.has_content()
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda self: opened.append(self.windowTitle()) or 0)
    _entry(c, "Ayuda y atajos…").trigger()
    assert len(opened) == 1
    monkeypatch.setattr(c.app, "quit", lambda: opened.append("fin"))
    c.dirty = False
    _entry(c, "Salir").trigger()
    assert opened[-1] == "fin"


def test_tray_icon_click_tooltip_and_messages(tray, tmp_path):
    c, shown = tray
    assert shown and shown[0][0] == "Pizarra Virtual activa"
    c.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    assert not c.drawing
    c.tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert not c.drawing  # solo el clic normal cambia de modo
    _stroke(c)
    assert "cambios sin guardar" in c.tray.toolTip()
    c.save_session(str(tmp_path / "Clase"))
    assert "Clase — guardada" in c.tray.toolTip() and shown[-1][0] == "Sesión guardada"


# ---------------------------------------------------------------------- cuadros de diálogo


def test_delete_page_asks_only_if_it_has_something(ctrl, monkeypatch):
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: answers.pop(0))
    ctrl.new_page()
    ctrl.confirm_delete_page()  # en blanco: no pregunta
    assert len(ctrl.pages) == 1 and len(answers) == 2
    ctrl.new_page()
    _stroke(ctrl)
    ctrl.confirm_delete_page()
    assert len(ctrl.pages) == 2  # dijo que no
    ctrl.confirm_delete_page()
    assert len(ctrl.pages) == 1


def test_save_dialog_cancel_error_and_success(ctrl, monkeypatch, tmp_path):
    _stroke(ctrl)
    errors, answer = [], [""]
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: errors.append(title))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (answer[0], ""))
    assert not ctrl.save_session() and ctrl.dirty and not errors  # se canceló
    answer[0] = str(tmp_path / "no" / "existe" / "clase.pizarra")
    assert not ctrl.save_session() and ctrl.dirty and errors == ["No se pudo guardar la sesión"]
    answer[0] = str(tmp_path / "clase")
    assert ctrl.save_session() and not ctrl.dirty
    assert os.path.isfile(tmp_path / "clase.pizarra")


@pytest.mark.parametrize("button, goes_on, saved", [("Save", True, True), ("Discard", True, False), ("Cancel", False, False)])
def test_question_before_losing_changes(ctrl, monkeypatch, tmp_path, button, goes_on, saved):
    _stroke(ctrl)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: getattr(QMessageBox.StandardButton, button))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "x"), ""))
    assert ctrl.new_session() is goes_on
    assert (tmp_path / "x.pizarra").exists() is saved
    assert bool(ctrl.history) is not goes_on


def test_open_dialog_cancel_and_open(ctrl, monkeypatch, tmp_path):
    _stroke(ctrl)
    ctrl.save_session(str(tmp_path / "x"))
    ctrl.new_session()
    answer = [""]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (answer[0], ""))
    assert not ctrl.open_session() and not ctrl.history
    answer[0] = str(tmp_path / "x.pizarra")
    assert ctrl.open_session() and len(ctrl.history) == 1


def test_timer_from_dialog_opens_and_closes(ctrl, monkeypatch):
    answer = [(3, False)]
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a: answer[0])
    ctrl.ask_timer()
    assert not ctrl.timer_visible
    answer[0] = (3, True)
    ctrl.ask_timer()
    assert ctrl.timer_visible
    ctrl.hide_timer()
    assert not ctrl.timer_visible


def test_manual_opens_or_says_it_is_missing(ctrl, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: seen.append(title))
    monkeypatch.setattr(winutil, "open_file", lambda path: seen.append(path))
    monkeypatch.setattr(controller_help, "manual_path", lambda: None)
    ctrl.open_manual()
    assert seen == ["Manual de usuario"]
    monkeypatch.setattr(controller_help, "manual_path", lambda: "manual.pdf")
    ctrl.open_manual()
    assert seen[-1] == "manual.pdf"


# ---------------------------------------------------------------------- lo que se pinta


class _Shot:
    """Foto de la pizarra que se consulta en coordenadas de la pizarra, sea cual sea la escala."""

    def __init__(self, ov):
        self.img = ov.grab().toImage()

    def pixelColor(self, x, y=None) -> QColor:
        if y is None:
            x, y = x.x(), x.y()
        d = self.img.devicePixelRatio()
        return self.img.pixelColor(int((x + 0.5) * d), int((y + 0.5) * d))


def _blue(c: QColor) -> bool:
    return c.blue() > 150 and c.red() < 120


def test_selection_frame_and_handle_are_painted_and_follow_the_drag(ctrl):
    ov = _ov(ctrl)
    ctrl.set_background("white")
    item = _stroke(ctrl)
    ctrl.set_tool(Tool.SELECT)
    ov.set_selection([item.uid])
    box = ov.items_rect(ov.selected_items())
    corner = box.bottomRight().toPoint()
    assert _blue(_Shot(ov).pixelColor(corner))
    QTest.mousePress(ov, L, NOMOD, box.center().toPoint())
    QTest.mouseMove(ov, box.center().toPoint() + QPoint(0, 60))
    img = _Shot(ov)  # a medio mover: el recuadro y el trazo van con el ratón
    assert _blue(img.pixelColor(corner + QPoint(0, 60))) and not _blue(img.pixelColor(corner))
    assert img.pixelColor(150, 160).lightness() < 60 and img.pixelColor(150, 100).lightness() > 200
    QTest.mouseRelease(ov, L, NOMOD, box.center().toPoint() + QPoint(0, 60))
    ctrl.set_tool(Tool.BRUSH)
    assert not _blue(_Shot(ov).pixelColor(corner + QPoint(0, 60)))


def test_lasso_line_is_painted(ctrl):
    ov = _ov(ctrl)
    ctrl.set_background("white")
    ctrl.set_tool(Tool.SELECT)
    before = _Shot(ov).img
    QTest.mousePress(ov, L, NOMOD, QPoint(300, 300))
    for p in (QPoint(400, 300), QPoint(400, 400)):
        QTest.mouseMove(ov, p)
    during = _Shot(ov)
    assert any(_blue(during.pixelColor(x, 300)) for x in range(305, 395))
    QTest.mouseRelease(ov, L, NOMOD, QPoint(400, 400))
    assert _Shot(ov).img == before


def test_crop_rectangle_is_clear_and_the_rest_dark(ctrl, monkeypatch):
    _crop(ctrl, monkeypatch)
    ov = _ov(ctrl)
    assert _Shot(ov).pixelColor(300, 300).lightness() < 200  # aún sin elegir: todo oscurecido
    QTest.mousePress(ov, L, NOMOD, QPoint(200, 200))
    QTest.mouseMove(ov, QPoint(400, 350))
    img = _Shot(ov)
    assert img.pixelColor(300, 300) == QColor("#ffffff")
    assert img.pixelColor(100, 100).lightness() < 200
    label = [img.pixelColor(x, y).lightness() for x in range(202, 260) for y in range(178, 194)]
    assert min(label) < 60 < 200 < max(label)  # el tamaño, en claro sobre oscuro, encima del rectángulo
    ctrl.escape()
    assert not ctrl.crop_active


def test_pattern_and_zoom_hint_are_painted(ctrl, monkeypatch):
    ov = _ov(ctrl)
    ctrl.set_background("white")
    ctrl.set_pattern("grid")
    colors = {_Shot(ov).pixelColor(x, 401).name() for x in range(300, 400)}
    assert len(colors) > 1
    ctrl.set_pattern("none")
    _screen(monkeypatch)
    ctrl.start_zoom()
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 80)
    img = _Shot(ov)
    assert img.pixelColor(ov.width() // 2, ov.height() - 28 - 6).lightness() < 90  # la ayuda, abajo en el centro


def test_zoom_hint_goes_away_by_itself(ctrl, monkeypatch):
    ov = _ov(ctrl)
    monkeypatch.setattr(overlay_zoom, "_ZOOM_HINT_MS", 150)
    _screen(monkeypatch)
    ctrl.start_zoom()
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 500)
    assert ov.zoom_active
    assert _Shot(ov).pixelColor(ov.width() // 2, ov.height() - 28 - 6).lightness() > 90  # ya no tapa nada


def test_a_destroyed_overlay_leaves_nothing_running(ctrl, qapp, monkeypatch):
    """Al desconectar un monitor su pizarra se destruye: las partes y sus temporizadores, con ella."""
    from PySide6.QtCore import QTimer

    from pizarra_virtual.overlay import Overlay
    from pizarra_virtual.overlay_part import OverlayPart

    monkeypatch.setattr(overlay_zoom, "_ZOOM_HINT_MS", 100)
    errors = []
    monkeypatch.setattr("sys.excepthook", lambda _t, e, _tb: errors.append(e))
    ov = Overlay(ctrl, qapp.primaryScreen(), "otra")
    parts = [v for v in vars(ov).values() if isinstance(v, OverlayPart)]
    timers = ov.findChildren(QTimer)
    assert len(parts) == 12 and len(timers) == 2
    assert all(part.parent() is ov for part in parts)
    ov.start_zoom(QImage(ov.size(), QImage.Format.Format_RGB32), QPointF(50, 50))
    ov.deleteLater()
    QApplication.sendPostedEvents(ov, QEvent.Type.DeferredDelete)
    QTest.qWait(250)
    assert not any(shiboken6.isValid(o) for o in [ov, *parts, *timers])
    assert not errors


# ---------------------------------------------------------------------- lápiz con cada herramienta


def test_pen_crops_and_side_button_cancels(ctrl, monkeypatch):
    saved = []
    monkeypatch.setattr(capture, "save_capture", lambda img, *a: saved.append((img.width(), img.height())) or "x.png")
    _crop(ctrl, monkeypatch)
    _pen(_ov(ctrl), (100, 100), (200, 150), (300, 220))
    d = _ov(ctrl).devicePixelRatioF()
    assert saved[0] == pytest.approx((200 * d, 120 * d), abs=1) and not ctrl.crop_active
    _crop(ctrl, monkeypatch)
    _pen(_ov(ctrl), (100, 100), button=R)
    assert not ctrl.crop_active and len(saved) == 1


def test_pen_moves_the_curtain(ctrl):
    ov = _ov(ctrl)
    ctrl.show_curtain("top")
    ov.set_curtain(100)
    _pen(ov, (300, 105), (300, 200), (300, 305))
    assert ov.curtain == pytest.approx(300, abs=1) and not ctrl.history


def test_pen_laser_leaves_no_ink(ctrl):
    ctrl.set_tool(Tool.LASER)
    _pen(_ov(ctrl), (100, 100), (200, 150))
    assert not ctrl.history and not ctrl.dirty


def test_pen_moves_an_instrument_and_the_side_button_puts_it_back(ctrl):
    ov = _ov(ctrl)
    ctrl.toggle_instrument("ruler")
    ruler = ov.instruments["ruler"]
    a = ruler.to_canvas(QPointF(60, 20))
    x, y = ruler.x, ruler.y
    _pen(ov, (a.x(), a.y()), (a.x() + 30, a.y() + 20))
    assert (ruler.x, ruler.y) == pytest.approx((x + 30, y + 20))
    a = ruler.to_canvas(QPointF(60, 20))
    _tablet(ov, QEvent.Type.TabletPress, a.x(), a.y())
    _tablet(ov, QEvent.Type.TabletMove, a.x() + 50, a.y(), button=NONE, buttons=L)
    _tablet(ov, QEvent.Type.TabletPress, a.x() + 50, a.y(), button=R, buttons=L | R)
    assert (ruler.x, ruler.y) == pytest.approx((x + 30, y + 20))
    _tablet(ov, QEvent.Type.TabletRelease, a.x() + 50, a.y(), button=R, buttons=NONE)
    assert not ctrl.history


def test_pen_side_button_cancels_a_stroke_and_a_moved_selection(ctrl):
    ov = _ov(ctrl)
    _tablet(ov, QEvent.Type.TabletPress, 100, 300)
    _tablet(ov, QEvent.Type.TabletMove, 200, 300, button=NONE, buttons=L)
    _tablet(ov, QEvent.Type.TabletPress, 200, 300, button=R, buttons=L | R)
    _tablet(ov, QEvent.Type.TabletRelease, 200, 300, button=R, buttons=NONE)
    assert not ctrl.history
    item = _stroke(ctrl)
    ctrl.set_tool(Tool.SELECT)
    ov.set_selection([item.uid])
    _tablet(ov, QEvent.Type.TabletPress, 150, 100)
    _tablet(ov, QEvent.Type.TabletMove, 150, 200, button=NONE, buttons=L)
    _tablet(ov, QEvent.Type.TabletPress, 150, 200, button=R, buttons=L | R)
    _tablet(ov, QEvent.Type.TabletRelease, 150, 200, button=R, buttons=NONE)
    assert len(ctrl.history) == 1 and _Shot(ov).pixelColor(150, 100).lightness() < 60


# ---------------------------------------------------------------------- otros huecos


def test_moving_with_shift_keeps_the_axis(ctrl):
    ov = _ov(ctrl)
    item = _stroke(ctrl)
    ctrl.set_tool(Tool.SELECT)
    ov.set_selection([item.uid])
    for dx, dy, expected in ((60, 10, (60, 0)), (8, 50, (0, 50))):
        box = ov.items_rect(ov.selected_items())
        a = box.center().toPoint()
        to = QPointF(a + QPoint(dx, dy))
        QTest.mousePress(ov, L, SHIFT, a)
        QApplication.sendEvent(ov, QMouseEvent(QEvent.Type.MouseMove, to, QPointF(ov.mapToGlobal(to)), NONE, L, SHIFT))
        QTest.mouseRelease(ov, L, SHIFT, to.toPoint())
        now = ov.items_rect(ov.selected_items())
        assert (now.x() - box.x(), now.y() - box.y()) == pytest.approx(expected, abs=1)


@pytest.mark.parametrize("hidden", [True, False])
def test_paste_shows_the_board_and_leaves_the_zoom(ctrl, monkeypatch, hidden):
    if hidden:
        ctrl.toggle_visible()
    else:
        _screen(monkeypatch)
        ctrl.start_zoom()
        QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 80)
        assert ctrl.zoom_active
    QCursor.setPos(QPoint(5000, 5000))  # fuera: se pega en el centro
    QApplication.clipboard().setText("hola")
    assert ctrl.paste()
    item = ctrl.history[-1][1]
    assert isinstance(item, TextItem) and ctrl.visible and not ctrl.zoom_active and ctrl.has_selection


def test_b_key_cycles_every_brush(ctrl):
    ctrl.set_tool(Tool.PENCIL)
    first = ctrl.brush_type
    ctrl.cycle_brush_type()
    assert ctrl.tool == Tool.BRUSH and ctrl.brush_type == first  # la primera vez solo elige el pincel
    seen = []
    for _ in BrushType:
        ctrl.cycle_brush_type()
        seen.append(ctrl.brush_type)
    assert set(seen) == set(BrushType) and seen[-1] == first


def test_effects_and_template_show_a_hidden_board(ctrl):
    for go in (ctrl.toggle_spotlight, ctrl.toggle_show_keys, lambda: ctrl.show_curtain("left"),
               lambda: ctrl.insert_template("venn2" if "venn2" in templates.TEMPLATES
                                            else next(iter(templates.TEMPLATES)))):
        if ctrl.visible:
            ctrl.toggle_visible()
        go()
        assert ctrl.visible


def test_deleting_uncovering_and_images_survive_a_session(ctrl, tmp_path):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.COVER)
    QTest.mousePress(ov, L, NOMOD, QPoint(300, 300))
    QTest.mouseMove(ov, QPoint(420, 380))
    QTest.mouseRelease(ov, L, NOMOD, QPoint(420, 380))
    assert isinstance(ctrl.history[-1][1], CoverItem)
    img = QImage(40, 40, QImage.Format.Format_ARGB32)
    img.fill(QColor("orange"))
    ctrl.paste_image(img)
    ctrl.save_session(str(tmp_path / "x"))
    before = ov.canvas.copy()
    ctrl.new_session()
    ctrl.open_session(str(tmp_path / "x.pizarra"))
    assert ov.canvas == before
    assert [type(i) for i in ctrl.items_for(ov.key)] == [CoverItem, ImageItem]
    ctrl.set_tool(Tool.COVER)
    QTest.mouseClick(ov, L, NOMOD, QPoint(320, 320))
    assert [type(i) for i in ctrl.items_for(ov.key)] == [ImageItem]


def test_typing_tab_home_end_and_ctrl(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, L, NOMOD, QPoint(200, 200))
    tb, CTRL = ctrl.toolbar, Qt.KeyboardModifier.ControlModifier
    QTest.keyClicks(tb, "ab")
    QTest.keyClick(tb, Qt.Key.Key_Return)
    QTest.keyClicks(tb, "cd")
    QTest.keyClick(tb, Qt.Key.Key_Home, CTRL)
    QTest.keyClick(tb, Qt.Key.Key_Tab)
    QTest.keyClick(tb, Qt.Key.Key_End, CTRL)
    QTest.keyClicks(tb, "e")
    QTest.keyClick(tb, Qt.Key.Key_Home)
    QTest.keyClicks(tb, "f")
    QTest.keyClick(tb, Qt.Key.Key_Return, CTRL)  # termina
    assert ctrl.text_editor is None and ctrl.history[-1][1].text == "    ab\nfcde"


def test_pasted_rect_stays_inside_the_screen(ctrl):
    ov = _ov(ctrl)
    QCursor.setPos(ov.mapToGlobal(QPoint(795, 795)))
    img = QImage(200, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor("orange"))
    ctrl.paste_image(img)
    assert QRectF(ov.rect()).contains(ov.items_rect(ov.selected_items()).adjusted(4, 4, -4, -4))


def test_a_replaced_toolbar_no_longer_reacts_to_its_screen(ctrl, qapp, monkeypatch):
    from pizarra_virtual.toolbar_placement import ToolbarPlacement

    ctrl.toolbar.show()
    old = []
    for _ in range(3):
        old.append(ctrl.toolbar)
        ctrl.toggle_basic_toolbar()
        qapp.processEvents()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any(shiboken6.isValid(tb) for tb in old)
    seen = []
    monkeypatch.setattr(ToolbarPlacement, "update_orientation", lambda self: seen.append(self.tb))
    screen = qapp.primaryScreen()
    screen.availableGeometryChanged.emit(screen.availableGeometry())
    qapp.processEvents()
    # (puede haber barras vivas de otras pruebas; lo que no puede reaccionar es una destruida)
    assert ctrl.toolbar in seen and all(shiboken6.isValid(tb) for tb in seen)


def test_dragging_the_toolbar_remembers_the_position(ctrl, qapp, monkeypatch):
    tb = ctrl.toolbar
    tb.show()
    qapp.processEvents()
    ctrl.settings.remove("toolbar/pos")
    here = tb.pos()
    monkeypatch.setattr(QGuiApplication, "mouseButtons", staticmethod(lambda: L))
    tb.move(here + QPoint(30, 0))
    qapp.processEvents()
    assert ctrl.settings.value("toolbar/pos") is None  # no se guarda en cada píxel…
    QTest.qWait(500)
    assert ctrl.settings.value("toolbar/pos") == here + QPoint(30, 0)  # …sino al terminar
