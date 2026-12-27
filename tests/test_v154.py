"""v1.5.4: errores menores de la auditoría (estados atascados, ajustes, sesiones raras...)."""
import gzip
import json

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QGuiApplication, QImage, QInputDevice, QPointingDevice, QTabletEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from pizarra_virtual import capture, keyview, render, session
from pizarra_virtual.items import ImageItem, StrokeItem, TextItem
from pizarra_virtual.tools import BrushType, Tool

L, R, M = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton
NOMOD = Qt.KeyboardModifier.NoModifier


def _ov(ctrl):
    return ctrl.overlay_for_screen(QGuiApplication.primaryScreen())


def _drag(ov, pts):
    QTest.mousePress(ov, L, NOMOD, QPoint(*pts[0]))
    for x, y in pts[1:]:
        QTest.mouseMove(ov, QPoint(x, y), 3)
    QTest.mouseRelease(ov, L, NOMOD, QPoint(*pts[-1]))


_PEN = None


def _pen():
    global _PEN
    if _PEN is None:
        _PEN = QPointingDevice("pluma de prueba", 77, QInputDevice.DeviceType.Stylus,
                               QPointingDevice.PointerType.Pen,
                               QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    return _PEN


def _tablet(ov, kind, x, y, button=L, buttons=None):
    pos = QPointF(x, y)
    ev = QTabletEvent(kind, _pen(), pos, QPointF(ov.mapToGlobal(pos)), 0.6, 0, 0, 0, 0, 0, NOMOD, button,
                      button if buttons is None else buttons)
    QApplication.sendEvent(ov, ev)


# ====================================================================== estados atascados


def test_hiding_mid_pen_stroke_does_not_leave_mouse_ignored(ctrl):
    """Pluma apoyada y Ctrl+Alt+H (o una captura): al volver, el ratón dibuja."""
    ov = _ov(ctrl)
    _tablet(ov, QEvent.Type.TabletPress, 100, 100)
    _tablet(ov, QEvent.Type.TabletMove, 140, 120)
    assert ov._tablet_active
    ctrl.toggle_visible()  # se oculta: el «soltar» de la pluma ya no llega
    ctrl.toggle_visible()
    ctrl.set_drawing(True)
    assert not ov._tablet_active and not ov._touch_active
    before = len(ctrl.history)
    _drag(ov, [(300, 300), (360, 330), (420, 360)])
    assert len(ctrl.history) == before + 1


def test_laser_trail_is_released_when_switching_to_mouse_mode(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.LASER)
    QTest.mousePress(ov, L, NOMOD, QPoint(100, 100))
    QTest.mouseMove(ov, QPoint(160, 120), 3)
    assert ov._laser is not None
    ctrl.set_drawing(False)  # (Ctrl+Alt+D con el botón pulsado)
    assert ov._laser is None and ov._trails and ov._trails[-1].released
    ctrl.set_drawing(True)
    QTest.mouseMove(ov, QPoint(300, 300), 3)  # sin pulsar: no alarga ningún trazo
    assert ov._laser is None


def test_curtain_removed_mid_drag_does_not_come_back(ctrl):
    ov = _ov(ctrl)
    ctrl.show_curtain("top")
    edge = ov.curtain_edge()
    QTest.mousePress(ov, L, NOMOD, QPoint(400, int(edge) + 2))
    assert ov._curtain_drag is not None
    ctrl.toggle_curtain()  # se quita con su atajo a mitad de arrastre
    QTest.mouseMove(ov, QPoint(400, 300), 3)
    assert ov.curtain is None and ov._curtain_drag is None


def _zoom(ctrl, ov):
    shot = QImage(ov.canvas.size(), QImage.Format.Format_RGB32)
    shot.fill(Qt.GlobalColor.white)
    shot.setDevicePixelRatio(ov.devicePixelRatioF())
    ov.start_zoom(shot, QPointF(400, 300))
    assert ov.zoom_active


def test_zoom_pan_is_not_stuck_when_release_is_lost(ctrl):
    ov = _ov(ctrl)
    _zoom(ctrl, ov)
    QTest.mousePress(ov, R, NOMOD, QPoint(300, 300))
    assert ov._pan_from is not None
    # El «soltar» llega mientras se usa la pluma (antes se descartaba)
    ov._tablet_active = True
    QTest.mouseRelease(ov, R, NOMOD, QPoint(320, 300))
    ov._tablet_active = False
    assert ov._pan_from is None
    # O no llega nunca: al mover el ratón sin botones se deja de desplazar
    QTest.mousePress(ov, R, NOMOD, QPoint(300, 300))
    from PySide6.QtGui import QMouseEvent

    p = QPointF(350, 320)
    ov.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, p, QPointF(ov.mapToGlobal(p)),
                                  Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, NOMOD))
    assert ov._pan_from is None
    QTest.mouseRelease(ov, R, NOMOD, QPoint(350, 320))  # (QTest recuerda el botón pulsado)
    before = len(ctrl.history)
    _drag(ov, [(200, 200), (260, 230), (300, 260)])
    assert len(ctrl.history) == before + 1  # y el botón izquierdo vuelve a dibujar


