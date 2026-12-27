"""Ayuda: cuadro con los atajos y manual de usuario en PDF."""
from __future__ import annotations

import html
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from . import __version__, capture, winutil
from .controller_part import ControllerPart

MANUAL_NAME = "Manual de usuario.pdf"


def manual_path() -> str | None:
    """El manual va junto al ejecutable (zip de la versión) o en dist/ al compilar."""
    here = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    for folder in (here, os.path.join(os.path.dirname(here), "dist")):
        path = os.path.join(folder, MANUAL_NAME)
        if os.path.isfile(path):
            return path
    return None


class Help(ControllerPart):
    def build_help_dialog(self) -> QDialog:
        """Ayuda con desplazamiento: siempre cabe en la pantalla (en un notebook de 1366x768 la
        tabla de atajos es más alta que la pantalla y el botón «Aceptar» quedaba fuera)."""
        dlg = QDialog(self.ctrl.toolbar)
        dlg.setWindowTitle("Pizarra Virtual — ayuda")
        layout = QVBoxLayout(dlg)
        view = QTextBrowser(dlg)
        view.setOpenExternalLinks(False)
        folder = os.path.join(capture.pictures_dir(), capture.CAPTURES_FOLDER_NAME)  # (sin crearla)
        view.setHtml(HELP_HTML.format(version=__version__, folder=html.escape(folder)))
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, dlg)
        buttons.accepted.connect(dlg.accept)
        layout.addWidget(buttons)
        screen = self.ctrl.toolbar.screen() or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        w = min(640, int(avail.width() * 0.9))
        view.document().setTextWidth(w - 50)
        h = min(int(view.document().size().height()) + 90, int(avail.height() * 0.85))
        dlg.resize(w, max(240, h))
        dlg.move(avail.center().x() - dlg.width() // 2, avail.center().y() - dlg.height() // 2)
        return dlg

    def show_help(self) -> None:
        dlg = self.build_help_dialog()
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # (no se acumula uno por cada F1)
        dlg.exec()

    def open_manual(self) -> None:
        path = manual_path()
        if path is None:
            self.ctrl._error("Manual de usuario",
                        f"No se encontró «{MANUAL_NAME}» junto al programa.\n"
                        "Está incluido en el archivo .zip de cada versión publicada.")
            return
        try:
            winutil.open_file(path)
        except Exception as exc:  # pragma: no cover
            self.ctrl._error("Manual de usuario", str(exc))


HELP_HTML = """
<h3>Pizarra Virtual {version}</h3>
<p>Dibuja encima de cualquier ventana. Pulsa <b>Ctrl+Alt+D</b> para alternar entre
<i>Dibujando</i> y <i>Ratón libre</i> (los clics llegan a las ventanas de debajo).
El <b>Manual de usuario</b> (PDF) explica todas las funciones.</p>
<table cellspacing="0" cellpadding="2">
<tr><td colspan="2"><b>Atajos globales</b> (desde cualquier aplicación)</td></tr>
<tr><td><b>Ctrl+Alt+D</b></td><td>Activar / desactivar el dibujo</td></tr>
<tr><td><b>Ctrl+Alt+H</b></td><td>Ocultar la pizarra / volver a como estaba</td></tr>
<tr><td><b>Ctrl+Alt+Z</b></td><td>Zoom de la zona bajo el cursor</td></tr>
<tr><td><b>Ctrl+Alt+F</b></td><td>Foco (oscurece todo menos el cursor)</td></tr>
<tr><td><b>Ctrl+Alt+M</b></td><td>Resaltar el cursor y los clics</td></tr>
<tr><td><b>Ctrl+Alt+K</b></td><td>Mostrar en pantalla los atajos que se pulsan</td></tr>
<tr><td><b>Ctrl+Alt+R</b></td><td>Recortar una zona de la pantalla</td></tr>
<tr><td><b>Ctrl+Alt+S</b> / <b>+Shift</b></td><td>Captura con / sin trazado</td></tr>
<tr><td colspan="2"><br><b>Herramientas</b> (en modo dibujo)</td></tr>
<tr><td><b>1</b> … <b>5</b></td><td>Pincel, Lápiz, Pluma, Destacador, Goma</td></tr>
<tr><td><b>6</b> … <b>0</b></td><td>Rectángulo, Elipse, Triángulo, Línea, Flecha</td></tr>
<tr><td><b>T</b> / <b>L</b></td><td>Texto / Puntero láser con tinta temporal</td></tr>
<tr><td><b>P</b> · <b>D</b> · <b>E</b> · <b>Q</b></td><td>Polígonos · Rombo · Estrella · Rectángulo redondeado</td></tr>
<tr><td><b>J</b> · <b>W</b> · <b>U</b> · <b>K</b></td><td>Ejes · Flecha doble · Flecha curva · Llave</td></tr>
<tr><td><b>S</b></td><td>Sellos (otra vez S: siguiente sello) · Plantillas: botón de la barra</td></tr>
<tr><td><b>A</b> · <b>G</b> · <b>Ctrl+V</b></td><td>Seleccionar y mover · Formas perfectas · Pegar imagen o texto</td></tr>
<tr><td><b>O</b> · <b>H</b> · <b>X</b></td><td>Nota adhesiva · Tapar zona (clic: descubrir) · Recortar zona</td></tr>
<tr><td><b>I</b> · <b>Y</b> · <b>Mayús+C</b></td><td>Regla · Transportador · Compás (otra vez: quitarlo)</td></tr>
<tr><td><b>Ctrl+A</b> · <b>Ctrl+D</b> · <b>Supr</b></td><td>Seleccionar todo · Duplicar · Eliminar lo seleccionado</td></tr>
<tr><td><b>B</b> · <b>R</b> · <b>C</b></td><td>Tipo de pincel · Relleno de figuras · Color</td></tr>
<tr><td><b>+ / -</b> o rueda</td><td>Grosor (tamaño de letra con Texto)</td></tr>
<tr><td><b>Mayús + rueda</b></td><td>Opacidad</td></tr>
<tr><td><b>Ctrl+Z / Ctrl+Y</b> · <b>Supr</b></td><td>Deshacer / rehacer · Borrar la página</td></tr>
<tr><td colspan="2"><br><b>Presentación</b></td></tr>
<tr><td><b>F</b> · <b>V</b> · <b>M</b></td><td>Foco · Cortina · Resaltar cursor y clics</td></tr>
<tr><td><b>Mayús+V</b> · <b>flechas</b></td><td>Cortina desde otro lado · Mover el borde de la cortina</td></tr>
<tr><td><b>Alt + rueda</b></td><td>Tamaño del foco</td></tr>
<tr><td><b>Mayús+F</b></td><td>Foco en círculo o en rectángulo</td></tr>
<tr><td><b>Z</b> · <b>Esc</b></td><td>Zoom · Salir del zoom o pasar a «Ratón libre»</td></tr>
<tr><td colspan="2"><br><b>Páginas y archivos</b></td></tr>
<tr><td><b>AvPág / RePág</b> · <b>N</b></td><td>Página siguiente / anterior · Página nueva</td></tr>
<tr><td><b>Ctrl+S</b> · <b>Ctrl+O</b> · <b>Ctrl+N</b> · <b>Ctrl+P</b></td><td>Guardar · Abrir · Nueva sesión · Exportar a PDF</td></tr>
<tr><td colspan="2"><br><b>Escribiendo texto</b>: Intro = nueva línea · Esc o clic fuera = terminar ·
Ctrl+V = pegar · flechas, Inicio y Fin = mover el cursor<br>
<b>Pantalla táctil</b>: un dedo dibuja · toque con dos dedos = deshacer · con tres = rehacer ·
con zoom, pellizcar acerca y aleja<br>
<b>Clic sobre un texto ya escrito</b> = editarlo (arrástralo para moverlo)<br>
<b>Barra básica</b> (lo más usado; lo demás en el botón ⋯) o <b>avanzada</b> (todo): botón
«Más opciones» o el de los deslizadores<br>
<b>Regla y transportador</b>: arrástralos para moverlos; el botón azul los gira (rueda: 1°).
Un trazo que empieza junto a su borde sale recto (o sigue el arco) ·
<b>Compás</b>: arrastra la pata amarilla para abrirlo y gira la punta del lápiz para dibujar</td></tr>
</table>
<p>Las capturas se guardan en:<br><code>{folder}</code></p>
"""
