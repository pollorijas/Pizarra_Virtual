"""Proteger el trabajo: autoguardado, recuperación, estado del archivo, sesión nueva y borrado real."""
import json
import gzip
import os

import pytest
from PySide6.QtCore import QEvent, QPoint, QSettings, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from pizarra_virtual import app as app_mod
from pizarra_virtual import controller_captures, controller_sessions
from pizarra_virtual import autosave, render, session, winutil
from pizarra_virtual.items import (
    ClearItem, DeleteItem, DuplicateItem, GroupItem, StrokeItem, TextEditItem, TextItem, TransformItem, resolve_items,
)
from pizarra_virtual.tools import Tool


@pytest.fixture(autouse=True)
def docs(tmp_path, monkeypatch):
    folder = tmp_path / "Documentos"
    folder.mkdir()
    monkeypatch.setattr(controller_sessions, "documents_dir", lambda: str(folder))
    return folder


@pytest.fixture(autouse=True)
def no_modal_errors(monkeypatch):
    """Un cuadro de error esperaría un clic para siempre: aquí es un fallo de la prueba."""
    def fail(_self, title, text):
        raise AssertionError(f"{title}: {text}")

    monkeypatch.setattr(app_mod.Controller, "_error", fail)


def _stroke(x=100, y=100, tool=Tool.BRUSH):
    return StrokeItem(tool, (0, 0, 0, 255), 6.0, points=[(x, y, 6.0), (x + 50, y, 6.0)])


def _text(text, x=10, y=10):
    return TextItem((0, 0, 0, 255), 20, 1.0, x, y, text)


def _ov(ctrl):
    return ctrl.overlay_for_screen(QGuiApplication.primaryScreen())


def _draw(ctrl, item=None):
    ov = _ov(ctrl)
    item = item or _stroke()
    ctrl.push(ov.key, item)
    ov.apply_item(item)
    return item


def _copies():
    folder = winutil.app_data_dir()
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def _autosave(ctrl):
    assert ctrl.autosaver.save()
    ctrl.autosaver.wait()


def _second(qapp, tmp_path):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    return app_mod.Controller(qapp, settings=settings, enable_hotkeys=False, enable_tray=False)


def _answer(ctrl, text):
    box = ctrl._recovery_box
    next(b for b in box.buttons() if b.text() == text).click()


# ---------------------------------------------------------------------- autoguardado


def test_autosave_writes_a_copy_only_when_something_changed(ctrl):
    _autosave(ctrl)
    assert _copies() == []  # sin cambios no hay copia
    _draw(ctrl)
    _autosave(ctrl)
    (name,) = _copies()
    path = os.path.join(winutil.app_data_dir(), name)
    before = os.stat(path).st_mtime_ns
    _autosave(ctrl)
    assert os.stat(path).st_mtime_ns == before  # nada nuevo: no se vuelve a escribir
    _draw(ctrl)
    _autosave(ctrl)
    assert len(session.load_session(path, ctrl.screen_keys())[0].history) == 2 and len(_copies()) == 1
    assert ctrl.dirty  # autoguardar no es guardar


def test_the_timer_autosaves_by_itself(ctrl, monkeypatch):
    monkeypatch.setattr(autosave, "AUTOSAVE_MS", 20)
    ctrl.autosaver.start()
    _draw(ctrl)
    for _ in range(100):
        QTest.qWait(20)
        if _copies():
            break
    ctrl.autosaver.wait()
    assert len(_copies()) == 1


def test_autosave_waits_while_drawing(ctrl):
    ov = _ov(ctrl)
    _draw(ctrl)
    ctrl.set_tool(Tool.BRUSH)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(300, 300))
    assert ctrl.autosaver.save() is False and _copies() == []
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(320, 300))
    _autosave(ctrl)
    assert len(_copies()) == 1


def test_autosave_includes_the_text_being_written_without_interrupting(ctrl):
    ov = _ov(ctrl)
    ctrl.set_tool(Tool.TEXT)
    QTest.mouseClick(ov, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
    for ch in "hola":
        ov.text_key(QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, ch))
    _autosave(ctrl)
    path = os.path.join(winutil.app_data_dir(), _copies()[0])
    assert session.load_session(path, ctrl.screen_keys())[0].history[-1][1].text == "hola"
    assert ctrl.text_editor is ov and not ctrl.history


