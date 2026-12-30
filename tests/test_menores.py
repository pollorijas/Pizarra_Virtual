"""Revisión a ciegas (después de v1.5.4): errores menores."""
import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from pizarra_virtual import render
from pizarra_virtual.items import (
    ClearItem, DuplicateItem, GroupItem, ImageItem, StampItem, StrokeItem, TextEditItem, TextItem, TransformItem,
    resolve_items, transformed,
)
from pizarra_virtual.tools import BrushType, Tool


@pytest.fixture(autouse=True)
def _app(qapp):
    """Dibujar texto (y otras pruebas) necesita la aplicación de Qt."""
    yield


def _stroke(x, y, **kw):
    return StrokeItem(tool=kw.pop("tool", Tool.BRUSH), rgba=kw.pop("rgba", (0, 0, 0, 255)),
                      size=kw.pop("size", 6.0), points=[(x, y, 6.0), (x + 50, y, 6.0)], **kw)


def _text(text, rgba=(0, 0, 0, 255)):
    return TextItem(rgba=rgba, size=20, opacity=1.0, x=10, y=10, text=text)


# ====================================================================== items.py


def test_transform_with_repeated_uids_moves_once_and_keeps_the_rest():
    a, b = _stroke(0, 0), _stroke(0, 100)
    out = resolve_items([a, b, TransformItem([a.uid, a.uid], 10, 0)])
    assert sorted(o.uid for o in out) == sorted([a.uid, b.uid])
    moved = next(o for o in out if o.uid == a.uid)
    assert moved.points[0][0] == 10


def test_duplicate_with_repeated_uids_makes_one_copy():
    a = _stroke(0, 0)
    out = resolve_items([a, DuplicateItem([a.uid, a.uid], ["n1", "n2"])])
    assert [o.uid for o in out] == [a.uid, "n1"]


def test_text_edit_keeps_the_edited_uid_even_if_the_text_says_otherwise():
    t = _text("a")
    e1 = TextEditItem(t.uid, _text("b"))  # otro uid
    e2 = TextEditItem(t.uid, _text("c"))
    out = resolve_items([t, e1, e2])
    assert [(o.uid, o.text) for o in out] == [(t.uid, "c")]


def test_items_before_clear_all_are_not_returned():
    a, b = _stroke(0, 0), _stroke(0, 50)
    out = resolve_items([a, ClearItem(), b])
    assert len(out) == 2 and isinstance(out[0], ClearItem) and out[1] is b


def test_transform_ignores_a_nonsense_scale():
    a = _stroke(0, 0)
    for bad in (0.0, -2.0, float("nan")):
        t = transformed(a, scale=bad)
        assert t.size == a.size and t.points == a.points


# ====================================================================== render.py


def test_airbrush_stroke_rect_covers_its_drops():
    s = StrokeItem(tool=Tool.BRUSH, rgba=(0, 0, 0, 255), size=540.0, brush=BrushType.AIRBRUSH,
                   points=[(0.0, 0.0, 540.0), (10.0, 0.0, 540.0)])
    seg = render.segment_rect(s, 1)
    assert render.stroke_rect(s).contains(seg)


