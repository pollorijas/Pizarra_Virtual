"""Comprueba que dos versiones del programa se comportan exactamente igual.

    python tools/comparar.py REF [--semillas 40] [--pasos 120] [--procesos 4]

Compara la carpeta de trabajo con la versión REF de git (etiqueta, rama o commit). Hace en las dos
las mismas acciones al azar (ratón, lápiz, dedos, teclas, botones y menús) y, después de cada una,
compara el estado, el historial, el dibujo, la ventana de la pizarra y la barra; al final, también
el archivo guardado, las páginas exportadas y los ajustes. Sirve para reordenar el código sin
cambiar su funcionamiento: cualquier diferencia es un error (o un cambio que hay que explicar).

El reloj, el azar y los identificadores son fijos: dos ejecuciones de la misma versión son idénticas
(se puede comprobar con ``REF`` = HEAD y la carpeta sin cambios).

Solo usa lo que se ve desde fuera (eventos, botones, menús y los nombres públicos de ``PUBLIC`` y
``ACTIONS``), para que siga sirviendo aunque se reparta el interior de las clases.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Estado que se compara después de cada acción
PUBLIC = ("visible", "drawing", "page_index", "dirty", "fill_shapes", "text_bold", "stamp_kind", "recognize_shapes",
          "spotlight", "spotlight_shape", "spotlight_radius", "highlight", "show_keys", "note_color", "curtain_side",
          "curtain_active", "touch_mode", "basic_toolbar", "zoom_active", "crop_active", "background", "pattern",
          "has_selection", "any_instrument", "timer_visible", "sheet_visible", "shutting_down")


# =========================================================================== dentro de cada versión


def _run(tree: str, seeds: list[int], steps: int, out: str) -> None:
    """Hace las acciones con el programa de ``tree`` y escribe una línea JSON por paso."""
    sys.path.insert(0, tree)
    home = tempfile.mkdtemp(prefix="comparar_")
    os.environ.update(QT_QPA_PLATFORM="offscreen", HOME=home, USERPROFILE=home, LOCALAPPDATA=home, XDG_CONFIG_HOME=home)

    # Reloj, identificadores y azar fijos (antes de cargar el programa)
    import uuid
    clock = [1000.0]
    time.monotonic = lambda: clock[0]
    count = [0]

    def fake_uuid():
        count[0] += 1
        return uuid.UUID(int=count[0])

    uuid.uuid4 = fake_uuid

    import logging

    from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSettings, Qt, QTimer
    from PySide6.QtGui import (
        QColor, QCursor, QEventPoint, QImage, QInputDevice, QKeyEvent, QMouseEvent, QPainter, QPointingDevice, QTabletEvent,
        QTouchEvent, QWheelEvent,
    )
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication, QColorDialog, QComboBox, QDialog, QFileDialog, QInputDialog, QMessageBox, QToolButton,
    )

    app = QApplication([])
    import pizarra_virtual.app as app_mod
    from pizarra_virtual import capture, winutil
    from pizarra_virtual.tools import Tool

    if not os.path.abspath(app_mod.__file__).startswith(os.path.abspath(tree)):
        raise SystemExit(f"Se cargó otra copia del programa: {app_mod.__file__}")

    def everywhere(name: str, value) -> None:
        """Cambia una constante en el módulo que la tenga (puede mudarse de archivo)."""
        found = [m for k, m in list(sys.modules.items()) if k.startswith("pizarra_virtual") and hasattr(m, name)]
        if not found:
            raise SystemExit(f"Ya no existe {name}: hay que actualizar tools/comparar.py")
        for m in found:
            setattr(m, name, value)

    # Sin esperas reales: la captura es inmediata y nada parpadea por su cuenta
    everywhere("CAPTURE_DELAY_MS", 0)
    everywhere("CARET_BLINK_MS", 10 ** 8)
    everywhere("_ZOOM_HINT_MS", 10 ** 8)
    events: list = []  # avisos, cuadros y errores del paso actual

    def digest(data) -> str:
        return hashlib.sha1(data if isinstance(data, bytes) else str(data).encode()).hexdigest()[:16]

    def pixels(img: QImage) -> str:
        if img.isNull():
            return "nula"
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        return f"{img.width()}x{img.height()} {digest(bytes(img.constBits()))}"

    class Log(logging.Handler):
        def emit(self, rec):
            if rec.msg == "%s: %s" and rec.args:
                events.append(f"aviso {rec.args[0]}")
            elif rec.levelno >= logging.ERROR:
                events.append(f"error {rec.msg} {rec.exc_info[1] if rec.exc_info else ''}")

    logging.getLogger().addHandler(Log())
    logging.getLogger().setLevel(logging.INFO)
    sys.excepthook = lambda t, e, _tb: events.append(f"EXCEPCION {t.__name__}: {e}")

    def note(what, result):
        def fake(*a, **_k):
            title = next((x for x in a if isinstance(x, str)), "")
            events.append(f"{what} {title}")
            return result() if callable(result) else result
        return fake

    # Cuadros de diálogo: responden solos
    saved = os.path.join(home, "guardada.pizarra")
    QMessageBox.question = note("pregunta", QMessageBox.StandardButton.Yes)
    QMessageBox.warning = note("cuadro", QMessageBox.StandardButton.Ok)
    QMessageBox.exec = lambda self: (events.append(f"cuadro {self.text()}"), QMessageBox.StandardButton.Discard)[1]
    QDialog.exec = lambda self: (events.append(f"cuadro {self.windowTitle()}"), 0)[1]
    QFileDialog.getSaveFileName = lambda _p, title, path, _f: (
        events.append(f"guardar {title} {os.path.basename(path)}"),
        (saved if path.endswith(".pizarra") or "esi" in title else os.path.join(home, "salida.pdf"), ""))[1]
    QFileDialog.getOpenFileName = note("abrir", lambda: (saved if os.path.exists(saved) else "", ""))
    QColorDialog.getColor = note("color", lambda: QColor("#336699"))
    QInputDialog.getInt = note("numero", (3, True))
    winutil.open_file = note("abre archivo", None)
    winutil.open_folder = note("abre carpeta", None)
    winutil.has_touch_screen = lambda: False

    def screen_image(screen):
        g = screen.geometry()
        img = QImage(g.width(), g.height(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("#dde3ea"))
        p = QPainter(img)
        for i in range(0, g.width(), 50):
            p.fillRect(i, i // 2, 30, 30, QColor(i % 255, 90, 160))
        p.end()
        return img

    capture.grab_screen = screen_image

    def save_capture(img, *_a):
        events.append(f"captura {pixels(img)}")
        return os.path.join(home, "captura.png")

    capture.save_capture = save_capture

    screen = app.primaryScreen()
    full = screen.geometry()
    room = [full.height()]
    type(screen).availableGeometry = lambda _s: QRect(full.left(), full.top(), full.width(), room[0])
    pen = QPointingDevice("lápiz", 901, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                          QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    rubber = QPointingDevice("goma", 902, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Eraser,
                             QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)
    finger = QTest.createTouchDevice(QInputDevice.DeviceType.TouchScreen)
    L, R, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
    MODS = [Qt.KeyboardModifier.NoModifier] * 4 + [Qt.KeyboardModifier.ShiftModifier]
    KEYS = [k for k in ("1234567890TLPDEQJWUKSAOHBRCFVMNIYGZX+-" + "abcñ")] + [
        Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_Left,
        Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Tab,
        Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_F1]
    CTRL_KEYS = [Qt.Key.Key_Z, Qt.Key.Key_Y, Qt.Key.Key_A, Qt.Key.Key_D, Qt.Key.Key_V, Qt.Key.Key_S, Qt.Key.Key_O,
                 Qt.Key.Key_N, Qt.Key.Key_P, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Return]

    with open(out, "w", encoding="utf-8") as fh:
        for seed in seeds:
            r = random.Random(seed)
            random.seed(seed)
            count[0] = seed * 100_000
            clock[0] = 1000.0
            room[0] = full.height()
            if os.path.exists(saved):
                os.remove(saved)
            events.clear()
            app.clipboard().clear()
            settings = QSettings(os.path.join(home, f"ajustes{seed}.ini"), QSettings.Format.IniFormat)
            settings.setValue("basic_toolbar", "true" if seed % 2 else "false")
            QCursor.setPos(QPoint(400, 300))
            ctrl = app_mod.Controller(app, settings=settings, enable_hotkeys=False, enable_tray=False)
            buttons_down = [(False, False)]
            keys_down: list = [set()]
            contact = [0.0]
            ctrl.button_state = lambda: buttons_down[0]
            ctrl.key_state = lambda: keys_down[0]
            ctrl.touch_contact_size = lambda: contact[0]
            ctrl.start()
            ov = next(iter(ctrl.overlays.values()))

            def settle() -> None:
                for _ in range(4):
                    app.processEvents()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                for t in ctrl.findChildren(QTimer):  # un paso de los efectos animados
                    if t.isActive() and t.interval() <= 20:
                        t.timeout.emit()
                app.processEvents()

            def tick(ms: float) -> int:
                clock[0] += ms / 1000.0
                return int(clock[0] * 1000)

            def point() -> QPointF:
                return QPointF(r.randrange(20, 780), r.randrange(20, 780))

            def path(n: int) -> list[QPointF]:
                p = point()
                pts = [p]
                for _ in range(n):
                    p = QPointF(max(0, min(799, p.x() + r.randint(-60, 60))), max(0, min(799, p.y() + r.randint(-60, 60))))
                    pts.append(p)
                return pts

            def mouse(kind, pos, button, buttons, mods) -> None:
                QCursor.setPos(ov.mapToGlobal(pos.toPoint()))
                ev = QMouseEvent(kind, pos, QPointF(ov.mapToGlobal(pos)), button, buttons, mods)
                ev.setTimestamp(tick(12))
                app.sendEvent(ov, ev)

            def drag(button=L, lost=False) -> None:
                mods = r.choice(MODS)
                pts = path(r.choice((0, 1, 4, 9)))
                mouse(QEvent.Type.MouseButtonPress, pts[0], button, button, mods)
                for q in pts[1:]:
                    mouse(QEvent.Type.MouseMove, q, NONE, button, mods)
                if lost:  # el «soltar» nunca llega
                    mouse(QEvent.Type.MouseMove, pts[-1], NONE, NONE, mods)
                else:
                    mouse(QEvent.Type.MouseButtonRelease, pts[-1], button, NONE, mods)

            def drag_selection() -> None:
                """Arrastra lo seleccionado (su centro o la esquina de tamaño)."""
                if not ov.selection:
                    return drag()
                box = ov.items_rect(ov.selected_items())
                a = QPointF(box.bottomRight()) if r.random() < 0.5 else QPointF(box.center())
                mods = r.choice(MODS)
                mouse(QEvent.Type.MouseButtonPress, a, L, L, mods)
                b = a
                for _ in range(3):
                    b = QPointF(b.x() + r.randint(-40, 60), b.y() + r.randint(-40, 60))
                    mouse(QEvent.Type.MouseMove, b, NONE, L, mods)
                if r.random() < 0.2:
                    mouse(QEvent.Type.MouseButtonPress, b, R, L | R, mods)  # se cancela
                snapshot("(a medio mover)")
                mouse(QEvent.Type.MouseButtonRelease, b, L, NONE, mods)

            # ---- recorridos dirigidos: lo que el azar solo casi nunca alcanza

            def clean() -> None:
                """Pizarra a la vista, dibujando y sin cortina ni recorte (el zoom, a veces, se queda)."""
                if ctrl.crop_active or (ctrl.zoom_active and r.random() < 0.7):
                    ctrl.escape()
                if ctrl.curtain_active:
                    ctrl.toggle_curtain()
                ctrl.set_drawing(True)
                settle()

            def gesture(pts, end=None) -> None:
                """El mismo recorrido con ratón, lápiz o dedo, terminado de distintas formas."""
                device = r.choice(("raton", "lapiz", "dedo"))
                end = end or r.choice(("soltar", "soltar", "soltar", "cancelar", "cancelar", "ocultar", "deshacer"))
                mods = r.choice((MODS[0], Qt.KeyboardModifier.ShiftModifier))
                events.append(f"{device} {end}")
                if device == "raton":
                    mouse(QEvent.Type.MouseButtonPress, pts[0], L, L, mods)
                elif device == "lapiz":
                    tablet(QEvent.Type.TabletPress, pts[0], L, L, 0.4)
                else:
                    touch(QEvent.Type.TouchBegin, [(0, S.Pressed, pts[0])])
                for q in pts[1:]:
                    if device == "raton":
                        mouse(QEvent.Type.MouseMove, q, NONE, L, mods)
                    elif device == "lapiz":
                        tablet(QEvent.Type.TabletMove, q, NONE, L, r.random())
                    else:
                        touch(QEvent.Type.TouchUpdate, [(0, S.Updated, q)])
                snapshot("(a medias)")
                last = pts[-1]
                if end == "ocultar":
                    ctrl.toggle_visible()
                    ctrl.toggle_visible()
                elif end == "deshacer":
                    ctrl.undo()
                elif end == "cancelar" and device == "raton":
                    mouse(QEvent.Type.MouseButtonPress, last, R, L | R, mods)
                    mouse(QEvent.Type.MouseButtonRelease, last, R, L, mods)
                elif end == "cancelar" and device == "lapiz":
                    tablet(QEvent.Type.TabletPress, last, R, L | R, 0.4)
                    tablet(QEvent.Type.TabletRelease, last, R, NONE, 0.0)
                elif end == "cancelar" and device == "dedo":
                    touch(QEvent.Type.TouchCancel, [(0, S.Updated, last)])
                    snapshot("(cancelado)")
                    tick(600)
                    return
                if device == "raton":
                    mouse(QEvent.Type.MouseButtonRelease, last, L, NONE, mods)
                elif device == "lapiz":
                    tablet(QEvent.Type.TabletRelease, last, L, NONE, 0.0)
                else:
                    touch(QEvent.Type.TouchEnd, [(0, S.Released, last)])
                    tick(600)

            def second_finger(pos) -> None:
                """Un dedo empieza algo (a veces ya lo ha movido) y otro lo convierte en un gesto."""
                far = QPointF(40, 760)
                touch(QEvent.Type.TouchBegin, [(0, S.Pressed, pos)])
                if r.random() < 0.6:
                    pos = pos + QPointF(r.randint(-60, 60), r.randint(20, 60))
                    touch(QEvent.Type.TouchUpdate, [(0, S.Updated, pos)])
                snapshot("(un dedo)")
                touch(QEvent.Type.TouchUpdate, [(0, S.Stationary, pos), (1, S.Pressed, far)])
                snapshot("(dos dedos)")
                touch(QEvent.Type.TouchEnd, [(0, S.Released, pos), (1, S.Released, far)])
                tick(600)

            def walk(a: QPointF, n: int = 4) -> list[QPointF]:
                pts = [QPointF(a)]
                for _ in range(n):
                    pts.append(pts[-1] + QPointF(r.randint(-50, 60), r.randint(-50, 60)))
                return pts

            def use_instrument() -> None:
                clean()
                kind = r.choice(("ruler", "protractor", "compass"))
                if not ctrl.instrument_visible(kind):
                    ctrl.toggle_instrument(kind)
                inst = ov.instruments.get(kind)
                if inst is None:
                    return
                if r.random() < 0.4:  # un trazo que empieza junto al borde (lo guía)
                    ctrl.set_tool(r.choice((Tool.BRUSH, Tool.PEN, Tool.PENCIL)))
                    start = QPointF(r.randint(20, 200), -4)
                else:
                    start = r.choice([*inst.knobs(ctrl.touch_scale).values(), QPointF(60, 30)])
                a = inst.to_canvas(start)
                if r.random() < 0.3:
                    second_finger(a)
                else:
                    gesture(walk(a))

            def use_selection() -> None:
                clean()
                ctrl.set_tool(Tool.SELECT)
                if r.random() < 0.7:
                    ctrl.select_all()
                box = ov.items_rect(ov.selected_items()) if ov.selection else None
                if box is None or box.isEmpty():
                    gesture([point() for _ in range(5)])  # lazo
                    return
                a = box.bottomRight() if r.random() < 0.4 else box.center()
                if r.random() < 0.25:
                    second_finger(a)
                else:
                    gesture(walk(a, 3))
                r.choice((ctrl.delete_selection, ctrl.duplicate_selection, ctrl.undo, lambda: None, lambda: None))()

            def use_tool() -> None:
                clean()
                ctrl.set_tool(r.choice((Tool.PEN, Tool.PEN, Tool.BRUSH, Tool.PENCIL, Tool.HIGHLIGHTER, Tool.ERASER,
                                        Tool.LASER, Tool.COVER, Tool.STAMP, Tool.TEXT, *list(Tool))))
                gesture(path(6))

            def stamp_and_gesture() -> None:
                clean()
                if r.random() < 0.6:
                    ctrl.undo()  # queda algo para rehacer: el gesto no lo debe perder
                ctrl.set_tool(r.choice((Tool.STAMP, Tool.STAMP, Tool.ERASER, Tool.BRUSH, Tool.TEXT)))
                second_finger(point())
                ctrl.redo()

            def modes() -> None:
                clean()
                ctrl.set_drawing(r.random() < 0.5)
                for go in r.sample((ctrl.toggle_visible, ctrl.toggle_zoom, ctrl.start_crop, ctrl.toggle_drawing), 2):
                    go()
                    settle()
                    snapshot("(modo)")
                    r.choice((go, ctrl.escape, ctrl.toggle_visible))()
                    settle()
                    snapshot("(vuelta)")

            def crop_curtain_zoom() -> None:
                clean()
                what = r.choice(("recorte", "cortina", "zoom"))
                if what == "recorte":
                    ctrl.start_crop(r.random() < 0.5, r.random() < 0.5)
                elif what == "cortina":
                    ctrl.show_curtain(r.choice(("top", "bottom", "left", "right")))
                    ov.set_curtain(r.randint(0, 600))
                elif not ctrl.zoom_active:
                    ctrl.start_zoom()
                settle()
                if what == "zoom" and r.random() < 0.6:
                    drag(R)  # mueve la vista
                    fingers()
                gesture(path(4))

            def cancel_with_right() -> None:
                pts = path(3)
                mouse(QEvent.Type.MouseButtonPress, pts[0], L, L, MODS[0])
                mouse(QEvent.Type.MouseMove, pts[1], NONE, L, MODS[0])
                mouse(QEvent.Type.MouseButtonPress, pts[1], R, L | R, MODS[0])
                mouse(QEvent.Type.MouseButtonRelease, pts[1], R, L, MODS[0])
                mouse(QEvent.Type.MouseMove, pts[2], NONE, L, MODS[0])
                mouse(QEvent.Type.MouseButtonRelease, pts[3], L, NONE, MODS[0])

            def tablet(kind, pos, button, buttons, pressure, dev=pen) -> None:
                ev = QTabletEvent(kind, dev, pos, QPointF(ov.mapToGlobal(pos)), pressure, 0, 0, 0, 0, 0, MODS[0],
                                  button, buttons)
                ev.setTimestamp(tick(8))
                app.sendEvent(ov, ev)

            def pen_stroke() -> None:
                dev = rubber if r.random() < 0.2 else pen
                btn = R if r.random() < 0.2 else L
                pts = path(r.choice((0, 3, 8)))
                tablet(QEvent.Type.TabletPress, pts[0], btn, btn, 0.5, dev)
                for q in pts[1:]:
                    tablet(QEvent.Type.TabletMove, q, NONE, btn, r.random(), dev)
                if r.random() < 0.1:
                    ctrl.toggle_visible()  # se oculta con el lápiz apoyado
                tablet(QEvent.Type.TabletRelease, pts[-1], btn, NONE, 0.0, dev)

            S = QEventPoint.State

            def touch(kind, points) -> None:
                pts = [QEventPoint(i, st, pos, QPointF(ov.mapToGlobal(pos))) for i, st, pos in points]
                ev = QTouchEvent(kind, finger, MODS[0], pts)
                ev.setTimestamp(tick(10))
                ov.event(ev)

            def one_finger() -> None:
                contact[0] = r.choice((0.0, 0.0, 0.0, 90.0))  # a veces, la palma
                pts = path(r.choice((0, 2, 6)))
                touch(QEvent.Type.TouchBegin, [(0, S.Pressed, pts[0])])
                for q in pts[1:]:
                    touch(QEvent.Type.TouchUpdate, [(0, S.Updated, q)])
                if r.random() < 0.1:
                    touch(QEvent.Type.TouchCancel, [(0, S.Updated, pts[-1])])
                else:
                    touch(QEvent.Type.TouchEnd, [(0, S.Released, pts[-1])])
                contact[0] = 0.0
                tick(r.choice((0, 600)))

            def fingers() -> None:
                n = r.choice((2, 2, 3))
                a = [point() for _ in range(n)]
                if r.random() < 0.5:
                    touch(QEvent.Type.TouchBegin, [(0, S.Pressed, a[0])])
                    touch(QEvent.Type.TouchUpdate, [(0, S.Stationary, a[0])] + [
                        (i, S.Pressed, a[i]) for i in range(1, n)])
                else:
                    touch(QEvent.Type.TouchBegin, [(i, S.Pressed, a[i]) for i in range(n)])
                if r.random() < 0.5:  # pellizco
                    for k in (12, 25, 40):
                        touch(QEvent.Type.TouchUpdate, [(i, S.Updated, a[i] + QPointF(k * (i or -1), k)) for i in range(n)])
                touch(QEvent.Type.TouchEnd, [(i, S.Released, a[i]) for i in range(n)])
                tick(600)

            def wheel() -> None:
                pos = point()
                QCursor.setPos(ov.mapToGlobal(pos.toPoint()))
                mods = r.choice((MODS[0], MODS[0], Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier,
                                 Qt.KeyboardModifier.ControlModifier))
                ev = QWheelEvent(pos, QPointF(ov.mapToGlobal(pos)), QPoint(), QPoint(0, r.choice((120, -120, 40, -240))),
                                 NONE, mods, Qt.ScrollPhase.NoScrollPhase, False)
                app.sendEvent(ov, ev)

            def key() -> None:
                tb = ctrl.toolbar
                if r.random() < 0.25:
                    k = r.choice(CTRL_KEYS)
                    events.append(f"tecla Ctrl+{k.name}")
                    QTest.keyClick(tb, k, Qt.KeyboardModifier.ControlModifier)
                    return
                k = r.choice(KEYS)
                events.append(f"tecla {k if isinstance(k, str) else k.name}")
                if k == "ñ":  # (QTest solo sabe teclear ASCII)
                    app.sendEvent(tb, QKeyEvent(QEvent.Type.KeyPress, 0, MODS[0], k))
                elif isinstance(k, str) and ctrl.text_editor is not None:
                    QTest.keyClicks(tb, k)
                elif isinstance(k, str):
                    QTest.keyClick(tb, k, r.choice(MODS))
                else:
                    QTest.keyClick(tb, k)

            def write() -> None:
                ctrl.set_tool(r.choice((Tool.TEXT, Tool.NOTE)))
                pos = point()
                mouse(QEvent.Type.MouseButtonPress, pos, L, L, MODS[0])
                mouse(QEvent.Type.MouseButtonRelease, pos, L, NONE, MODS[0])
                QTest.keyClicks(ctrl.toolbar, r.choice(("Hola", "2+2=4", "a b c", "   ")))
                if r.random() < 0.5:
                    QTest.keyClick(ctrl.toolbar, Qt.Key.Key_Return)
                    QTest.keyClicks(ctrl.toolbar, "otra")

            def edit_text() -> None:
                """Clic en algo escrito: lo abre para editarlo."""
                ctrl.set_tool(Tool.TEXT)
                texts = [i for i in ctrl.items_for(ov.key) if hasattr(i, "text")]
                pos = QPointF(texts[-1].x + 6, texts[-1].y + texts[-1].size * 0.6) if texts else point()
                mouse(QEvent.Type.MouseButtonPress, pos, L, L, MODS[0])
                mouse(QEvent.Type.MouseButtonRelease, pos, L, NONE, MODS[0])
                QTest.keyClicks(ctrl.toolbar, "xy")

            def tool_buttons() -> list:
                tb = ctrl.toolbar
                skip = {tb.quit_btn}
                return [b for b in tb.findChildren(QToolButton) if b not in skip and b.objectName() != "qt_menubar_ext_button"]

            def button() -> None:
                b = r.choice([b for b in tool_buttons() if b.isEnabled() and b.menu() is None])
                events.append(f"boton {b.toolTip()[:30]}")
                b.click()

            def menu() -> None:
                owners = [b for b in tool_buttons() if b.menu() is not None and b.isEnabled()]
                m = r.choice(owners).menu()
                for _ in range(3):
                    m.aboutToShow.emit()
                    acts = [a for a in m.actions() if a.isEnabled() and not a.isSeparator()]
                    events.append("menu " + "|".join(a.text() + ("*" if a.isChecked() else "") for a in m.actions()))
                    if not acts:
                        return
                    a = r.choice(acts)
                    if a.menu() is None:
                        events.append(f"elige {a.text()}")
                        a.trigger()
                        return
                    m = a.menu()

            def combo_or_slider() -> None:
                tb = ctrl.toolbar
                if r.random() < 0.5:
                    c = r.choice([x for x in tb.findChildren(QComboBox)])
                    c.setCurrentIndex(r.randrange(c.count()))
                else:
                    s = r.choice((tb.size_slider, tb.opacity_slider))
                    s.setValue(r.randint(s.minimum(), s.maximum()))

            def small_screen() -> None:
                room[0] = r.choice((420, 520, 728, full.height()))
                screen.availableGeometryChanged.emit(screen.availableGeometry())

            def clip() -> None:
                if r.random() < 0.5:
                    app.clipboard().setText(r.choice(("pegado", "dos\nlíneas")))
                else:
                    img = QImage(60, 40, QImage.Format.Format_ARGB32)
                    img.fill(QColor("orange"))
                    app.clipboard().setImage(img)
                ctrl.paste()

            def hover() -> None:
                pos = point().toPoint()
                QCursor.setPos(ov.mapToGlobal(pos))
                buttons_down[0] = (r.random() < 0.3, False)
                keys_down[0] = r.choice((set(), {0x11}, {0x11, 0x43}))
                settle()

            def capture_race() -> None:
                """Algo cambia mientras la captura, el zoom o el recorte esperan."""
                r.choice((ctrl.capture, ctrl.start_zoom, ctrl.start_crop))()
                r.choice((ctrl.toggle_visible, ctrl.toggle_drawing, ctrl.undo, ctrl.toggle_spotlight))()

            def autosave() -> None:
                ctrl.autosaver.save()
                ctrl.autosaver.wait()

            ACTIONS = [
                (14, use_tool), (12, use_instrument), (14, use_selection), (8, stamp_and_gesture), (8, modes),
                (10, crop_curtain_zoom), (6, drag), (3, lambda: drag(R)), (2, lambda: drag(lost=True)), (3, cancel_with_right),
                (6, drag_selection), (7, pen_stroke), (6, one_finger), (4, fingers), (4, wheel), (14, key), (5, write),
                (3, edit_text), (8, button), (9, menu), (4, combo_or_slider), (2, small_screen), (3, clip), (4, hover),
                (2, capture_race), (1, autosave), (8, lambda: ctrl.set_tool(r.choice(list(Tool)))),
                (3, ctrl.undo), (2, ctrl.redo), (2, ctrl.toggle_zoom), (1, lambda: ctrl.start_crop(True, True)),
                (1, lambda: ctrl.start_crop(r.random() < 0.5)), (1, lambda: ctrl.capture(r.random() < 0.5)),
                (2, ctrl.toggle_curtain), (1, ctrl.toggle_visible), (2, lambda: ctrl.set_drawing(True)),
                (3, lambda: tick(r.choice((100, 500, 1700)))), (1, lambda: ctrl.toggle_instrument(
                    r.choice(("ruler", "protractor", "compass")))), (1, ctrl.escape),
            ]
            names = [getattr(f, "__name__", "?") for _w, f in ACTIONS]
            bag = [i for i, (w, _f) in enumerate(ACTIONS) for _ in range(w)]
            step = [0]

            def snapshot(action: str) -> None:
                tb = ctrl.toolbar
                state = {k: str(getattr(ctrl, k)) for k in PUBLIC}
                state.update(
                    tool=ctrl.tool.value, brush=ctrl.brush_type.value, color=ctrl.color.name(),
                    sizes=digest({t.value: v for t, v in ctrl.sizes.items()}),
                    opacities=digest({t.value: v for t, v in ctrl.opacities.items()}),
                    pages=[f"{p.background}/{p.pattern}/{len(p.history)}/{len(p.redo)}/{digest(repr(p.history))}"
                           for p in ctrl.pages],
                    ultimo=repr(ctrl.history[-1])[:160] if ctrl.history else "",
                    archivo=ctrl.file_state(), captura=bool(ctrl.last_capture), editando=ctrl.text_editor is not None,
                    seleccion=len(ov.selection), cursor=ov.cursor().shape().name, ventana=ov.isVisible(),
                    lienzo=pixels(ov.canvas), pantalla=pixels(ov.grab().toImage()),
                    barra=pixels(tb.grab().toImage()), barra_pos=tb.pos().toTuple(), barra_ve=tb.isVisible(),
                    marcados=[b.toolTip()[:18] for b in tb.findChildren(QToolButton) if b.isChecked()],
                    eventos=list(events))
                events.clear()
                line = json.dumps({"semilla": seed, "paso": step[0], "accion": action, **state}, ensure_ascii=False)
                fh.write(line.replace(home, "CARPETA") + "\n")
                if os.environ.get("COMPARAR_BARRA") == f"{seed}/{step[0]}":
                    tb.grab().save(out + ".png")

            settle()
            snapshot("inicio")
            for i in range(1, steps + 1):
                step[0] = i
                which = r.choice(bag)
                try:
                    ACTIONS[which][1]()
                except Exception as exc:  # una excepción también debe ser igual en las dos versiones
                    events.append(f"EXCEPCION {type(exc).__name__}: {exc}")
                if r.random() < 0.8:  # a veces la acción siguiente llega antes de que termine esta
                    settle()
                snapshot(names[which])
            # Final: archivo, páginas exportadas y ajustes
            step[0] += 1
            settle()
            ctrl.escape()
            settle()
            events.extend(f"pagina {pixels(img)}" for img in ctrl.page_images())
            ctrl.save_session(os.path.join(home, "final"))
            import gzip
            with gzip.open(os.path.join(home, "final.pizarra"), "rb") as gz:
                events.append(f"archivo {digest(gz.read())}")
            ctrl.new_session()
            ctrl.open_session(os.path.join(home, "final.pizarra"))
            settle()
            snapshot("guardar y abrir")
            step[0] += 1
            app_quit = ctrl.app.quit
            type(app).quit = staticmethod(lambda: events.append("fin"))
            ctrl.quit()
            type(app).quit = staticmethod(app_quit)
            events.extend(f"{k}={settings.value(k)}" for k in sorted(settings.allKeys()))
            fh.write(json.dumps({"semilla": seed, "paso": step[0], "accion": "salir", "eventos": list(events)},
                                ensure_ascii=False).replace(home, "CARPETA") + "\n")
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    sys.stdout.flush()
    os._exit(0)


# =========================================================================== comparación


def _both(base: str, seeds: list[int], args, out: str, prefix: str) -> tuple[int, dict[int, str], int, bool]:
    """Ejecuta las semillas en las dos versiones, en paralelo, y las compara."""
    groups = max(1, args.procesos // 2)
    chunks = [c for c in (seeds[i::groups] for i in range(groups)) if c]
    jobs = []
    for i, chunk in enumerate(chunks):
        for side, tree in (("antes", base), ("ahora", ROOT)):
            path = os.path.join(out, f"{prefix}{side}{i}.jsonl")
            # (cada una desde su carpeta y con el mismo guion: el de esta versión)
            jobs.append((path, subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), "--pasos", str(args.pasos), "--run", tree,
                 ",".join(map(str, chunk)), path], cwd=tree, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)))
    failed = False
    for path, job in jobs:
        err = job.communicate()[1].decode(errors="replace")
        if job.returncode:
            failed = True
            print(f"{os.path.basename(path)} terminó con código {job.returncode}:\n{err[-1500:]}")
    same, diffs, failures = 0, {}, 0
    for i in range(len(chunks)):
        s, d, f = _compare(os.path.join(out, f"{prefix}antes{i}.jsonl"), os.path.join(out, f"{prefix}ahora{i}.jsonl"))
        same, failures = same + s, failures + f
        diffs.update(d)
    return same, diffs, failures, failed


def _compare(a: str, b: str) -> tuple[int, dict[int, str], int]:
    """Compara dos registros. Devuelve (pasos iguales, primera diferencia por semilla, excepciones)."""
    before, now = _by_seed(a), _by_seed(b)
    same, diffs = 0, {}
    failures = sum("EXCEPCION" in x for lines in before.values() for x in lines)
    for seed in sorted({*before, *now}):
        la, lb = before.get(seed, []), now.get(seed, [])
        first = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
        same += first
        if first == len(la) == len(lb):
            continue
        if first in (len(la), len(lb)):
            diffs[seed] = f"semilla {seed}: una versión hizo {len(la)} pasos y la otra {len(lb)}"
            continue
        # (solo la primera diferencia de cada semilla: lo demás es consecuencia)
        dx, dy = json.loads(la[first]), json.loads(lb[first])
        what = [f"    {k}: {_short(dx.get(k), dy.get(k))}" for k in {**dx, **dy} if dx.get(k) != dy.get(k)]
        diffs[seed] = (f"semilla {seed}, paso {dx['paso']}, acción «{dx['accion']}»:\n" + "\n".join(what))
    return same, diffs, failures


def _by_seed(path: str) -> dict[int, list[str]]:
    seeds: dict[int, list[str]] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                seeds.setdefault(json.loads(line)["semilla"], []).append(line)
    return seeds


def _short(a, b) -> str:
    """Las dos versiones de un dato; de una lista, solo lo que cambia."""
    if isinstance(a, list) and isinstance(b, list):
        a, b = [x for x in a if x not in b], [x for x in b if x not in a]
    return f"{str(a)[:300]}\n      -> {str(b)[:300]}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref", nargs="?", help="versión de git con la que se compara")
    ap.add_argument("--semillas", type=int, default=40)
    ap.add_argument("--desde", type=int, default=0, help="primera semilla")
    ap.add_argument("--pasos", type=int, default=80)
    ap.add_argument("--procesos", type=int, default=max(1, os.cpu_count() or 1))
    ap.add_argument("--guardar", help="carpeta donde dejar los registros (para revisarlos)")
    ap.add_argument("--run", nargs=3, metavar=("CARPETA", "SEMILLAS", "SALIDA"), help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.run:
        _run(args.run[0], [int(s) for s in args.run[1].split(",")], args.pasos, args.run[2])
    if not args.ref:
        ap.error("falta la versión con la que comparar")
    with tempfile.TemporaryDirectory(prefix="comparar_") as tmp:
        base = os.path.join(tmp, "base")
        subprocess.run(["git", "worktree", "add", "-q", "--detach", base, args.ref], cwd=ROOT, check=True)
        try:
            out = args.guardar or tmp
            os.makedirs(out, exist_ok=True)
            seeds = list(range(args.desde, args.desde + args.semillas))
            same, diffs, failures, failed = _both(base, seeds, args, out, "")
            # Una diferencia de verdad se repite siempre. La que no se repite depende del momento
            # (la máquina iba lenta): se cuenta aparte, no se esconde.
            unstable = []
            if diffs:
                again = _both(base, sorted(diffs), args, out, "repetida_")
                failed = failed or again[3]
                if not again[3]:  # (si la repetición no terminó, no se descarta nada)
                    unstable = [s for s in diffs if s not in again[1]]
                    diffs = again[1]
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", base], cwd=ROOT, check=False)
    print("\n".join(list(diffs.values())[:8]))
    print(f"{same} pasos iguales, {len(diffs)} semillas distintas (de {len(seeds)}): {sorted(diffs)}\n"
          f"Inestables (la diferencia no se repitió): {unstable}\n"
          f"Pasos con una excepción en la versión de referencia: {failures}")
    return 1 if diffs or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
