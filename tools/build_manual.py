"""Genera «Manual de usuario.pdf» a partir de docs/manual.html con imágenes de la propia aplicación.

Uso:  python tools/build_manual.py [--out "dist/Manual de usuario.pdf"] [--images carpeta]

Las imágenes (barra de herramientas, ejemplos de dibujo, pautas y herramientas de
presentación) se generan en el momento con Qt en modo «offscreen», así el manual siempre
muestra la versión actual del programa.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# Siempre sin pantalla: las imágenes mueven el cursor (QCursor.setPos), que con una plataforma
# real movería el ratón de verdad, y su tamaño no debe depender de la pantalla del equipo
os.environ["QT_QPA_PLATFORM"] = "offscreen"
WIN_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if sys.platform == "win32" and os.environ["QT_QPA_PLATFORM"].startswith("offscreen"):
    # En Windows el modo «offscreen» de Qt busca las fuentes en <Qt>/lib/fonts, carpeta que
    # PySide6 no incluye: sin esto no hay ninguna fuente y cada letra sale como un cuadrado.
    os.environ.setdefault("QT_QPA_FONTDIR", WIN_FONTS)

from PySide6.QtCore import (  # noqa: E402
    QBuffer, QEvent, QIODevice, QMarginsF, QPoint, QPointF, QRect, QRectF, QSettings, Qt, QUrl,
)
from PySide6.QtGui import (  # noqa: E402
    QColor, QCursor, QFont, QFontDatabase, QFontInfo, QFontMetrics, QImage, QKeyEvent, QLinearGradient, QPageLayout, QPageSize,
    QPainter, QPdfWriter, QTextDocument,
)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pizarra_virtual import __version__, icons, session  # noqa: E402
from pizarra_virtual.tools import PATTERNS, Tool  # noqa: E402

W, H = 760, 460  # zona de las capturas de ejemplo (px lógicos)
FAMILIES = ["Segoe UI", "Arial", "DejaVu Sans", "sans-serif"]
# Frases que deben poder leerse (y copiarse) en el PDF generado
REQUIRED_TEXT = ["Manual de usuario", "Atajos de teclado", "Solución de problemas", "Ratón libre", "Exportar a PDF"]


class ManualError(RuntimeError):
    pass


def ui_font(point_size: float = 9.0) -> QFont:
    f = QFont()
    f.setFamilies(FAMILIES)
    f.setPointSizeF(point_size)
    return f


def check_fonts() -> str:
    """Comprueba que Qt tiene fuentes reales; si no, el texto saldría como cuadrados negros."""
    families = QFontDatabase.families()
    if not families:
        raise ManualError("Qt no encontró ninguna fuente (QT_QPA_FONTDIR=%r)" % os.environ.get("QT_QPA_FONTDIR"))
    fm = QFontMetrics(ui_font(12))
    # Con la fuente de reserva todos los caracteres son cajas del mismo ancho
    if fm.horizontalAdvance("i") >= fm.horizontalAdvance("W") or not fm.inFont("ñ"):
        raise ManualError("La fuente elegida no tiene glifos válidos (familias: %s)" % ", ".join(families[:10]))
    return f"{len(families)} familias; texto con «{QFontInfo(ui_font()).family()}»"


def _drag(ov, pts, delay=6):
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*pts[0]))
    for x, y in pts[1:]:
        QTest.mouseMove(ov, QPoint(int(x), int(y)), delay)
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(*map(int, pts[-1])))


def _type(ctrl, ov, x, y, text, size, color, bold=False):
    ctrl.set_tool(Tool.TEXT)
    ctrl.set_size(size)
    ctrl.set_color(QColor(color))
    ctrl.set_text_bold(bold)
    QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
    for ch in text:
        key = Qt.Key.Key_Return if ch == "\n" else 0
        QApplication.sendEvent(ctrl.toolbar, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier,
                                                       "" if ch == "\n" else ch))
    QTest.keyClick(ctrl.toolbar, Qt.Key.Key_Escape)


def _sample_drawing(ctrl, ov):
    """Una «clase» de ejemplo con varias herramientas."""
    _type(ctrl, ov, 40, 40, "Fotosíntesis", 40, "#1b3f7a", bold=True)
    ctrl.set_tool(Tool.HIGHLIGHTER)
    ctrl.set_color(QColor("#ffeb3b"))
    _drag(ov, [(38, 64), (290, 64)])
    _type(ctrl, ov, 44, 120, "luz + agua + CO₂  →  glucosa + O₂", 26, "#212121")
    ctrl.set_tool(Tool.PEN)
    ctrl.set_size(4)
    ctrl.set_color(QColor("#c62828"))
    _drag(ov, [(150 + 120 * math.cos(a / 12), 230 + 40 * math.sin(a / 12)) for a in range(0, 78)])
    ctrl.set_tool(Tool.ARROW)
    ctrl.set_size(4)
    ctrl.set_color(QColor("#2e7d32"))
    _drag(ov, [(300, 250), (450, 330)])
    ctrl.set_tool(Tool.RECT)
    ctrl.set_color(QColor("#1e88e5"))
    _drag(ov, [(460, 300), (700, 400)])
    _type(ctrl, ov, 478, 350, "¡Importante!", 30, "#1e88e5")
    ctrl.set_tool(Tool.BRUSH)
    ctrl.set_size(10)
    ctrl.set_color(QColor("#8e24aa"))
    _drag(ov, [(560 + 60 * math.cos(a / 8), 170 + 60 * math.sin(a / 8)) for a in range(0, 52)])


def _crop(img: QImage, w=W, h=H) -> QImage:
    d = img.devicePixelRatio()
    out = img.copy(QRect(0, 0, round(w * d), round(h * d)))
    out.setDevicePixelRatio(1.0)
    return out


def _label(img: QImage, text: str) -> QImage:
    out = QImage(img)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont()
    f.setPixelSize(max(14, out.height() // 14))
    f.setBold(True)
    p.setFont(f)
    box = QRectF(10, 10, out.width() * 0.7, f.pixelSize() * 1.7)
    box.setWidth(p.fontMetrics().horizontalAdvance(text) + 24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(30, 32, 38, 220))
    p.drawRoundedRect(box, 6, 6)
    p.setPen(QColor(255, 255, 255))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return out


def _mosaic(images: list[QImage], cols: int, gap: int = 12) -> QImage:
    w, h = images[0].width(), images[0].height()
    rows = math.ceil(len(images) / cols)
    out = QImage(cols * w + (cols - 1) * gap, rows * h + (rows - 1) * gap, QImage.Format.Format_RGB32)
    out.fill(QColor(255, 255, 255))
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for i, img in enumerate(images):
        x, y = (i % cols) * (w + gap), (i // cols) * (h + gap)
        p.drawImage(QRectF(x, y, w, h), img)
        p.setPen(QColor(190, 195, 205))
        p.drawRect(QRectF(x, y, w - 1, h - 1))
    p.end()
    return out


def _texto_editado(ctrl, ov, shot):
    """Un texto ya escrito abierto de nuevo para editarlo (marco discontinuo y cursor)."""

    ctrl.set_tool(Tool.TEXT)
    text = next(i for i in ctrl.items_for(ov.key) if getattr(i, "text", "") == "¡Importante!")
    from pizarra_virtual import render

    box = render.text_box(text)
    QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(int(box.right() - 4), int(box.center().y())))
    ov._trails.clear()  # sin la tinta del láser de la imagen anterior
    for ch in " (repasar)":
        QApplication.sendEvent(ctrl.toolbar, QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, ch))
    ov._caret_on = True
    img = shot("Editar un texto ya escrito")
    QTest.keyClick(ctrl.toolbar, Qt.Key.Key_Escape)
    return img


def build_images() -> dict[str, QImage]:
    app = QApplication.instance() or QApplication([])
    app.setFont(ui_font())  # la misma letra que la aplicación en Windows (Segoe UI)
    tmp = tempfile.mkdtemp()
    old_profile = os.environ.get("USERPROFILE")
    os.environ["USERPROFILE"] = tmp
    try:
        return _build_images(app, tmp)
    finally:
        if old_profile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = old_profile
        shutil.rmtree(tmp, ignore_errors=True)


def _build_images(app, tmp: str) -> dict[str, QImage]:
    from pizarra_virtual.app import Controller

    settings = QSettings(os.path.join(tmp, "s.ini"), QSettings.Format.IniFormat)
    settings.setValue("basic_toolbar", "false")  # la barra completa (la básica tiene su propia imagen)
    ctrl = Controller(app, settings=settings, enable_hotkeys=False, enable_tray=False)
    ctrl.start()
    app.processEvents()
    ov = next(iter(ctrl.overlays.values()))
    if ov.width() < W or ov.height() < H:  # los recortes de las imágenes saldrían con zonas vacías
        raise ManualError(f"La pantalla virtual mide {ov.width()}x{ov.height()}: se necesitan al menos {W}x{H}")
    tb = ctrl.toolbar
    images: dict[str, QImage] = {"icono.png": icons.app_icon_image(144)}

    # Barra de herramientas en una columna (la herramienta pincel muestra sus opciones)
    ctrl.set_tool(Tool.BRUSH)
    tb.set_two_columns(False)
    tb.refit()
    app.processEvents()
    images["barra.png"] = tb.grab().toImage()
    tb.move(5000, 0)

    # Ejemplo de clase sobre cuadrícula
    ctrl.set_background("white")
    ctrl.set_pattern("grid")
    _sample_drawing(ctrl, ov)
    page_img = session.render_page(ctrl.page, ctrl.items_for(ov.key), ov.width(), ov.height(), scale=2.0)
    images["ejemplo.png"] = _crop(page_img)

    # Pautas
    pats = []
    for key in [k for k in PATTERNS if k != "none"]:
        empty = session.Page(background="white", pattern=key)
        img = session.render_page(empty, [], ov.width(), ov.height(), scale=1.0)
        pats.append(_label(_crop(img, 420, 300), PATTERNS[key]))
    chalk = session.render_page(session.Page(background="chalk", pattern="cartesian"), [], ov.width(), ov.height(),
                                scale=1.0)
    pats.append(_label(_crop(chalk, 420, 300), "Pizarra verde + plano"))
    images["pautas.png"] = _mosaic(pats, 4)

    # Herramientas de presentación sobre el ejemplo
    def shot(name):
        app.processEvents()
        img = ov.grab().toImage()
        return _label(_crop(img), name)

    QCursor.setPos(ov.mapToGlobal(QPoint(170, 130)))
    ctrl.toggle_spotlight()
    ctrl._tick()
    foco = shot("Foco")
    ctrl.set_spotlight_shape("rect")
    QCursor.setPos(ov.mapToGlobal(QPoint(250, 125)))
    ctrl._tick()
    foco_rect = shot("Foco rectangular (Mayús+F)")
    ctrl.set_spotlight_shape("circle")
    ctrl.toggle_spotlight()
    ctrl.toggle_curtain()
    ov.set_curtain(150)
    cortina = shot("Cortina")
    ctrl.toggle_curtain()
    QCursor.setPos(ov.mapToGlobal(QPoint(380, 220)))
    ctrl.toggle_highlight()
    state = {"b": (False, False)}
    ctrl.button_state = lambda: state["b"]
    ctrl._tick()
    state["b"] = (True, False)
    ctrl._tick()
    QTest.qWait(120)
    state["b"] = (False, False)
    ctrl._tick()
    resaltar = shot("Resaltar cursor y clics")
    ctrl.toggle_highlight()
    ctrl.set_tool(Tool.LASER)
    ctrl.set_color(QColor("#e53935"))
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(470, 150))
    for i in range(36):
        QTest.mouseMove(ov, QPoint(int(470 + 90 * math.cos(i / 5.6)), int(110 + 45 * math.sin(i / 5.6))), 5)
    QCursor.setPos(ov.mapToGlobal(QPoint(560, 110)))
    ctrl._tick()
    laser = shot("Láser con tinta temporal")
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(560, 110))
    images["presentacion.png"] = _mosaic([foco, foco_rect, cortina, resaltar, laser, _texto_editado(ctrl, ov, shot)], 2)

    images["figuras.png"] = _shapes_and_stamps()
    images["novedades.png"], images["temporizador.png"] = _v14_images(ctrl, ov, app)
    images["plantillas.png"] = _templates_mosaic()
    images.update(_v15_images(ctrl, ov, app))

    ctrl.dirty = False
    ctrl.shutdown()
    return images


def _v14_images(ctrl, ov, app):
    """Formas perfectas (antes / después), selección, imagen pegada y temporizador."""
    from pizarra_virtual import render
    from pizarra_virtual.items import ImageItem, StrokeItem, TextItem, transformed
    from pizarra_virtual.shape_recognition import recognize

    # 1) Formas perfectas: a mano (izquierda) y reconocidas (derecha)
    tile = QImage(W, H, QImage.Format.Format_ARGB32)
    tile.fill(QColor(255, 255, 255))
    p = QPainter(tile)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rng = random.Random(3)

    def hand(pts):
        return StrokeItem(Tool.PEN, (27, 63, 122, 255), 4,
                          points=[(x + rng.uniform(-3, 3), y + rng.uniform(-3, 3), 4) for x, y in pts])
    circle = [(190 + 80 * math.cos(k / 14), 150 + 75 * math.sin(k / 14)) for k in range(95)]
    tri = []
    for a, b in (((110, 420), (190, 270)), ((190, 270), (275, 420)), ((275, 420), (108, 418))):
        tri += [(a[0] + (b[0] - a[0]) * k / 40, a[1] + (b[1] - a[1]) * k / 40) for k in range(41)]
    for pts in (circle, tri):
        raw = hand(pts)
        render.draw_item(p, raw)
        shape = recognize(raw)
        render.draw_item(p, transformed(shape, dx=330))
    p.setPen(QColor(120, 120, 120))
    f = QFont()
    f.setPixelSize(40)
    p.setFont(f)
    p.drawText(QRectF(330, 180, 120, 100), Qt.AlignmentFlag.AlignCenter, "→")
    p.end()
    formas = _label(tile, "Formas perfectas: a mano → exactas")

    # 2) Selección con su recuadro (sobre el ejemplo de clase)
    ctrl.set_tool(Tool.SELECT)
    zone = QRectF(440, 280, 300, 140)  # el recuadro azul con «¡Importante!»
    chosen = [i.uid for i in ctrl.items_for(ov.key)
              if getattr(i, "uid", None) and zone.contains(render.item_rect(i).center())]
    if not chosen:
        raise ManualError("no hay nada que seleccionar en el ejemplo")
    ov.set_selection(chosen)
    app.processEvents()
    sel = _label(_crop(ov.grab().toImage()), "Seleccionar: mover y cambiar de tamaño")
    ov.clear_selection()

    # 3) Imagen pegada (una foto de ejemplo dibujada aquí) con una anotación encima
    photo = QImage(360, 220, QImage.Format.Format_RGB32)
    g = QPainter(photo)
    g.setRenderHint(QPainter.RenderHint.Antialiasing)
    sky = QLinearGradient(0, 0, 0, 220)
    sky.setColorAt(0, QColor(120, 180, 240))
    sky.setColorAt(1, QColor(210, 235, 255))
    g.fillRect(photo.rect(), sky)
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(QColor(76, 140, 74))
    g.drawEllipse(QRectF(-60, 140, 300, 160))
    g.drawEllipse(QRectF(150, 120, 300, 180))
    g.setBrush(QColor(255, 213, 79))
    g.drawEllipse(QRectF(270, 25, 55, 55))
    g.end()
    page = session.Page(background="white")
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    photo.save(buf, "PNG")
    img_item = ImageItem(bytes(buf.data()), 60, 80, 360, 220)
    note = StrokeItem(Tool.PEN, (229, 57, 53, 255), 4,
                      points=[(330 + 45 * math.cos(k / 8), 52 + 45 * math.sin(k / 8) + 60, 4) for k in range(52)])
    label = TextItem((229, 57, 53, 255), 26, 1.0, 440, 90, "el Sol", True)
    pasted = _label(_crop(session.render_page(page, [img_item, note, label], W, H, scale=1.0)),
                    "Imagen pegada (Ctrl+V) y anotada")

    # 4) Temporizador
    ctrl.start_timer(300)
    win = ctrl.timer_window
    t0 = win.clock()
    win.clock = lambda: t0 + 132
    win.tick()
    app.processEvents()
    timer_img = win.grab().toImage()
    ctrl.hide_timer()
    return _mosaic([formas, sel, pasted], 3), timer_img


def _v15_images(ctrl, ov, app) -> dict[str, QImage]:
    """Notas adhesivas, tapar zona, cortina desde un lado, teclas en pantalla, recorte y modo táctil."""
    from pizarra_virtual import overlay as overlay_mod

    out: dict[str, QImage] = {}
    ctrl.clear_all()
    ctrl.set_background("white")
    ctrl.set_pattern("ruled")
    ov._trails.clear()

    # 1) Notas adhesivas sobre un ejercicio
    _type(ctrl, ov, 40, 50, "Ejercicio 3", 34, "#1b3f7a", bold=True)
    _type(ctrl, ov, 40, 120, "¿Cuánto es 2 + 3 × 4?", 28, "#212121")
    for color, (x, y), text in (("yellow", (430, 40), "Tarea:\nleer pág. 32"),
                                ("pink", (440, 200), "¡Prueba\nel viernes!"),
                                ("blue", (60, 250), "Primero la\nmultiplicación")):
        ctrl.set_note_color(color)
        ctrl.set_tool(Tool.NOTE)
        ctrl.set_size(26)
        QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(x, y))
        for ch in text:
            key = Qt.Key.Key_Return if ch == "\n" else 0
            QApplication.sendEvent(ctrl.toolbar, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier,
                                                           "" if ch == "\n" else ch))
        QTest.keyClick(ctrl.toolbar, Qt.Key.Key_Escape)
    app.processEvents()
    notas = _label(_crop(ov.grab().toImage()), "Notas adhesivas")

    # 2) Tapar zona: la respuesta tapada (y una ya descubierta)
    ctrl.clear_all()
    _type(ctrl, ov, 40, 50, "Respuestas", 34, "#1b3f7a", bold=True)
    for i, (q, a) in enumerate((("2 + 3 × 4 =", "14"), ("(2 + 3) × 4 =", "20"), ("10 − 4 ÷ 2 =", "8"))):
        _type(ctrl, ov, 40, 130 + i * 90, q, 30, "#212121")
        _type(ctrl, ov, 300, 130 + i * 90, a, 30, "#c62828", bold=True)
    ctrl.set_tool(Tool.COVER)
    for i in range(3):
        _drag(ov, [(285, 105 + i * 90), (330, 130 + i * 90), (380, 158 + i * 90)])
    # Se descubre solo la del medio; las otras siguen tapadas
    QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(330, 220))
    app.processEvents()
    tapar = _label(_crop(ov.grab().toImage()), "Tapar zona: clic para descubrir")

    # 3) Cortina desde la izquierda sobre una tabla
    ctrl.clear_all()
    _type(ctrl, ov, 40, 120, "Año      1810      1818      1891", 30, "#212121", bold=True)
    _type(ctrl, ov, 40, 200, "Hecho   Junta     Indep.    Guerra", 30, "#212121")
    ctrl.set_tool(Tool.BRUSH)
    ctrl.show_curtain("left")
    ov.set_curtain(300)
    app.processEvents()
    cortina = _label(_crop(ov.grab().toImage()), "Cortina desde la izquierda")
    ctrl.toggle_curtain()

    # 4) Teclas en pantalla
    ctrl.clear_all()
    ctrl.set_background("transparent")
    ctrl.set_pattern("none")
    now = overlay_mod.now_ms()
    ov.show_key("Ctrl + C", now)
    ov.show_key("Ctrl + V", now)
    ov.show_key("Ctrl + V", now)
    app.processEvents()
    full = ov.grab().toImage()
    d = full.devicePixelRatio()
    keys_tile = QImage(W, H, QImage.Format.Format_RGB32)
    keys_tile.fill(QColor(236, 240, 246))
    p = QPainter(keys_tile)
    src = QRectF((ov.width() - W) / 2 * d, (ov.height() - H) * d, W * d, H * d)
    p.drawImage(QRectF(0, 0, W, H), full, src)
    p.end()
    teclas = _label(keys_tile, "Teclas pulsadas (Ctrl+Alt+K)")
    ov.clear_keys()
    out["notas.png"] = _mosaic([notas], 1)
    out["presentacion15.png"] = _mosaic([tapar, cortina, teclas], 3)

    # 5) Recortar zona (la pantalla congelada con el rectángulo elegido)
    ctrl.set_background("white")
    ctrl.set_pattern("grid")
    _sample_drawing(ctrl, ov)
    app.processEvents()
    frozen = ov.grab().toImage()
    ov.start_crop(frozen)
    ov._crop_press(QPointF(430, 270))
    ov._crop_move(QPointF(720, 420))
    app.processEvents()
    out["recorte.png"] = _crop(ov.grab().toImage(), W, H)
    ov.end_crop()

    # 6) Regla, transportador y compás sobre papel cuadriculado
    ctrl.clear_all()
    ctrl.set_background("white")
    ctrl.set_pattern("grid")
    ctrl.set_tool(Tool.BRUSH)
    ctrl.set_color(QColor("#1e88e5"))
    ctrl.set_size(5)
    for kind in ("ruler", "protractor", "compass"):
        ctrl.toggle_instrument(kind)
    ruler, pr, comp = (ov.instruments[k] for k in ("ruler", "protractor", "compass"))
    ruler.x, ruler.y = 30 + ruler.length / 2, 70
    ruler.set_angle(0, free=True)
    y = ruler.y + ruler.width / 2 + 8
    _drag(ov, [(70 + i * 12, y + (i % 3) * 4) for i in range(30)])  # recto, junto a la regla
    pr.x, pr.y, pr.radius, pr.measure = 230, 420, 170, 50
    comp.x, comp.y, comp.radius = 600, 330, 100
    ctrl.set_color(QColor("#e53935"))
    q = comp.pencil()
    pts = [(q.x(), q.y())] + [(600 + 150 * math.cos(math.radians(-i * 6)), 330 + 150 * math.sin(math.radians(-i * 6)))
                              for i in range(1, 46)]
    _drag(ov, pts)  # arco de 270° con el compás
    app.processEvents()
    out["instrumentos.png"] = _crop(ov.grab().toImage())
    ctrl.hide_instruments()
    ctrl.set_color(QColor("#e53935"))

    # 7) Barra en modo táctil
    ctrl.set_touch_mode(True)
    QTest.qWait(50)
    tb = ctrl.toolbar
    tb.set_two_columns(True)  # en dos columnas: más baja
    tb.refit()
    app.processEvents()
    out["barra_tactil.png"] = tb.grab().toImage()
    ctrl.set_touch_mode(False)
    QTest.qWait(50)

    # 8) Barra básica y su menú «Más»
    ctrl.set_basic_toolbar(True)
    QTest.qWait(50)
    tb = ctrl.toolbar
    tb.refit()
    app.processEvents()
    bar = tb.grab().toImage()
    menu = tb.build_basic_menu()
    menu.adjustSize()
    more = menu.grab().toImage()
    d = bar.devicePixelRatio()
    gap = 24
    img = QImage(round((bar.width() / d + gap + more.width() / more.devicePixelRatio()) * 2),
                 round(max(bar.height() / d, more.height() / more.devicePixelRatio()) * 2),
                 QImage.Format.Format_RGB32)
    img.setDevicePixelRatio(2)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QPointF(0, 0), bar)
    p.drawImage(QPointF(bar.width() / d + gap, 0), more)
    p.end()
    out["barra_basica.png"] = img
    ctrl.set_basic_toolbar(False)
    QTest.qWait(50)
    ctrl.toolbar.move(5000, 0)
    return out


def _shapes_and_stamps() -> QImage:
    """Las figuras de «Más figuras» y los sellos, con su nombre."""
    from pizarra_virtual import render
    from pizarra_virtual.items import ShapeItem, StampItem
    from pizarra_virtual.tools import EXTRA_SHAPES, LINEAR_SHAPES, STAMPS, TOOL_SPECS

    cell_w, cell_h, cols = 150, 150, 6
    entries = [("shape", t) for t in EXTRA_SHAPES] + [("stamp", k) for k in STAMPS]
    rows = math.ceil(len(entries) / cols)
    img = QImage(cols * cell_w, rows * cell_h, QImage.Format.Format_RGB32)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont()
    f.setPixelSize(14)
    for i, (kind, what) in enumerate(entries):
        x, y = (i % cols) * cell_w, (i // cols) * cell_h
        if kind == "shape":
            if what in LINEAR_SHAPES:
                x1, y1, x2, y2 = x + 25, y + 100, x + 125, y + 25
            else:
                x1, y1, x2, y2 = x + 30, y + 15, x + 120, y + 105
            render.draw_shape(p, ShapeItem(what, (27, 63, 122, 255), 4, 1.0, x1, y1, x2, y2))
            label = TOOL_SPECS[what].label
        else:
            render.draw_stamp(p, StampItem(what, (229, 57, 53, 255), 70, 1.0, x + cell_w / 2, y + 62, "1"))
            label = "Sello: " + STAMPS[what].split(" (")[0]
        p.setFont(f)
        p.setPen(QColor(60, 60, 60))
        p.drawText(QRectF(x + 4, y + 112, cell_w - 8, 38),
                   Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, label)
    p.end()
    return img


def _templates_mosaic() -> QImage:
    from pizarra_virtual import render, templates
    from pizarra_virtual.items import flatten

    tiles = []
    for key, (label, _fn) in templates.TEMPLATES.items():
        tile = QImage(640, 400, QImage.Format.Format_ARGB32)
        tile.fill(QColor(255, 255, 255))
        p = QPainter(tile)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for it in flatten([templates.build(key, QRectF(20, 70, 600, 320), (27, 63, 122, 255), 3)]):
            render.draw_item(p, it)
        p.end()
        short = {"venn2": "Venn (2 conjuntos)", "venn3": "Venn (3 conjuntos)"}.get(key, label.split(" (")[0])
        tiles.append(_label(tile, short))
    return _mosaic(tiles, 3)


def build_pdf(out: str, images: dict[str, QImage]) -> str:
    with open(os.path.join(ROOT, "docs", "manual.html"), encoding="utf-8") as f:
        html = f.read().replace("{VERSION}", __version__)
    doc = QTextDocument()
    doc.setDefaultFont(ui_font(10.5))
    doc.setDefaultStyleSheet(
        "h1 { color: #1b3f7a; font-size: 26pt; }"
        "h2 { color: #1b3f7a; font-size: 16pt; margin-top: 16px; }"
        "h3 { color: #2f6fd1; font-size: 12pt; margin-top: 10px; }"
        "th { text-align: left; }"
        "td, th, li, p { font-size: 10pt; }")
    missing = sorted(set(re.findall(r'<img src="([^"]+)"', html)) - set(images))
    if missing:
        raise ManualError(f"El manual usa imágenes que no se generaron: {missing}")
    for name, img in images.items():
        doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), img)
    doc.setHtml(html)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # Se borra el anterior: si no se pudiera escribir el nuevo (p. ej. el PDF está abierto en
    # Windows), la comprobación no debe aprobar el manual viejo
    try:
        if os.path.exists(out):
            os.remove(out)
    except OSError as e:
        raise ManualError(f"No se puede reemplazar {out}: {e}") from e
    writer = QPdfWriter(out)
    writer.setTitle(f"Pizarra Virtual {__version__} — Manual de usuario")
    writer.setCreator("Pizarra Virtual")
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                     QMarginsF(16, 14, 16, 14), QPageLayout.Unit.Millimeter))
    doc.print_(writer)
    del writer  # cierra el archivo
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise ManualError(f"No se pudo escribir {out}")
    return out


def verify_pdf(path: str) -> str:
    """Lee el PDF generado y comprueba que su texto es real (no cajas sin letras)."""
    try:
        import pypdf
    except ImportError as e:
        raise ManualError("Falta pypdf (pip install -r requirements-dev.txt): no se puede comprobar el PDF") from e
    reader = pypdf.PdfReader(path)
    text = " ".join(
        " ".join((page.extract_text() or "").split()) for page in reader.pages)
    missing = [t for t in REQUIRED_TEXT if t not in text]
    if missing:
        raise ManualError(f"El PDF no contiene texto legible: faltan {missing} (extraídos {len(text)} caracteres)")
    fonts = set()
    for page in reader.pages:
        for f in (page.get("/Resources", {}).get("/Font", {}) or {}).values():
            fonts.add(str(f.get_object().get("/BaseFont")))
    return f"{len(reader.pages)} páginas, {len(text)} caracteres de texto, fuentes: {', '.join(sorted(fonts))}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist", "Manual de usuario.pdf"))
    ap.add_argument("--images", help="guardar también las imágenes en esta carpeta")
    args = ap.parse_args()
    QApplication.instance() or QApplication([])
    try:
        print("Fuentes:", check_fonts())
    except ManualError as e:
        print("ERROR:", e, file=sys.stderr)
        return 1
    try:
        images = build_images()
        if args.images:
            os.makedirs(args.images, exist_ok=True)
            for name, img in images.items():
                if not img.save(os.path.join(args.images, name)):
                    raise ManualError(f"No se pudo guardar la imagen {name}")
        path = build_pdf(args.out, images)
        print("Manual generado:", path, os.path.getsize(path), "bytes")
        print("Comprobación:", verify_pdf(path))
    except ManualError as e:
        print("ERROR:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
