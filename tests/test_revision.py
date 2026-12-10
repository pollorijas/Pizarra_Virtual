"""Revisión a ciegas (después de v1.5.4): errores críticos y medios."""
import gzip
import json
import math

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QInputDevice, QKeyEvent, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pizarra_virtual import main as app_main
from pizarra_virtual import session
from pizarra_virtual.items import StrokeItem, TextItem
from pizarra_virtual.tools import Tool

L, R = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NOMOD = Qt.KeyboardModifier.NoModifier

_PEN = None


def _ov(ctrl):
    return ctrl.overlay_for_screen(QGuiApplication.primaryScreen())


def _tablet(ov, kind, x, y, button=L, buttons=None):
    global _PEN
    if _PEN is None:
        _PEN = QPointingDevice("pluma de revisión", 78, QInputDevice.DeviceType.Stylus,
                               QPointingDevice.PointerType.Pen,
                               QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    pos = QPointF(x, y)
    ev = QTabletEvent(kind, _PEN, pos, QPointF(ov.mapToGlobal(pos)), 0.6, 0, 0, 0, 0, 0, NOMOD, button,
                      button if buttons is None else buttons)
    QApplication.sendEvent(ov, ev)


def _write_text(ctrl, ov, x, y, text):
    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, L, NOMOD, QPoint(x, y))
    for ch in text:
        ov.text_key(QKeyEvent(QEvent.Type.KeyPress, 0, NOMOD, ch))


# ====================================================================== críticos


def test_disconnecting_a_screen_does_not_close_the_program(ctrl, qapp, monkeypatch):
    """Quitar un monitor o un proyector no debe pedir salir (antes: close() → closeEvent → salir)."""
    asked = []
    monkeypatch.setattr(ctrl, "request_close", lambda: asked.append(True))
    monkeypatch.setattr(ctrl, "quit", lambda: asked.append(True))
    ov = _ov(ctrl)
    screen = ov.screen_ref
    ctrl._remove_screen(screen)
    qapp.processEvents()
    assert not asked and not ctrl._close_pending and not ctrl.shutting_down
    assert ov not in ctrl.overlays.values()
    ctrl._on_screen_added(screen)  # vuelve a conectarse
    qapp.processEvents()
    assert ctrl.overlay_for_screen(screen) is not None


def test_disconnecting_the_screen_being_cropped_restores_the_mode(ctrl, qapp):
    ctrl.set_drawing(False)
    ov = _ov(ctrl)
    shot = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
    shot.fill(Qt.GlobalColor.white)
    ctrl._begin_crop(ov, shot, {"drawing": False, "visible": True, "to_board": False})
    assert ctrl.crop_active and ctrl.drawing
    ctrl._remove_screen(ov.screen_ref)
    qapp.processEvents()
    assert ctrl._crop is None and not ctrl.drawing


def test_screen_gone_during_capture_pause_is_reported_not_used(ctrl, qapp):
    ov = _ov(ctrl)
    screen = ov.screen_ref
    ctrl._remove_screen(screen)
    ctrl._capturing = True
    ctrl._do_start_zoom(screen, ov, QPointF(10, 10), True)
    assert not ctrl._capturing and not ov.zoom_active


def test_pdf_export_failure_ends_the_painter_and_is_reported(ctrl, tmp_path, monkeypatch):
    """Una página que falla al dibujarse ya no deja el pintor activo (cierre de golpe del programa)."""
    def boom():
        yield QImage(40, 30, QImage.Format.Format_RGB32)
        raise MemoryError("sin memoria")

    errors = []
    monkeypatch.setattr(ctrl, "iter_page_images", boom)
    monkeypatch.setattr(ctrl, "_error", lambda *a: errors.append(a))
    assert ctrl.export_pdf(str(tmp_path / "x.pdf")) is None
    assert errors and "sin memoria" in errors[0][1]


def test_pdf_with_an_empty_page_image_is_still_written(tmp_path):
    good = QImage(40, 30, QImage.Format.Format_RGB32)
    good.fill(Qt.GlobalColor.white)
    out = session.export_pdf(str(tmp_path / "x.pdf"), [good, QImage(), good], "t", count=3)
    with open(out, "rb") as f:
        assert f.read(5) == b"%PDF-"


# ====================================================================== medios


