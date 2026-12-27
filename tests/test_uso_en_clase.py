"""Uso en clase: la barra cabe en cualquier pantalla, colores legibles y modos que se restauran."""
import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMessageBox

from pizarra_virtual import controller_captures
from pizarra_virtual.tools import (
    DEFAULT_COLOR, PALETTE, PALETTE_DARK, PALETTE_PAPER, BrushType, Tool, adapt_color, color_name, palette_for,
)


def _room(ctrl, monkeypatch, height):
    """Simula una pantalla con ``height`` px útiles de alto."""
    screen = ctrl.toolbar._current_screen()
    real = screen.geometry()
    monkeypatch.setattr(type(screen), "availableGeometry",
                        lambda self: QRect(real.left(), real.top(), real.width(), height))
    ctrl.toolbar.update_orientation()
    QTest.qWait(80)
    assert not ctrl._rebuild_pending or ctrl.toolbar.findChildren(QDialog)  # de una sola vez


def _setup(ctrl, basic, touch):
    ctrl.set_basic_toolbar(basic)
    ctrl.set_touch_mode(touch)
    QTest.qWait(40)


# ---------------------------------------------------------------------- la barra cabe


@pytest.mark.parametrize("basic", [True, False])
@pytest.mark.parametrize("touch", [True, False])
@pytest.mark.parametrize("height", [464, 412])  # 1366×768 al 150 % y al 175 %, sin la barra de tareas
def test_toolbar_always_fits(ctrl, monkeypatch, basic, touch, height):
    _setup(ctrl, basic, touch)
    _room(ctrl, monkeypatch, height)
    tb = ctrl.toolbar
    for tool in (Tool.BRUSH, Tool.TEXT, Tool.RECT, Tool.SELECT):
        ctrl.set_tool(tool)
        assert tb.height() <= height, tool
        for label in (tb.size_label, tb.opacity_label):  # los textos no se recortan
            assert label.isHidden() or label.sizeHint().width() <= tb.col_width + 4 or label.width() >= \
                label.sizeHint().width(), label.text()
    assert tb.k >= 0.8
    if basic:
        assert tb.k == ctrl.touch_scale  # la básica cabe sin reducir los botones


def test_toolbar_recovers_its_size_on_a_bigger_screen(ctrl, monkeypatch):
    _setup(ctrl, False, True)
    _room(ctrl, monkeypatch, 464)
    assert ctrl.toolbar.k < ctrl.touch_scale
    _room(ctrl, monkeypatch, 1000)
    assert ctrl.toolbar.k == ctrl.touch_scale
    same = ctrl.toolbar
    ctrl.toolbar.update_orientation()
    QTest.qWait(50)
    assert ctrl.toolbar is same  # no se rehace sin motivo


def test_toolbar_is_not_replaced_while_it_has_a_dialog_open(ctrl, monkeypatch):
    _setup(ctrl, False, True)
    box = QMessageBox(ctrl.toolbar)
    box.open()
    old = ctrl.toolbar
    _room(ctrl, monkeypatch, 464)
    assert ctrl.toolbar is old and box.isVisible()
    box.done(0)
    QTest.qWait(250)
    assert ctrl.toolbar is not old and ctrl.toolbar.height() <= 464


@pytest.mark.parametrize("basic, height, warned", [(False, 464, True), (True, 464, False), (False, 1000, False)])
def test_touch_mode_warns_if_big_buttons_do_not_fit(ctrl, monkeypatch, basic, height, warned):
    _setup(ctrl, basic, False)
    _room(ctrl, monkeypatch, height)
    seen = []
    monkeypatch.setattr(ctrl, "notify", lambda title, *a, **k: seen.append(title))
    ctrl.set_touch_mode(True)
    QTest.qWait(80)
    assert (seen == ["Modo táctil"]) is warned
    ctrl.toolbar.update_orientation()
    QTest.qWait(50)
    assert len(seen) == int(warned)  # (solo al activarlo)


# ---------------------------------------------------------------------- barra básica


def test_basic_toolbar_reaches_every_tool_option(ctrl):
    _setup(ctrl, True, False)
    tb = ctrl.toolbar

    def pick(text):
        act = next(a for a in tb.build_options_menu().actions() if a.text().split("\t")[0] == text)
        act.trigger()

    ctrl.set_tool(Tool.BRUSH)
    pick("Formas perfectas")
    pick("Opacidad: 50 %")
    pick(next(a.text() for a in tb.build_options_menu().actions() if a.text().startswith("Pincel: ") and not a.isChecked()))
    assert ctrl.recognize_shapes and ctrl.opacity_for(Tool.BRUSH) == 50 and ctrl.brush_type != BrushType.HARD
    ctrl.set_tool(Tool.RECT)
    pick("Relleno")
    assert ctrl.fill_shapes
    ctrl.set_tool(Tool.TEXT)
    pick("Negrita")
    assert ctrl.text_bold
    ctrl.set_tool(Tool.ERASER)
    assert not tb.opts_btn.isEnabled()  # no tiene opciones


def test_basic_toolbar_shows_and_changes_the_page(ctrl):
    _setup(ctrl, True, False)
    tb = ctrl.toolbar
    assert tb.page_btn.text() == "1/1" and not tb.next_btn.isEnabled()
    next(a for a in tb.build_page_menu().actions() if a.text().startswith("Página nueva")).trigger()
    assert tb.page_btn.text() == "2/2"
    tb.prev_btn.click()
    assert tb.page_btn.text() == "1/2"