def test_zero_length_arrow_draws_a_dot_like_a_line():
    from pizarra_virtual.items import ShapeItem

    img = QImage(40, 40, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    render.draw_shape(p, ShapeItem(tool=Tool.ARROW, rgba=(0, 0, 0, 255), size=8, opacity=1.0, x1=20, y1=20, x2=20.2, y2=20))
    p.end()
    assert img.pixelColor(20, 20).alpha() > 0


def test_visibility_checks_accept_groups_and_faint_colors():
    g = GroupItem(items=[_stroke(0, 0)])
    assert render.item_visible(g, [])
    faint = _stroke(0, 0, rgba=(0, 0, 0, 60))
    eraser = _stroke(500, 500, tool=Tool.ERASER)
    assert render.item_visible(faint, [eraser])
    assert render.ink_near(faint, [], QPointF(20, 0), 3)
    assert not render.ink_near(faint, [], QPointF(20, 300), 3)  # lejos


def test_edit_items_are_ignored_when_applied_to_the_canvas():
    canvas = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
    layer = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(0)
    layer.fill(0)
    for item in (TextEditItem("x", _text("a")), TransformItem(["x"]), DuplicateItem(["x"], ["y"])):
        render.apply_item_to_canvas(canvas, layer, item)


def test_draw_text_leaves_the_painter_as_it_was():
    img = QImage(80, 40, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setPen(QColor(1, 2, 3))
    render.draw_text(p, _text("Hola", rgba=(200, 0, 0, 255)))
    assert p.pen().color() == QColor(1, 2, 3)
    p.end()


def test_number_stamp_on_a_light_color_is_readable():
    img = QImage(60, 60, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    render.draw_stamp(p, StampItem(kind="number", rgba=(255, 255, 255, 255), size=56, opacity=1.0, x=30, y=30, label="7"))
    p.end()
    # Hay píxeles oscuros (el número), no solo el blanco del círculo
    dark = [img.pixelColor(x, y) for x in range(15, 45) for y in range(15, 45)]
    assert any(c.alpha() > 200 and c.lightness() < 120 for c in dark)


def test_huge_image_is_not_kept_in_the_cache(monkeypatch):
    from PySide6.QtCore import QBuffer, QIODevice

    small = QImage(10, 10, QImage.Format.Format_ARGB32)
    small.fill(Qt.GlobalColor.red)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    small.save(buf, "PNG")
    data = bytes(buf.data())
    monkeypatch.setattr(render, "IMAGE_CACHE_BYTES", 100)
    render._IMAGE_CACHE.clear()
    assert not render.image_of(ImageItem(data, 0, 0, 10, 10)).isNull()
    assert not render._IMAGE_CACHE


def test_soft_brush_never_paints_behind_the_start():
    st = render.StrokeState(0)
    img = QImage(200, 60, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    color = QColor(0, 0, 0)
    render._soft_segment(p, 100, 30, 40, 100, 30, 40, color, st, True)
    st.carry = 30.0  # quedaba mucho del paso anterior (ancho que baja)
    calls = []
    real = render._soft_dab
    render._soft_dab = lambda p_, x, y, w, c: calls.append(x)
    try:
        render._soft_segment(p, 100, 30, 10, 150, 30, 4, color, st, False)
    finally:
        render._soft_dab = real
    p.end()
    assert calls and min(calls) >= 100


def test_rects_are_well_formed():
    assert isinstance(render.item_rect(_stroke(0, 0)), QRectF)


# ====================================================================== overlay.py

from PySide6.QtCore import QEvent, QPoint  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QGuiApplication, QInputDevice, QKeyEvent, QMouseEvent, QPointingDevice, QTabletEvent, QWheelEvent,
)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

L, R = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NOMOD = Qt.KeyboardModifier.NoModifier
_PEN = None


def _ov(ctrl):
    return ctrl.overlay_for_screen(QGuiApplication.primaryScreen())


def _tablet(ov, kind, x, y, button=L, buttons=None, pressure=0.6):
    global _PEN
    if _PEN is None:
        _PEN = QPointingDevice("pluma de menores", 79, QInputDevice.DeviceType.Stylus,
                               QPointingDevice.PointerType.Pen,
                               QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    pos = QPointF(x, y)
    ev = QTabletEvent(kind, _PEN, pos, QPointF(ov.mapToGlobal(pos)), pressure, 0, 0, 0, 0, 0, NOMOD, button,
                      button if buttons is None else buttons)
    QApplication.sendEvent(ov, ev)


def _move_no_buttons(ov, x, y):
    pos = QPointF(x, y)
    ov.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, pos, QPointF(ov.mapToGlobal(pos)), Qt.MouseButton.NoButton,
                                  Qt.MouseButton.NoButton, NOMOD))


def test_lost_release_does_not_leave_the_laser_stuck_to_the_cursor(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.LASER)
    QTest.mousePress(ov, L, NOMOD, QPoint(100, 100))
    assert ov._laser is not None
    _move_no_buttons(ov, 150, 150)  # el «soltar» no llegó
    assert ov._laser is None
    QTest.mouseRelease(ov, L, NOMOD, QPoint(150, 150))


def test_laser_trail_keeps_only_the_last_points():
    from pizarra_virtual import overlay_effects as overlay

    trail = overlay.LaserTrail(QPointF(0, 0), QColor(255, 0, 0), 8)
    for i in range(overlay.LASER_MAX_POINTS * 3):
        trail.add(QPointF(i, i % 7))
    assert len(trail.points) <= overlay.LASER_MAX_POINTS + overlay.LASER_TRIM
    assert trail.rect().left() > 0  # lo más antiguo ya no cuenta


def test_render_view_without_zoom_is_empty(ctrl):
    assert _ov(ctrl).render_view().isNull()


def test_high_resolution_wheel_needs_a_whole_notch(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.BRUSH)
    before = ctrl.opacities[Tool.BRUSH]
    pos = QPointF(200, 200)

    def wheel(delta):
        ev = QWheelEvent(pos, QPointF(ov.mapToGlobal(pos)), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.ShiftModifier, Qt.ScrollPhase.NoScrollPhase, False)
        ov.wheelEvent(ev)

    for _ in range(3):
        wheel(-30)
    assert ctrl.opacities[Tool.BRUSH] == before  # 90 de 120: todavía no
    wheel(-30)
    assert ctrl.opacities[Tool.BRUSH] != before


def _write(ctrl, ov, text):
    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, L, NOMOD, QPoint(200, 200))
    for ch in text:
        ov.text_key(QKeyEvent(QEvent.Type.KeyPress, 0, NOMOD, ch))


def test_alt_letter_and_ctrl_alt_letter_are_not_typed(ctrl):
    ov = _ov(ctrl)
    _write(ctrl, ov, "a")
    alt = Qt.KeyboardModifier.AltModifier
    ov.text_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_X, alt, "x"))
    ov.text_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_X, alt | Qt.KeyboardModifier.ControlModifier, "x"))
    assert ov._text.text == "a"
    ov.text_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_2, alt | Qt.KeyboardModifier.ControlModifier, "@"))
    assert ov._text.text == "a@"  # AltGr sí escribe