def test_pen_side_button_does_not_draw(ctrl):
    ov = _ov(ctrl)
    before = len(ctrl.history)
    _tablet(ov, QEvent.Type.TabletPress, 100, 100, button=R)
    _tablet(ov, QEvent.Type.TabletMove, 200, 150, button=Qt.MouseButton.NoButton, buttons=R)
    _tablet(ov, QEvent.Type.TabletRelease, 200, 150, button=R, buttons=Qt.MouseButton.NoButton)
    assert len(ctrl.history) == before and not ov._tablet_active
    # Con el zoom, el botón lateral desplaza la vista
    _zoom(ctrl, ov)
    tl = QPointF(ov._zoom_tl)
    _tablet(ov, QEvent.Type.TabletPress, 300, 300, button=R)
    _tablet(ov, QEvent.Type.TabletMove, 200, 250, button=Qt.MouseButton.NoButton, buttons=R)
    assert ov._zoom_tl != tl
    _tablet(ov, QEvent.Type.TabletRelease, 200, 250, button=R, buttons=Qt.MouseButton.NoButton)
    assert ov._pan_from is None and len(ctrl.history) == before
    # La punta sigue dibujando
    _tablet(ov, QEvent.Type.TabletPress, 100, 100)
    _tablet(ov, QEvent.Type.TabletMove, 150, 130)
    _tablet(ov, QEvent.Type.TabletRelease, 150, 130)
    assert len(ctrl.history) == before + 1


def test_hiding_mid_selection_move_puts_it_back(ctrl):
    ov = _ov(ctrl)
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    ctrl.set_tool(Tool.SELECT)
    ctrl.select_all()
    QTest.mousePress(ov, L, NOMOD, QPoint(200, 120))
    QTest.mouseMove(ov, QPoint(260, 220), 3)
    assert ov._sel_mode == "move"
    ctrl.toggle_visible()
    assert ov._sel_mode is None and ov._sel_img is None
    ctrl.toggle_visible()
    assert len(ctrl.history) == 1  # no se movió nada a medias


def test_text_survives_screen_scale_change(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, L, NOMOD, QPoint(200, 200))
    for ch in "abc":
        ov.text_key(_key(ch))
    ov.canvas = QImage()  # como si cambiara la resolución o la escala de la pantalla
    ov._ensure_buffers()
    texts = [it for _k, it in ctrl.history if isinstance(it, TextItem)]
    assert texts and texts[-1].text == "abc"


def _key(ch):
    from PySide6.QtGui import QKeyEvent

    return QKeyEvent(QEvent.Type.KeyPress, 0, NOMOD, ch)