def test_saving_or_quitting_removes_the_copy(ctrl, docs, monkeypatch):
    _draw(ctrl)
    _autosave(ctrl)
    assert ctrl.save_session(str(docs / "Clase"))
    assert _copies() == []
    _draw(ctrl)
    _autosave(ctrl)
    assert len(_copies()) == 1
    monkeypatch.setattr(ctrl, "confirm_discard", lambda _a: True)
    monkeypatch.setattr(ctrl.app, "quit", lambda: None)
    ctrl.quit()
    assert _copies() == []


def test_autosave_failure_is_reported_once(ctrl, monkeypatch):
    seen = []
    monkeypatch.setattr(ctrl, "notify", lambda *a, **k: seen.append(a))

    def fail(*_a, **_k):
        raise OSError("disco lleno")

    monkeypatch.setattr(session, "save_session", fail)
    _draw(ctrl)
    for _ in range(3):
        _autosave(ctrl)
    assert len(seen) == 1 and "disco lleno" in seen[0][1]


def test_work_is_recovered_after_a_crash(ctrl, qapp, tmp_path, docs):
    _draw(ctrl)
    assert ctrl.save_session(str(docs / "Fracciones"))
    _draw(ctrl)
    _autosave(ctrl)
    ctrl.shutdown()  # se cuelga: no pasa por «Salir»
    assert len(_copies()) == 1
    c = _second(qapp, tmp_path)
    try:
        c.start()
        qapp.processEvents()
        assert _copies() == []
        (copy,) = docs.glob("Recuperada * - Fracciones.pizarra")
        assert "«Fracciones»" in c._recovery_box.text()
        _answer(c, "Recuperar")
        assert len(c.history) == 2 and c.dirty
        assert c.session_path is None and c._session_name() == "Fracciones"  # Ctrl+S pregunta dónde
        assert c.save_session(str(docs / "Fracciones"))
        assert not copy.exists() and not c.dirty
        assert len(session.load_session(str(docs / "Fracciones.pizarra"), c.screen_keys())[0].history) == 2
        assert not c._recovered_list()
    finally:
        c.dirty = False
        c.shutdown()


def test_not_recovering_keeps_the_file_and_does_not_ask_again(ctrl, qapp, tmp_path, docs):
    _draw(ctrl)
    _autosave(ctrl)
    ctrl.shutdown()
    c = _second(qapp, tmp_path)
    try:
        c.start()
        qapp.processEvents()
        _answer(c, "Ahora no")
        assert not c.history and not c._recovered_list()
        assert len(list(docs.glob("Recuperada *.pizarra"))) == 1
    finally:
        c.shutdown()


def test_the_question_comes_back_if_it_was_not_answered(ctrl, qapp, tmp_path):
    _draw(ctrl)
    _autosave(ctrl)
    ctrl.shutdown()
    for _ in range(2):
        c = _second(qapp, tmp_path)
        c.start()
        qapp.processEvents()
        assert c._recovery_box.isVisible()
        c.shutdown()


def test_copy_made_when_windows_logs_off_disappears_if_it_is_saved_after_all(ctrl, docs):
    _draw(ctrl)
    ctrl._on_commit_data()
    assert len(list(docs.glob("Recuperada *"))) == 1
    ctrl.save_session(str(docs / "Clase"))
    assert not list(docs.glob("Recuperada *")) and not ctrl._recovered_list()


# ---------------------------------------------------------------------- estado y sesión nueva


def test_toolbar_shows_the_file_and_pending_changes(ctrl, docs):
    title = ctrl.toolbar.title
    assert "Pizarra" in title.text() and "●" not in title.text()
    _draw(ctrl)
    assert "●" in title.text() and "cambios sin guardar" in title.toolTip()
    ctrl.save_session(str(docs / "Sumas"))
    assert "Sumas" in title.text() and "●" not in title.text()
    ctrl.undo()
    assert "●" in title.text()
    menu = ctrl.build_file_menu(ctrl.toolbar)
    menu.aboutToShow.emit()
    assert menu.actions()[0].text() == "Sumas — cambios sin guardar"


def test_a_long_or_odd_name_does_not_widen_the_toolbar(ctrl, docs):
    width = ctrl.toolbar.width()
    _draw(ctrl)
    assert ctrl.save_session(str(docs / "A & un nombre muy largo para la barra de herramientas"))
    ctrl.toolbar.refit()
    assert ctrl.toolbar.width() == width
    assert "A &amp; " in ctrl.toolbar.title.text() and "herramientas" in ctrl.toolbar.title.toolTip()