def test_page_number_is_never_cut(ctrl):
    _setup(ctrl, True, False)
    btn = ctrl.toolbar.page_btn
    for total in (9, 99, 130):
        while len(ctrl.pages) < total:
            ctrl.new_page()
        assert btn.fontMetrics().horizontalAdvance(btn.text()) <= btn.width(), btn.text()
    assert btn.text() == "130"


# ---------------------------------------------------------------------- colores según el fondo


def _luminance(c: QColor) -> float:
    f = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c.getRgbF()[:3]]
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]


def _contrast(a, b) -> float:
    hi, lo = sorted((_luminance(QColor(a)), _luminance(QColor(b))), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("key", ["chalk", "white"])
def test_quick_colors_are_readable_on_each_board(ctrl, key):
    ctrl.set_background(key)
    board = ctrl.background_color(True)
    weak = [color_name(n) for n in palette_for(key) if _contrast(n, board) < 3]
    assert weak == (["Amarillo"] if key == "white" else [])  # (sobre blanco, solo para destacar)


def test_every_quick_color_has_its_own_place():
    every = PALETTE + PALETTE_DARK + PALETTE_PAPER
    assert len(set(every)) == len(every) == 36


def test_chosen_color_follows_the_board_and_comes_back(ctrl):
    tb = ctrl.toolbar
    assert ctrl.color.name() == DEFAULT_COLOR and tb.color_btn.text() == "Rojo"
    ctrl.set_background("chalk")
    assert ctrl.color.name() == PALETTE_DARK[4] and tb.color_btn.text() == "Rojo"
    tb.swatch_buttons[9].click()
    assert ctrl.color.name() == PALETTE_DARK[9] and tb.color_btn.text() == "Azul"
    ctrl.new_page()
    ctrl.set_background("transparent")
    assert ctrl.color.name() == PALETTE[9]
    ctrl.prev_page()  # cada página tiene su fondo
    assert ctrl.color.name() == PALETTE_DARK[9]


def test_custom_color_never_changes(ctrl):
    ctrl.set_color(QColor("#123456"))
    ctrl.set_background("chalk")
    assert ctrl.color.name() == "#123456" and ctrl.toolbar.color_btn.text() == "#123456"
    assert adapt_color("#123456", "white") == "#123456"


# ---------------------------------------------------------------------- modos


def _zoom(ctrl, monkeypatch):
    ov = next(iter(ctrl.overlays.values()))

    def grab(_screen):
        img = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("white"))
        return img

    monkeypatch.setattr(controller_captures.capture, "grab_screen", grab)
    ctrl.start_zoom()
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 100)
    assert ctrl.zoom_active and ctrl.drawing
    return ov


@pytest.mark.parametrize("drawing", [True, False])
def test_showing_the_board_restores_the_mode(ctrl, drawing):
    ctrl.set_drawing(drawing)
    ctrl.toggle_visible()
    assert not ctrl.visible
    ctrl.toggle_visible()
    assert ctrl.visible and ctrl.drawing is drawing


@pytest.mark.parametrize("drawing", [True, False])
def test_leaving_the_zoom_restores_the_mode(ctrl, monkeypatch, drawing):
    ctrl.set_drawing(drawing)
    _zoom(ctrl, monkeypatch)
    ctrl.escape()
    assert not ctrl.zoom_active and ctrl.visible and ctrl.drawing is drawing


def test_zoom_with_the_board_hidden_hides_it_again(ctrl, monkeypatch):
    ctrl.toggle_visible()
    ov = _zoom(ctrl, monkeypatch)
    ctrl.exit_zoom()
    assert not ctrl.visible and not ov.isVisible()
    ctrl.toggle_visible()
    assert ctrl.drawing  # el modo de antes de ocultarla


def test_mode_chosen_during_the_zoom_wins(ctrl, monkeypatch):
    _zoom(ctrl, monkeypatch)
    ctrl.toolbar.mouse_btn.click()
    assert not ctrl.zoom_active and not ctrl.drawing
    ctrl.set_drawing(True)
    ctrl.exit_zoom()
    assert ctrl.drawing


def test_hiding_during_the_zoom_remembers_the_mode_before_it(ctrl, monkeypatch):
    ctrl.set_drawing(False)
    _zoom(ctrl, monkeypatch)
    ctrl.toggle_visible()
    assert not ctrl.visible and not ctrl.zoom_active
    ctrl.toggle_visible()
    assert not ctrl.drawing


def test_crop_from_the_zoom_restores_the_mode_before_it(ctrl, monkeypatch):
    ctrl.set_drawing(False)
    _zoom(ctrl, monkeypatch)
    ctrl.start_crop()
    assert ctrl.crop_active
    ctrl.escape()
    assert not ctrl.crop_active and not ctrl.drawing and ctrl.visible


@pytest.mark.parametrize("hide", [True, False])
def test_hiding_during_a_capture_keeps_it_hidden(ctrl, monkeypatch, hide):
    ov = next(iter(ctrl.overlays.values()))
    img = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
    monkeypatch.setattr(controller_captures.capture, "grab_screen", lambda _s: img)
    monkeypatch.setattr(controller_captures.capture, "save_capture", lambda _img, *a: "x.png")
    ctrl.capture()
    if hide:
        ctrl.toggle_visible()
    QTest.qWait(controller_captures.CAPTURE_DELAY_MS + 100)
    assert ctrl.last_capture == "x.png"
    assert ctrl.visible is not hide and ov.isVisible() is not hide