def test_pasted_text_keeps_tabs_and_emoji_joiners_and_has_a_limit():
    assert render.pasteable_text("a\tb\r\nc") == "a    b\nc"
    family = "\U0001F468‍\U0001F469"
    assert render.pasteable_text(family) == family
    assert render.pasteable_text("\x07x") == "x"
    assert len(render.pasteable_text("x" * 50000)) == render.MAX_TEXT_CHARS
    assert render.pasteable_text("xyz", render.MAX_TEXT_CHARS - 1) == "x"


def test_pen_lifted_with_zero_pressure_keeps_the_last_width(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.BRUSH)
    _tablet(ov, QEvent.Type.TabletPress, 100, 100, pressure=0.8)
    for x in range(110, 200, 10):
        _tablet(ov, QEvent.Type.TabletMove, x, 100, pressure=0.8)
    _tablet(ov, QEvent.Type.TabletRelease, 210, 100, pressure=0.0)
    item = ctrl.history[-1][1]
    widths = [w for _x, _y, w in item.points]
    assert widths[-1] >= 0.8 * max(widths)


def test_right_click_while_moving_a_selection_puts_it_back_without_panning(ctrl):
    ov = _ov(ctrl)
    QTest.mousePress(ov, L, NOMOD, QPoint(100, 100))
    QTest.mouseMove(ov, QPoint(300, 100), 3)
    QTest.mouseRelease(ov, L, NOMOD, QPoint(300, 100))
    ctrl.set_tool(Tool.SELECT)
    ctrl.select_all()
    QTest.mousePress(ov, L, NOMOD, QPoint(200, 100))
    QTest.mouseMove(ov, QPoint(260, 160), 3)
    assert ov._sel_mode == "move"
    before = len(ctrl.history)
    QTest.mousePress(ov, R, NOMOD, QPoint(260, 160))
    assert ov._sel_mode is None and ov._sel_img is None and ov._pan_from is None
    QTest.mouseRelease(ov, R, NOMOD, QPoint(260, 160))
    QTest.mouseRelease(ov, L, NOMOD, QPoint(260, 160))
    assert len(ctrl.history) == before  # no se movió