def test_new_session_asks_and_starts_blank(ctrl, docs, monkeypatch):
    _draw(ctrl)
    ctrl.save_session(str(docs / "Ayer"))
    ctrl.new_page()
    _draw(ctrl)
    monkeypatch.setattr(ctrl, "confirm_discard", lambda _a: False)
    assert not ctrl.new_session() and len(ctrl.pages) == 2
    monkeypatch.setattr(ctrl, "confirm_discard", lambda _a: True)
    ctrl.set_background("white")
    assert ctrl.new_session()
    assert len(ctrl.pages) == 1 and not ctrl.history and ctrl.background == "white"
    assert ctrl.session_path is None and not ctrl.dirty


def test_an_emptied_board_does_not_ask_to_save_unless_it_has_a_file(ctrl, docs, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(1) or QMessageBox.StandardButton.Cancel)
    _draw(ctrl)
    ctrl.clear_all()
    assert ctrl.confirm_discard("salir") and not asked
    _draw(ctrl)
    ctrl.save_session(str(docs / "Clase"))
    ctrl.clear_all()
    assert not ctrl.confirm_discard("salir") and asked  # el archivo aún tiene lo borrado


# ---------------------------------------------------------------------- lo borrado no queda en el archivo


def _raw(path):
    return gzip.decompress(open(path, "rb").read()).decode("utf-8")


def test_cleared_drawings_are_not_in_the_file_but_can_still_be_undone(ctrl, docs):
    _draw(ctrl, _text("SECRETO"))
    ctrl.clear_all()
    _draw(ctrl, _text("visible"))
    ctrl.save_session(str(docs / "Clase"))
    raw = _raw(docs / "Clase.pizarra")
    assert "SECRETO" not in raw and "visible" in raw
    ctrl.undo()
    ctrl.undo()
    assert [i.text for i in ctrl.items_for(_ov(ctrl).key)] == ["SECRETO"]


def test_deleted_items_are_not_in_the_file(ctrl, docs):
    ov = _ov(ctrl)
    gone = _draw(ctrl, _text("SECRETO"))
    _draw(ctrl, _text("visible"))
    ctrl.push(ov.key, TransformItem([gone.uid], 5, 5))
    ctrl.push(ov.key, DeleteItem([gone.uid]))
    ctrl.save_session(str(docs / "Clase"))
    raw = _raw(docs / "Clase.pizarra")
    assert "SECRETO" not in raw and gone.uid not in raw


def test_trimming_never_changes_what_is_seen():
    a, b, c, d = _text("a"), _text("b"), _stroke(), _text("d")
    copy = "c" * 8
    history = [("s", _stroke()), (None, ClearItem()), ("s", a), ("s", GroupItem([b, d])), ("s", c),
               ("s", _stroke(tool=Tool.ERASER)), ("s", DuplicateItem([a.uid, c.uid], [copy, "x"], 9, 9)),
               ("s", DeleteItem([a.uid, d.uid, "x"])), ("s", TextEditItem(copy, _text("a2", 40, 40))),
               ("s", TransformItem([b.uid, d.uid], 3, 4)), ("s", TextEditItem(b.uid, _text("b2"))),
               ("t", _text("otra"))]

    def seen(h, key):
        return [i for i in resolve_items([i for k, i in h if k in (None, key)], bounds=render.item_rect)
                if not isinstance(i, ClearItem)]

    short = session.trimmed(history)
    assert len(short) < len(history)
    for key in "st":
        assert seen(short, key) == seen(history, key)
    assert d.uid not in repr(short)


def test_file_format_is_the_same_as_before(tmp_path):
    pages = [session.Page(), session.Page([("s", _stroke())], background="white")]
    path = session.save_session(str(tmp_path / "x"), pages, ["s"])
    data = json.loads(_raw(path))
    assert list(data) == ["app", "format", "version", "screens", "pages"] and data["screens"] == ["s"]
    assert [len(p["items"]) for p in data["pages"]] == [0, 1] and data["pages"][1]["background"] == "white"


# ---------------------------------------------------------------------- captura con la pizarra oculta


@pytest.mark.parametrize("hidden", [False, True])
def test_capture_does_not_show_what_was_hidden(ctrl, qapp, monkeypatch, hidden):
    ov = _ov(ctrl)
    _draw(ctrl)

    def grab(_screen):
        img = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("white"))
        return img

    monkeypatch.setattr(controller_captures.capture, "grab_screen", grab)
    if hidden:
        ctrl.toggle_visible()
    ctrl.capture(True)
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 200)
    img = QImage(ctrl.last_capture)
    scale = img.width() / ov.width()
    assert (img.pixelColor(int(120 * scale), int(100 * scale)) == QColor("white")) is hidden