def test_wheel_does_nothing_during_crop(ctrl, monkeypatch):
    ov = _ov(ctrl)
    inst = ov.show_instrument("ruler")
    angle, size = inst.angle, ctrl.size_for(ctrl.tool)
    shot = QImage(ov.canvas.size(), QImage.Format.Format_RGB32)
    shot.fill(Qt.GlobalColor.white)
    ctrl._crop = {"drawing": True, "visible": True, "to_board": False}
    ov.start_crop(shot)
    center = QPointF(inst.x, inst.y)  # (sin zoom, vista = lienzo)
    QTest.mouseMove(ov, center.toPoint())
    from PySide6.QtGui import QWheelEvent

    ev = QWheelEvent(center, QPointF(ov.mapToGlobal(center)), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                     NOMOD, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(ov, ev)
    assert inst.angle == angle and ctrl.size_for(ctrl.tool) == size
    ctrl.cancel_crop()


# ====================================================================== controlador


def test_zoom_key_is_ignored_during_crop(ctrl, monkeypatch):
    ov = _ov(ctrl)
    shot = QImage(ov.canvas.size(), QImage.Format.Format_RGB32)
    shot.fill(Qt.GlobalColor.white)
    ctrl._begin_crop(ov, shot, {"drawing": True, "visible": True, "to_board": False})
    ctrl.start_zoom()
    assert not ctrl._capturing and not ctrl.zoom_active
    ctrl.cancel_crop()


def test_capture_flag_is_not_stuck_if_finishing_fails(ctrl, monkeypatch):
    def boom():
        raise RuntimeError("fallo")

    monkeypatch.setattr(ctrl, "_finish_all", boom)
    for start in (ctrl.start_zoom, ctrl.capture, ctrl.start_crop):
        with pytest.raises(RuntimeError):
            start()
        assert not ctrl._capturing


def test_global_hotkeys_wait_for_dialogs_and_captures(ctrl, qapp):
    calls = []
    run = ctrl._guarded_hotkey(lambda: calls.append(1))
    run()
    assert calls == [1]
    ctrl._capturing = True
    run()
    ctrl._capturing = False
    assert calls == [1]
    box = QMessageBox(QMessageBox.Icon.Information, "x", "y", QMessageBox.StandardButton.Ok, ctrl.toolbar)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    box.show()
    qapp.processEvents()
    run()
    box.done(0)
    assert calls == [1]


def test_crop_to_board_switches_drawing_mode_properly(ctrl, monkeypatch):
    ov = _ov(ctrl)
    ctrl.set_drawing(False)
    shot = QImage(ov.canvas.size(), QImage.Format.Format_RGB32)
    shot.fill(Qt.GlobalColor.white)
    ctrl._begin_crop(ov, shot, {"drawing": False, "visible": True, "to_board": True})
    modes = []
    real = ctrl.set_drawing
    monkeypatch.setattr(ctrl, "set_drawing", lambda on: (modes.append(on), real(on)))
    from PySide6.QtCore import QRectF

    ctrl.crop_finished(ov, QRectF(100, 100, 80, 60))
    assert modes == [True] and ctrl.drawing and ctrl.tool == Tool.SELECT


def test_undo_skips_drawings_of_disconnected_screen(ctrl):
    ov = _ov(ctrl)
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    gone = StrokeItem(Tool.BRUSH, (0, 0, 0, 255), 5, points=[(1, 1, 5), (9, 9, 5)])
    ctrl.push("pantalla-desconectada", gone)
    ctrl.undo()  # deshace lo que se ve (el trazo), no lo de la pantalla que ya no está
    assert [it for _k, it in ctrl.history] == [gone]
    assert len(ctrl.redo_stack) == 1
    ctrl.redo()
    assert ctrl.history[0][0] == ov.key and ctrl.history[1][1] is gone  # vuelve a su sitio
    ctrl.undo()
    ctrl.undo()  # solo queda lo de la otra pantalla: no hace nada
    assert [it for _k, it in ctrl.history] == [gone]


def test_one_bad_setting_keeps_the_others(qapp, tmp_path, monkeypatch):
    from pizarra_virtual.app import Controller

    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    settings.setValue("tool", "herramienta_de_una_version_futura")
    settings.setValue("color", "#00ff00")
    settings.setValue("touch_mode", "true")
    settings.setValue("note_color", "pink")
    settings.setValue("spotlight_radius", "no-es-un-numero")
    settings.setValue("sizes", json.dumps({"brush": 33, "pen": "x"}))
    c = Controller(qapp, settings=settings, enable_hotkeys=False, enable_tray=False)
    try:
        assert c.tool == Tool.BRUSH
        assert c.color.name() == "#00ff00" and c.touch_mode and c.note_color == "pink"
        assert c.sizes[Tool.BRUSH] == 33
    finally:
        c.shutdown()
        qapp.processEvents()


def test_unsaved_changes_are_saved_when_windows_logs_off(ctrl, tmp_path, monkeypatch):
    from pizarra_virtual import controller_sessions

    monkeypatch.setattr(controller_sessions, "documents_dir", lambda: str(tmp_path))
    ov = _ov(ctrl)
    assert ctrl.save_recovery() is None  # sin cambios no guarda nada
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    ctrl._on_commit_data()
    files = list(tmp_path.glob("Recuperada *.pizarra"))
    # Sigue «sin guardar» (si Windows no llega a cerrarse, al salir se pregunta), pero una segunda
    # petición sin cambios nuevos no hace otra copia
    assert len(files) == 1 and ctrl.dirty
    ctrl._on_about_to_quit()
    assert len(list(tmp_path.glob("Recuperada *.pizarra"))) == 1
    pages = session.load_session(str(files[0]), ctrl.screen_keys())
    assert len(pages[0].history) == 1
    assert ctrl.settings.value("recovered_session") == str(files[0])


# ====================================================================== archivos y otros


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e999", "1" + "0" * 400])
def test_session_with_invalid_numbers_is_rejected(tmp_path, bad):
    raw = ('{"app":"PizarraVirtual","format":1,"screens":["a"],"pages":[{"items":[{"screen":"a","item":'
           '{"type":"stroke","tool":"brush","rgba":[0,0,0,255],"size":5,"opacity":1,"brush":"soft",'
           '"points":[[0,0,5],[%s,0,5]]}}]}]}' % bad)
    path = tmp_path / "rara.pizarra"
    path.write_bytes(gzip.compress(raw.encode()))
    with pytest.raises(ValueError):
        session.load_session(str(path), ["a"])


def test_soft_brush_never_loops_forever_on_infinite_points():
    img = QImage(50, 50, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    from PySide6.QtGui import QPainter

    item = StrokeItem(Tool.BRUSH, (0, 0, 0, 255), 5, brush=BrushType.SOFT,
                      points=[(0, 0, 5), (float("inf"), 0, 5)])
    p = QPainter(img)
    render.draw_item(p, item)  # (antes: bucle infinito)
    p.end()
    assert render.pen_stroke_samples([]) == []


def test_image_cache_is_bounded(monkeypatch):
    from PySide6.QtCore import QBuffer, QIODevice

    def png(color):
        img = QImage(200, 200, QImage.Format.Format_ARGB32)
        img.fill(color)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    render._IMAGE_CACHE.clear()
    monkeypatch.setattr(render, "IMAGE_CACHE_BYTES", 200 * 200 * 4 * 3)
    items = [ImageItem(png(c), 0, 0, 10, 10) for c in (Qt.GlobalColor.red, Qt.GlobalColor.green,
                                                       Qt.GlobalColor.blue, Qt.GlobalColor.yellow)]
    first = render.image_of(items[0])
    for it in items[1:]:
        render.image_of(it)
    assert len(render._IMAGE_CACHE) == 3  # se descartó la más antigua
    assert not first.isNull() and render.image_of(items[3]).pixelColor(0, 0) == Qt.GlobalColor.yellow
    render._IMAGE_CACHE.clear()


def test_text_rect_covers_stacked_diacritics():
    zalgo = "a" + "́" * 12 + "b" + "̖" * 12
    item = TextItem((0, 0, 0, 255), 30, 1.0, 100, 100, zalgo)
    plain = TextItem((0, 0, 0, 255), 30, 1.0, 100, 100, "ab")
    from PySide6.QtGui import QFontMetricsF

    ink = QFontMetricsF(render.text_font(item)).boundingRect(zalgo).translated(100, 100 + QFontMetricsF(
        render.text_font(item)).ascent())
    rect = render.item_rect(item)
    assert rect.contains(ink) and render.item_rect(plain) == render.text_box(plain).adjusted(-4, -4, 38, 6)


def test_key_view_hides_alt_numpad_codes():
    w = keyview.KeyWatcher()
    alt = keyview.VK_MENU
    assert w.update({alt}) == []
    assert w.update({alt, 0x66}) == []  # Alt + Num 6 (código Alt de un carácter)
    assert w.update({alt}) == []
    assert w.update({alt, 0x73}) == ["Alt + F4"]  # los atajos siguen apareciendo
    assert w.update({keyview.VK_CONTROL, 0x66}) == ["Ctrl + Num 6"]


def test_captures_go_to_the_real_pictures_folder(tmp_path, monkeypatch):
    from pizarra_virtual import winutil

    profile = tmp_path / "perfil"
    onedrive = tmp_path / "OneDrive" / "Imágenes"
    monkeypatch.setenv("USERPROFILE", str(profile))
    folders = {winutil.FOLDERID_PROFILE: str(profile), winutil.FOLDERID_PICTURES: str(onedrive)}
    monkeypatch.setattr(winutil, "known_folder", lambda fid: folders.get(fid))
    assert capture.captures_dir() == str(onedrive / "Capturas Pizarra")
    # Si USERPROFILE apunta a otro sitio (pruebas, perfiles portátiles) se respeta
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "otro"))
    assert capture.captures_dir() == str(tmp_path / "otro" / "Pictures" / "Capturas Pizarra")