def test_checkpoint_survives_resolving_edited_items():
    from pizarra_virtual.overlay_canvas import _same_item

    a = _stroke(0, 0)
    b = transformed(a, 5, 5)
    c = transformed(a, 5, 5)
    assert b is not c and _same_item(b, c)
    c.mask = [_stroke(0, 0, tool=Tool.ERASER)]
    assert not _same_item(b, c)


# ====================================================================== app.py


class _FakeScreen:
    def __init__(self, name="", manufacturer="", model="", serial="", x=0, y=0):
        self._v = (name, manufacturer, model, serial)
        self._geo = QRectF(x, y, 100, 100).toRect()

    def name(self):
        return self._v[0]

    def manufacturer(self):
        return self._v[1]

    def model(self):
        return self._v[2]

    def serialNumber(self):  # noqa: N802
        return self._v[3]

    def geometry(self):
        return self._geo


def test_screen_key_is_stable_without_a_name():
    from pizarra_virtual.app import screen_key

    assert screen_key(_FakeScreen("DISPLAY1")) == "DISPLAY1"
    assert screen_key(_FakeScreen("", "ACME", "X1", "42")) == "ACME-X1-42"
    assert screen_key(_FakeScreen(x=1920)) == "pantalla-1920,0"


def test_stamp_numbers_count_only_visible_ascii_numbers(ctrl):
    from pizarra_virtual.items import DeleteItem

    def stamp(label):
        return StampItem(kind="number", rgba=(0, 0, 0, 255), size=30, opacity=1.0, x=10, y=10, label=label)

    s1, s5, sup = stamp("1"), stamp("5"), stamp("²")
    for it in (s1, s5, sup):
        ctrl.push("k", it)
    assert ctrl.next_stamp_number() == 6
    ctrl.push("k", DeleteItem([s5.uid]))
    assert ctrl.next_stamp_number() == 2


def test_switching_to_text_clears_the_selection(ctrl):
    ov = _ov(ctrl)
    QTest.mousePress(ov, L, NOMOD, QPoint(100, 100))
    QTest.mouseMove(ov, QPoint(300, 100), 3)
    QTest.mouseRelease(ov, L, NOMOD, QPoint(300, 100))
    ctrl.set_tool(Tool.SELECT)
    ctrl.select_all()
    assert ov.selection
    ctrl.set_tool(Tool.TEXT)
    assert not ov.selection


def test_duplicating_a_stale_selection_does_nothing(ctrl):
    ov = _ov(ctrl)
    ov.selection = ["ya-no-existe"]
    before = len(ctrl.history)
    assert ctrl.duplicate_selection() is False
    assert len(ctrl.history) == before


def test_autodetected_modes_are_not_saved_unless_chosen(ctrl):
    ctrl.settings.remove("touch_mode")
    ctrl._touch_chosen = False
    ctrl._save_settings()
    assert ctrl.settings.value("touch_mode") is None
    ctrl.set_touch_mode(not ctrl.touch_mode)
    assert ctrl.settings.value("touch_mode") is not None


def test_several_mode_changes_rebuild_the_toolbar_once(ctrl, qapp, monkeypatch):
    calls = []
    real = ctrl._rebuild_toolbar
    monkeypatch.setattr(ctrl, "_rebuild_toolbar", lambda: (calls.append(1), real()))
    ctrl.set_touch_mode(not ctrl.touch_mode)
    ctrl.set_basic_toolbar(not ctrl.basic_toolbar)
    qapp.processEvents()
    assert len(calls) == 1


def test_clicking_a_non_capture_notice_does_not_open_the_captures_folder(ctrl, monkeypatch):
    opened = []
    monkeypatch.setattr(ctrl, "open_captures_folder", lambda: opened.append(1))
    ctrl.last_capture = "algo.png"
    ctrl.notify("Sesión guardada", "x")
    ctrl._on_message_clicked()
    assert not opened
    ctrl.notify("Captura guardada", "x", capture=True)
    ctrl._on_message_clicked()
    assert opened


