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
    from pizarra_virtual import app as app_mod

    monkeypatch.setattr(app_mod, "documents_dir", lambda: str(tmp_path))
    ov = _ov(ctrl)
    assert ctrl.save_recovery() is None  # sin cambios no guarda nada
    _drag(ov, [(100, 100), (200, 120), (300, 140)])
    ctrl._on_commit_data()
    files = list(tmp_path.glob("Recuperada *.pizarra"))
    assert len(files) == 1 and not ctrl.dirty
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