# ====================================================================== errores graves


def _write_text(ctrl, ov, x, y, text, mods=NOMOD):
    from PySide6.QtGui import QKeyEvent

    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, L, NOMOD, QPoint(x, y))
    for ch in text:
        ov.text_key(QKeyEvent(QEvent.Type.KeyPress, 0, mods, ch))


def test_altgr_characters_can_be_typed(ctrl):
    """En Windows, AltGr llega como Ctrl+Alt: @, #, €, [ … deben escribirse."""
    ov = _ov(ctrl)
    altgr = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
    _write_text(ctrl, ov, 200, 200, "a")
    _write_text_keys = "@#€[\\"
    from PySide6.QtGui import QKeyEvent

    for ch in _write_text_keys:
        ov.text_key(QKeyEvent(QEvent.Type.KeyPress, 0, altgr, ch))
    assert ov._text.text == "a@#€[\\"
    # Ctrl+V sigue pegando (y Ctrl sin Alt no escribe letras)
    QGuiApplication.clipboard().setText("xy")
    ov.text_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier, "\x16"))
    ov.text_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier, "b"))
    assert ov._text.text == "a@#€[\\xy"


def _bad_sessions(key):
    good_item = {"type": "stroke", "tool": "brush", "rgba": [0, 0, 0, 255], "size": 5, "opacity": 1,
                 "points": [[1, 2, 5], [30, 40, 5]]}

    def doc(item):
        return json.dumps({"app": "PizarraVirtual", "format": 1, "screens": [key],
                           "pages": [{"items": [{"screen": key, "item": item}]}]}).encode()

    full = gzip.compress(doc(good_item))
    return {
        "gzip cortado": full[: len(full) // 2],
        "gzip dañado": full[:10] + b"\x00" * 20 + full[30:],
        "json lista": b"[1, 2, 3]",
        "páginas no son dict": json.dumps({"app": "PizarraVirtual", "pages": [1, 2]}).encode(),
        "punto con 2 valores": doc(dict(good_item, points=[[1, 2]])),
        "color con 2 valores": doc(dict(good_item, rgba=[0, 0])),
        "elemento no es dict": doc(7),
        "edición sin texto": doc({"type": "text_edit", "uid": "u", "text": good_item}),
    }


def test_damaged_sessions_are_rejected_and_current_one_is_kept(ctrl, tmp_path, monkeypatch):
    ov = _ov(ctrl)
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    before = list(ctrl.history)
    errors = []
    monkeypatch.setattr(ctrl, "_error", lambda title, text: errors.append(text))
    monkeypatch.setattr(ctrl, "confirm_discard", lambda action: True)
    for name, raw in _bad_sessions(ov.key).items():
        path = tmp_path / f"{name}.pizarra"
        path.write_bytes(raw)
        with pytest.raises((OSError, ValueError)):
            session.load_session(str(path), [ov.key])
        assert ctrl.open_session(str(path)) is False, name
        assert ctrl.history == before and ctrl.session_path is None, name
    assert len(errors) == len(_bad_sessions(ov.key))


def test_sessions_from_other_monitors_do_not_merge_screens():
    data = {"app": "PizarraVirtual", "format": 1, "screens": ["A", "B"], "pages": [{"items": [
        {"screen": "A", "item": {"type": "clear"}}, {"screen": "B", "item": {"type": "clear"}}]}]}
    pages = session.session_from_dict(data, ["B", "C"])
    assert [k for k, _ in pages[0].history] == ["C", "B"]  # antes: las dos en B
    pages = session.session_from_dict(data, ["X"])
    assert [k for k, _ in pages[0].history] == ["X", "X"]  # una sola pantalla: todo en ella


def test_stamp_is_removed_by_two_and_three_finger_gestures(ctrl, touch):
    ov = _ov(ctrl)
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    _drag(ov, [(100, 300), (200, 320), (300, 340)])
    ctrl.set_tool(Tool.STAMP)

    def tap(fingers):
        QTest.touchEvent(ov, touch).press(0, QPoint(500, 500)).commit()
        seq = QTest.touchEvent(ov, touch).stationary(0)
        for k in range(1, fingers):
            seq.press(k, QPoint(500 + 60 * k, 500))
        seq.commit()
        seq = QTest.touchEvent(ov, touch)
        for k in range(fingers):
            seq.release(k, QPoint(500 + 60 * k, 500))
        seq.commit()

    tap(2)  # deshacer: quita el último trazo, no el sello del primer dedo
    assert [type(i).__name__ for _k, i in ctrl.history] == ["StrokeItem"]
    assert len(ctrl.redo_stack) == 1
    tap(3)  # rehacer: vuelve el trazo (antes el sello vaciaba lo que había para rehacer)
    assert [type(i).__name__ for _k, i in ctrl.history] == ["StrokeItem", "StrokeItem"]
    assert ctrl.redo_stack == []


def test_two_finger_gesture_while_typing_keeps_the_text(ctrl, touch):
    ov = _ov(ctrl)
    _drag(ov, [(100, 500), (200, 520), (300, 540)])
    _write_text(ctrl, ov, 200, 200, "Hola mundo")
    inside = render.text_box(ov._text).center().toPoint()
    QTest.touchEvent(ov, touch).press(0, inside).commit()
    QTest.touchEvent(ov, touch).stationary(0).press(1, QPoint(inside.x() + 80, inside.y())).commit()
    QTest.touchEvent(ov, touch).release(0, inside).release(1, QPoint(inside.x() + 80, inside.y())).commit()
    assert ov._text is not None and ov._text.text == "Hola mundo"
    assert len(ctrl.history) == 1  # el trazo anterior no se deshizo
    ov.finish_current()
    assert [it.text for _k, it in ctrl.history if isinstance(it, TextItem)] == ["Hola mundo"]


def test_right_click_keeps_new_text_and_pans_zoom(ctrl):
    ov = _ov(ctrl)
    _write_text(ctrl, ov, 200, 200, "nuevo")
    QTest.mouseClick(ov, R, NOMOD, QPoint(600, 600))
    assert [it.text for _k, it in ctrl.history if isinstance(it, TextItem)] == ["nuevo"]
    # Con zoom: el botón derecho mueve la vista y el texto sigue abierto
    _zoom(ctrl, ov)
    _write_text(ctrl, ov, 300, 300, "otro")
    tl = QPointF(ov._zoom_tl)
    QTest.mousePress(ov, R, NOMOD, QPoint(400, 400))
    QTest.mouseMove(ov, QPoint(300, 350), 3)
    QTest.mouseRelease(ov, R, NOMOD, QPoint(300, 350))
    assert ov._zoom_tl != tl and ov._text is not None and ov._text.text == "otro"
    from PySide6.QtGui import QWheelEvent

    z = ov._zoom
    c = QPointF(300, 300)
    QApplication.sendEvent(ov, QWheelEvent(c, QPointF(ov.mapToGlobal(c)), QPoint(), QPoint(0, 120),
                                           Qt.MouseButton.NoButton, NOMOD, Qt.ScrollPhase.NoScrollPhase, False))
    assert ov._zoom > z and ov._text is not None  # la rueda también acerca con el texto abierto


def test_pen_ignores_palm_and_fingers(ctrl, touch):
    ov = _ov(ctrl)
    # La palma se apoya primero (goma) y luego llega la pluma: la goma se descarta
    QTest.touchEvent(ov, touch).press(0, QPoint(600, 600)).commit()
    _tablet(ov, QEvent.Type.TabletPress, 100, 100)
    QTest.touchEvent(ov, touch).move(0, QPoint(650, 620)).commit()
    _tablet(ov, QEvent.Type.TabletMove, 150, 120)
    _tablet(ov, QEvent.Type.TabletMove, 200, 140)
    _tablet(ov, QEvent.Type.TabletRelease, 200, 140)
    QTest.touchEvent(ov, touch).move(0, QPoint(700, 640)).commit()  # tras levantar la pluma
    QTest.touchEvent(ov, touch).release(0, QPoint(700, 640)).commit()
    items = [it for _k, it in ctrl.history]
    assert len(items) == 1 and items[0].points[0][:2] == (100.0, 100.0)  # solo el trazo de la pluma
    # Con la pluma apoyada, un dedo no dibuja
    _tablet(ov, QEvent.Type.TabletPress, 100, 300)
    QTest.touchEvent(ov, touch).press(0, QPoint(600, 300)).commit()
    QTest.touchEvent(ov, touch).move(0, QPoint(650, 320)).commit()
    QTest.touchEvent(ov, touch).release(0, QPoint(650, 320)).commit()
    _tablet(ov, QEvent.Type.TabletMove, 150, 320)
    _tablet(ov, QEvent.Type.TabletRelease, 150, 320)
    assert len(ctrl.history) == 2
    assert all(x < 400 for x, _y, _w in ctrl.history[-1][1].points)  # sin zigzag hacia el dedo


def test_help_fits_on_small_screens(ctrl, monkeypatch):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QDialogButtonBox

    screen = ctrl.toolbar.screen()
    small = QRect(0, 0, 1366, 728)
    monkeypatch.setattr(type(screen), "availableGeometry", lambda self: small)
    dlg = ctrl.build_help_dialog()
    dlg.show()
    QApplication.processEvents()
    assert dlg.frameGeometry().height() <= 728 and small.contains(dlg.frameGeometry())
    assert dlg.findChild(QDialogButtonBox).isVisible()
    dlg.done(0)


# ====================================================================== errores medios


def test_thin_long_lines_can_be_selected():
    from pizarra_virtual.items import ShapeItem

    for size in (1, 2):
        line = ShapeItem(Tool.LINE, (0, 0, 0, 255), size, 1.0, 0, 0, 3000, 0)
        eraser = StrokeItem(Tool.ERASER, (0, 0, 0, 255), 20, points=[(10, -50, 20), (10, 50, 20)])
        assert render.item_visible(line, [eraser])
        rect = ShapeItem(Tool.RECT, (0, 0, 0, 255), size, 1.0, 0, 0, 1600, 900)
        assert render.item_visible(rect, [eraser])
    gone = StrokeItem(Tool.ERASER, (0, 0, 0, 255), 80, points=[(-100, 0, 80), (3100, 0, 80)])
    assert not render.item_visible(ShapeItem(Tool.LINE, (0, 0, 0, 255), 2, 1.0, 0, 0, 3000, 0), [gone])


def test_moving_erased_items_carries_only_nearby_erasers():
    from pizarra_virtual.items import TransformItem, resolve_items

    far = [StrokeItem(Tool.ERASER, (0, 0, 0, 255), 20, points=[(2000 + i, 2000, 20), (2010 + i, 2000, 20)])
           for i in range(30)]
    near = StrokeItem(Tool.ERASER, (0, 0, 0, 255), 20, points=[(50, 0, 20), (50, 100, 20)])
    stroke = StrokeItem(Tool.BRUSH, (0, 0, 0, 255), 5, points=[(0, 50, 5), (100, 50, 5)])
    out = resolve_items([stroke, *far, near, TransformItem([stroke.uid], 10, 0)], bounds=render.item_rect)
    assert len(out[-1].mask) == 1  # (antes se llevaba las 31 gomas)


def test_undo_with_long_history_only_redraws_the_end(ctrl):
    ov = _ov(ctrl)
    for i in range(80):
        ctrl.push(ov.key, StrokeItem(Tool.PEN, (0, 0, 0, 255), 6,
                                     points=[(20 + i * 8, 100, 6), (20 + i * 8, 200, 6), (30 + i * 8, 260, 6)]))
    ov.rebuild()
    full = ov.canvas.copy()
    drawn = []
    real = render.apply_item_to_canvas
    import pizarra_virtual.overlay as overlay_mod

    def spy(canvas, layer, item):
        drawn.append(item)
        real(canvas, layer, item)

    overlay_mod.render.apply_item_to_canvas = spy
    try:
        ctrl.undo()
        assert 0 < len(drawn) <= 30  # no las 79
        ctrl.redo()
    finally:
        overlay_mod.render.apply_item_to_canvas = real
    assert ov.canvas == full  # el resultado es idéntico


def test_click_in_long_pasted_text_is_fast(ctrl):
    import time

    item = TextItem((0, 0, 0, 255), 20, 1.0, 10, 10, "palabra " * 3000)
    t = time.perf_counter()
    idx = render.text_index_at(item, QPointF(500, 15))
    assert time.perf_counter() - t < 0.2
    from PySide6.QtGui import QFontMetricsF

    fm = QFontMetricsF(render.text_font(item))
    assert abs(fm.horizontalAdvance(item.text[:idx]) - 490) <= fm.maxWidth()


def test_text_dragged_while_editing_keeps_its_erased_part(ctrl):
    from pizarra_virtual.items import TextEditItem, resolve_items

    text = TextItem((0, 0, 0, 255), 60, 1.0, 50, 100, "██████████")
    eraser = StrokeItem(Tool.ERASER, (0, 0, 0, 255), 40, points=[(120, 50, 40), (120, 250, 40)])
    edit = TextEditItem(text.uid, TextItem((0, 0, 0, 255), 60, 1.0, 250, 100, "██████████", uid=text.uid))
    out = resolve_items([text, eraser, edit], bounds=render.item_rect)
    moved = out[-1]
    assert isinstance(moved, TextItem) and moved.x == 250
    assert len(moved.mask) == 1 and moved.mask[0].points[0][0] == 320  # el hueco viajó +200


def test_pdf_export_renders_pages_one_at_a_time(ctrl, tmp_path, monkeypatch):
    for _ in range(3):
        ctrl.new_page()
    seen = []
    real = session.export_pdf

    def spy(path, images, title="", count=None):
        assert not isinstance(images, list) and count == 4
        return real(path, (seen.append(1) or img for img in images), title, count)

    monkeypatch.setattr(session, "export_pdf", spy)
    out = ctrl.export_pdf(str(tmp_path / "x.pdf"))
    assert out and len(seen) == 4 and (tmp_path / "x.pdf").stat().st_size > 0


def test_thick_pen_draws_quickly_and_without_gaps():
    import math
    import time

    pts = [(100 + k * 0.8, 500 + 200 * math.sin(k / 60), 30) for k in range(2000)]
    item = StrokeItem(Tool.PEN, (0, 0, 0, 255), 30, points=pts)
    img = QImage(1800, 1000, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    from PySide6.QtGui import QPainter

    t = time.perf_counter()
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    render.draw_item(p, item)
    p.end()
    assert time.perf_counter() - t < 1.0  # (antes ~1,4 s)
    # Sin rendijas: a lo largo del centro del trazo todo está cubierto
    for k in range(10, 1990, 7):
        x, y, _w = pts[k]
        assert img.pixelColor(round(x), round(y)).alpha() == 255, k