def test_help_escapes_the_folder_and_does_not_create_it(ctrl, tmp_path, monkeypatch):
    from pizarra_virtual import capture

    monkeypatch.setattr(capture, "pictures_dir", lambda: str(tmp_path / "a&b <c>"))
    from PySide6.QtWidgets import QTextBrowser

    dlg = ctrl.build_help_dialog()
    assert "a&b <c>" in dlg.findChild(QTextBrowser).toPlainText()  # se ve tal cual (escapada)
    assert not (tmp_path / "a&b <c>").exists()
    dlg.deleteLater()


def test_ticking_does_not_count_a_button_already_held_as_a_click(ctrl, monkeypatch):
    clicks = []
    monkeypatch.setattr(ctrl, "button_state", lambda: (True, False))
    for ov in ctrl.overlays.values():
        monkeypatch.setattr(ov, "show_click", lambda *a, **k: clicks.append(a), raising=False)
    ctrl._fx_timer.stop()
    ctrl._prev_buttons = (False, False)
    ctrl.ensure_ticking()
    assert ctrl._prev_buttons == (True, False)
    ctrl._fx_timer.stop()


def test_recovery_copies_accumulate_until_shown(ctrl, tmp_path, monkeypatch):
    from pizarra_virtual import controller_sessions

    monkeypatch.setattr(controller_sessions, "documents_dir", lambda: str(tmp_path))
    ov = _ov(ctrl)
    QTest.mousePress(ov, L, NOMOD, QPoint(100, 100))
    QTest.mouseMove(ov, QPoint(200, 120), 3)
    QTest.mouseRelease(ov, L, NOMOD, QPoint(200, 120))
    first = ctrl.save_recovery()
    ctrl.dirty = True  # otro cambio
    monkeypatch.setattr(controller_sessions, "datetime", type("D", (), {"now": staticmethod(
        lambda: __import__("datetime").datetime(2030, 1, 1))}))
    second = ctrl.save_recovery()
    assert first and second and first != second
    assert ctrl._recovered_list() == [first, second]


def test_crop_that_fails_to_start_restores_the_mode(ctrl, monkeypatch):
    from pizarra_virtual import capture

    ov = _ov(ctrl)
    ctrl.set_drawing(False)
    img = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.white)
    monkeypatch.setattr(capture, "grab_screen", lambda screen: img)

    def boom(shot):
        raise RuntimeError("falló")

    monkeypatch.setattr(ov, "start_crop", boom)
    ctrl._capturing = True
    ctrl._do_start_crop(ov.screen_ref, ov, False, False, {"drawing": False, "visible": True, "to_board": False},
                        True)
    assert ctrl._crop is None and not ctrl.drawing and not ctrl._capturing


# ====================================================================== módulos de soporte


def test_session_rejects_items_with_the_wrong_tool_or_stamp():
    import pytest as _pt

    from pizarra_virtual import session

    base = {"rgba": [0, 0, 0, 255], "size": 4, "opacity": 1}
    with _pt.raises(ValueError):
        session.item_from_dict({**base, "type": "stroke", "tool": "text", "points": []})
    with _pt.raises(ValueError):
        session.item_from_dict({**base, "type": "shape", "tool": "brush", "x1": 0, "y1": 0, "x2": 1, "y2": 1})
    with _pt.raises(ValueError):
        session.item_from_dict({**base, "type": "stamp", "kind": "no-existe", "x": 0, "y": 0})


def test_session_clamps_sizes_opacity_and_long_texts():
    from pizarra_virtual import session

    t = session.item_from_dict({"type": "text", "rgba": [0, 0, 0, 255], "size": 1e9, "opacity": 7, "x": 0, "y": 0,
                                "text": "x" * (render.MAX_TEXT_CHARS + 50)})
    assert t.size == session.MAX_ITEM_SIZE and t.opacity == 1.0 and len(t.text) == render.MAX_TEXT_CHARS


def test_session_too_big_when_decompressed_is_a_damaged_file(tmp_path, monkeypatch):
    import gzip

    from pizarra_virtual import session

    monkeypatch.setattr(session, "MAX_SESSION_BYTES", 1000)
    path = tmp_path / "grande.pizarra"
    path.write_bytes(gzip.compress(b" " * 5000))
    with pytest.raises(ValueError):
        session.load_session(str(path), [])