def test_pen_side_button_finishes_a_new_text_like_right_click(ctrl):
    ov = _ov(ctrl)
    before = len(ctrl.history)
    _write_text(ctrl, ov, 200, 200, "Hola")
    _tablet(ov, QEvent.Type.TabletPress, 400, 400, button=R)
    _tablet(ov, QEvent.Type.TabletRelease, 400, 400, button=R, buttons=Qt.MouseButton.NoButton)
    assert ov._text is None
    assert len(ctrl.history) == before + 1
    item = ctrl.history[-1][1]
    assert isinstance(item, TextItem) and item.text == "Hola"


def test_programmatic_toolbar_moves_keep_the_users_position(ctrl, qapp):
    tb = ctrl.toolbar
    tb.show()
    qapp.processEvents()
    avail = tb._current_screen().availableGeometry()
    chosen = QPoint(avail.left() + 60, avail.top() + 70)
    tb._user_pos = QPoint(chosen)
    tb.save_position()
    # El programa (o Windows al quitar un monitor) la recoloca: no es una elección del usuario
    tb._move_auto(QPoint(avail.left() + 5, avail.top() + 5))
    tb.move(avail.left() + 9, avail.top() + 9)  # sin botón pulsado
    qapp.processEvents()
    tb.save_position()
    assert ctrl.settings.value("toolbar/pos") == chosen


def test_toolbar_position_off_screen_is_kept_for_when_the_monitor_returns(ctrl, qapp):
    far = QPoint(100000, 100000)  # monitor que ahora no está
    ctrl.settings.setValue("toolbar/pos", far)
    tb = ctrl.toolbar
    tb.restore_position()
    assert tb._user_pos is None
    tb.save_position()
    assert ctrl.settings.value("toolbar/pos") == far


def test_rebuilt_toolbar_stays_where_the_old_one_was(ctrl, qapp):
    tb = ctrl.toolbar
    tb.show()
    avail = tb._current_screen().availableGeometry()
    tb._move_auto(QPoint(avail.left() + 40, avail.top() + 30))
    pos = tb.pos()
    tb._user_pos = QPoint(pos)
    ctrl.toggle_basic_toolbar()
    qapp.processEvents()
    new = ctrl.toolbar
    assert new is not tb and new._user_pos == pos
    # En el mismo sitio, salvo lo justo para que la barra nueva (de otro alto) quepa en la pantalla
    avail = new._current_screen().availableGeometry()
    y = max(avail.top(), min(pos.y(), avail.bottom() - new.frameGeometry().height() + 1))
    assert new.pos() == QPoint(pos.x(), y)


def test_session_with_non_finite_numbers_saves_and_reopens(tmp_path):
    nan, inf = float("nan"), float("inf")
    stroke = StrokeItem(tool=Tool.BRUSH, rgba=(0, 0, 0, 255), size=4.0, opacity=nan,
                        points=[(1.0, 2.0, 1.0), (nan, 3.0, 1.0), (4.0, inf, 1.0), (5.0, 6.0, 1.0)])
    page = session.Page(history=[("s", stroke)])
    path = session.save_session(str(tmp_path / "a"), [page], ["s"])
    data = json.loads(gzip.decompress(open(path, "rb").read()))
    item = data["pages"][0]["items"][0]["item"]
    assert item["points"] == [[1.0, 2.0, 1.0], [5.0, 6.0, 1.0]] and item["opacity"] == 1.0
    pages = session.load_session(path, ["s"])
    loaded = pages[0].history[0][1]
    assert all(math.isfinite(v) for pt in loaded.points for v in pt)


def test_repeated_errors_open_a_single_dialog(qapp, monkeypatch):
    shown = []
    monkeypatch.setattr(app_main, "_show_error", lambda text: shown.append(text))
    monkeypatch.setattr(app_main, "_errors", {"open": False, "pending": False, "shown": set()})
    for _ in range(50):  # p. ej. un error al pintar, 60 veces por segundo
        try:
            raise ValueError("siempre el mismo")
        except ValueError as exc:
            app_main._report_error(type(exc), exc, exc.__traceback__)
    for i in range(20):
        try:
            raise KeyError(i)
        except KeyError as exc:
            app_main._report_error(type(exc), exc, exc.__traceback__)
    assert len(shown) == app_main.MAX_ERROR_DIALOGS
    assert "siempre el mismo" in shown[0]


def test_no_new_error_dialog_while_one_is_open(qapp, monkeypatch):
    shown = []
    monkeypatch.setattr(app_main, "_show_error", lambda text: shown.append(text))
    monkeypatch.setattr(app_main, "_errors", {"open": True, "pending": False, "shown": set()})
    try:
        raise RuntimeError("otro")
    except RuntimeError as exc:
        app_main._report_error(type(exc), exc, exc.__traceback__)
    assert not shown