def test_saving_a_session_leaves_no_temporary_file(tmp_path):
    from pizarra_virtual import session

    path = tmp_path / "clase.pizarra"
    page = session.Page()
    page.history.append(("s", _stroke(0, 0)))
    session.save_session(str(path), [page], ["s"])
    assert path.exists() and [p.name for p in tmp_path.iterdir()] == ["clase.pizarra"]
    assert len(session.load_session(str(path), ["s"])[0].history) == 1


def test_a_second_instance_does_not_wipe_the_log_until_it_restarts_it(tmp_path, monkeypatch):
    import logging

    from pizarra_virtual import main

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = logging.getLogger()
    before = list(root.handlers)
    root.handlers = []  # (como al arrancar el programa: sin los registradores de pytest)
    log_dir = tmp_path / "PizarraVirtual"
    log_dir.mkdir()
    (log_dir / "pizarra.log").write_text("registro de la pizarra abierta\n", encoding="utf-8")
    try:
        path = main.setup_logging()
        assert "registro de la pizarra abierta" in open(path, encoding="utf-8").read()
        main.restart_log_file()
        logging.getLogger("pizarra_virtual").warning("nuevo")
        for h in root.handlers:
            h.flush()
        text = open(path, encoding="utf-8").read()
        assert "registro de la pizarra abierta" not in text and "nuevo" in text
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        root.handlers = before


def test_countdown_rounds_up_and_stopwatch_rounds_down():
    from pizarra_virtual.timer import format_time

    assert format_time(400) == "00:01"  # aún no terminó
    assert format_time(59_600) == "01:00"
    assert format_time(0) == "00:00"
    assert format_time(999, countdown=False) == "00:00"
    assert format_time(61_500, countdown=False) == "01:01"


def test_minus_one_minute_never_adds_time(ctrl):
    from pizarra_virtual.timer import TimerWindow

    clock = type("C", (), {"t": 0.0})()
    w = TimerWindow(clock=lambda: clock.t)
    w.beep = lambda: None
    w.start_countdown(8)
    w.add_minutes(-1)
    assert w.total_ms == 8000
    clock.t += 9
    w.tick()
    assert w.finished
    w.add_minutes(-1)
    assert w.finished and not w.running
    w.close()


def test_win_with_only_modifiers_is_not_shown_as_win():
    from pizarra_virtual.keyview import VK_LWIN, VK_SHIFT, KeyWatcher

    kw = KeyWatcher()
    kw.update({VK_LWIN})
    kw.update({VK_LWIN, VK_SHIFT})
    assert kw.update(set()) == []
    kw.update({VK_LWIN})
    assert kw.update(set()) == ["Win"]


def test_shortcuts_with_symbol_keys_are_shown():
    from pizarra_virtual.keyview import VK_CONTROL, KeyWatcher

    kw = KeyWatcher()
    out = kw.update({VK_CONTROL, 0xDB})
    assert len(out) == 1 and out[0].startswith("Ctrl + ")


def test_version_is_the_same_in_the_code_and_the_exe_metadata():
    import os
    import re

    from pizarra_virtual import __version__

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    info = open(os.path.join(root, "version_info.txt"), encoding="utf-8").read()
    nums = ", ".join(__version__.split(".")) + ", 0"
    assert f"filevers=({nums})" in info and f"prodvers=({nums})" in info
    assert re.findall(r"'(?:File|Product)Version', '([\d.]+)'", info) == [f"{__version__}.0"] * 2


def test_selftest_passes():
    from pizarra_virtual import selftest

    assert selftest.run() == 0


def test_icons_have_two_resolutions():
    from pizarra_virtual import icons

    sizes = icons.icon("brush").availableSizes()
    assert len({s.width() for s in sizes}) == 2


def test_a_closed_compass_still_lets_you_move_it_and_draw():
    from pizarra_virtual.instruments import Compass

    c = Compass(300, 300, radius=12)
    near_needle = c.to_canvas(QPointF(-4, 0))
    near_tip = c.to_canvas(QPointF(c.radius + 4, 0))
    assert c.hit(near_needle, 1.0) == "move"
    assert c.hit(near_tip, 1.0) == "draw"
