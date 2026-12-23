"""Páginas de la pizarra, guardado/apertura de sesiones (.pizarra) y exportación a PDF."""
from __future__ import annotations

import base64
import gzip
import json
import math
import os
import zlib
from dataclasses import dataclass, field, replace

from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter

from . import __version__, render
from .items import (
    ClearItem, CoverItem, DeleteItem, DuplicateItem, GroupItem, ImageItem, NoteItem, ShapeItem, StampItem,
    StrokeItem, TextEditItem, TextItem, TransformItem, is_eraser_item, resolve_items,
)
from .tools import BACKGROUNDS, FREEHAND_TOOLS, PATTERNS, SHAPE_TOOLS, STAMPS, BrushType, Tool

FILE_EXTENSION = ".pizarra"
FORMAT_VERSION = 1
MAX_SESSION_BYTES = 512 * 1024 * 1024  # una sesión descomprimida más grande es un archivo dañado
MAX_ITEM_SIZE = 5000.0                 # grosor, letra o diámetro máximo (px) al abrir una sesión


@dataclass
class Page:
    """Una página: su historial (con la pantalla de cada elemento), rehacer, fondo y pauta."""

    history: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    background: str = "transparent"
    pattern: str = "none"

    def has_content(self) -> bool:
        """¿Se ve algo? (lo quitado con «Borrar todo» o eliminado no cuenta)"""
        return any(not isinstance(item, ClearItem) and not is_eraser_item(item)
                   for item in _visible(self.history))

    def items_for(self, key: str, exclude_uid: str | None = None) -> list:
        """Lo que se dibuja en la pantalla ``key`` (con las ediciones de texto aplicadas)."""
        return resolve_items([item for k, item in self.history if k is None or k == key], exclude_uid,
                             bounds=render.item_rect)


def _visible(history) -> list:
    """Elementos que quedan a la vista, de todas las pantallas."""
    out = []
    for key in {k for k, _ in history if k is not None} or {None}:
        out.extend(resolve_items([item for k, item in history if k is None or k == key]))
    return out


def trimmed(history: list) -> list:
    """Historial sin lo que ya no se ve: lo anterior a «Borrar todo» y los elementos eliminados.

    Es lo que se guarda en el archivo: quien reciba la clase no debe encontrar lo que se borró, y el
    archivo no crece sin fin. Lo que se ve queda igual. (La tinta quitada con la goma sigue estando,
    tapada por ella: la goma es un trazo que se dibuja encima.)
    """
    start = max((i + 1 for i, (k, item) in enumerate(history) if k is None and isinstance(item, ClearItem)),
                default=0)
    history = history[start:]
    needed = {getattr(item, "uid", None) for item in _visible(history)}
    # Una copia necesita su original aunque este se haya eliminado después
    for _, item in reversed(history):
        if isinstance(item, DuplicateItem):
            needed.update(u for u, new in zip(item.uids, item.new_uids) if new in needed)

    def keep(item):
        if isinstance(item, GroupItem):
            items = [i for i in map(keep, item.items) if i is not None]
            return replace(item, items=items) if items else None
        if isinstance(item, DuplicateItem):
            pairs = [(u, new) for u, new in zip(item.uids, item.new_uids) if new in needed]
            return replace(item, uids=[u for u, _ in pairs], new_uids=[n for _, n in pairs]) if pairs else None
        if isinstance(item, (TransformItem, DeleteItem)):
            uids = [u for u in item.uids if u in needed]
            return replace(item, uids=uids) if uids else None
        if isinstance(item, ClearItem) or is_eraser_item(item) or getattr(item, "uid", None) in needed:
            return item
        return None

    return [(k, kept) for k, kept in ((k, keep(item)) for k, item in history) if kept is not None]


# ---------------------------------------------------------------------- serialización


def item_to_dict(item) -> dict:
    d = _item_to_dict(item)
    uid = getattr(item, "uid", None)
    if uid and d.get("type") not in ("text_edit",):
        d["uid"] = uid  # lo usan las ediciones posteriores (mover, eliminar, editar texto…)
    return d


def _item_to_dict(item) -> dict:
    if isinstance(item, StrokeItem):
        return {"type": "stroke", "tool": item.tool.value, "rgba": list(item.rgba), "size": item.size,
                "opacity": item.opacity, "brush": item.brush.value, "seed": item.seed,
                "points": [[x, y, w] for x, y, w in item.points]}  # exactos: se re-dibuja idéntico
    if isinstance(item, ShapeItem):
        return {"type": "shape", "tool": item.tool.value, "rgba": list(item.rgba), "size": item.size,
                "opacity": item.opacity, "x1": item.x1, "y1": item.y1, "x2": item.x2, "y2": item.y2,
                "filled": item.filled}
    if isinstance(item, NoteItem):
        return {"type": "note", "rgba": list(item.rgba), "size": item.size, "opacity": item.opacity,
                "x": item.x, "y": item.y, "text": item.text, "bold": item.bold, "color": list(item.color)}
    if isinstance(item, CoverItem):
        return {"type": "cover", "x": item.x, "y": item.y, "w": item.w, "h": item.h, "opacity": item.opacity}
    if isinstance(item, TextItem):
        return {"type": "text", "rgba": list(item.rgba), "size": item.size, "opacity": item.opacity,
                "x": item.x, "y": item.y, "text": item.text, "bold": item.bold}
    if isinstance(item, StampItem):
        return {"type": "stamp", "kind": item.kind, "rgba": list(item.rgba), "size": item.size,
                "opacity": item.opacity, "x": item.x, "y": item.y, "label": item.label}
    if isinstance(item, ImageItem):
        return {"type": "image", "png": base64.b64encode(item.data).decode("ascii"), "x": item.x, "y": item.y,
                "w": item.w, "h": item.h, "opacity": item.opacity}
    if isinstance(item, GroupItem):
        return {"type": "group", "items": [item_to_dict(i) for i in item.items]}
    if isinstance(item, TextEditItem):
        return {"type": "text_edit", "uid": item.uid, "text": item_to_dict(item.text)}
    if isinstance(item, TransformItem):
        return {"type": "transform", "uids": list(item.uids), "dx": item.dx, "dy": item.dy,
                "scale": item.scale, "ox": item.ox, "oy": item.oy}
    if isinstance(item, DeleteItem):
        return {"type": "delete", "uids": list(item.uids)}
    if isinstance(item, DuplicateItem):
        return {"type": "duplicate", "uids": list(item.uids), "new_uids": list(item.new_uids),
                "dx": item.dx, "dy": item.dy}
    if isinstance(item, ClearItem):
        return {"type": "clear"}
    raise TypeError(f"Elemento desconocido: {item!r}")


def item_from_dict(d: dict):
    item = _item_from_dict(d)
    # Las sesiones anteriores a la 1.4 no guardan uid en trazos, figuras ni sellos: se genera uno.
    if d.get("uid") and hasattr(item, "uid") and d.get("type") != "text_edit":
        item.uid = str(d["uid"])
    return item


def _point(pt) -> tuple[float, float, float]:
    x, y, w = pt  # (un punto con más o menos valores es un archivo dañado: ValueError)
    return float(x), float(y), float(w)


def _rgba(value) -> tuple[int, int, int, int]:
    r, g, b, a = (max(0, min(255, int(c))) for c in value)
    return r, g, b, a


def _unit(value) -> float:
    """Opacidad entre 0 y 1."""
    return max(0.0, min(1.0, float(value)))


def _size(value) -> float:
    """Grosor, tamaño de letra o diámetro dentro de un rango que se puede dibujar."""
    return max(0.0, min(MAX_ITEM_SIZE, float(value)))


def _text(value) -> str:
    return str(value)[:render.MAX_TEXT_CHARS]


def _tool(value, allowed) -> Tool:
    tool = Tool(value)
    if tool not in allowed:  # p. ej. un «trazo» con la herramienta Texto: archivo dañado
        raise ValueError(f"Herramienta no válida para este elemento: {value!r}")
    return tool


def _item_from_dict(d: dict):
    if not isinstance(d, dict):
        raise ValueError("Elemento no válido")
    t = d.get("type")
    if t == "stroke":
        return StrokeItem(_tool(d["tool"], FREEHAND_TOOLS), _rgba(d["rgba"]), _size(d["size"]), _unit(d["opacity"]),
                          BrushType(d.get("brush", "hard")), int(d.get("seed", 0)),
                          [_point(pt) for pt in d["points"]])
    if t == "shape":
        return ShapeItem(_tool(d["tool"], SHAPE_TOOLS), _rgba(d["rgba"]), _size(d["size"]), _unit(d["opacity"]),
                         float(d["x1"]), float(d["y1"]), float(d["x2"]), float(d["y2"]), bool(d.get("filled")))
    if t == "text":
        return TextItem(_rgba(d["rgba"]), _size(d["size"]), _unit(d["opacity"]), float(d["x"]), float(d["y"]),
                        _text(d.get("text", "")), bool(d.get("bold")))
    if t == "note":
        return NoteItem(_rgba(d["rgba"]), _size(d["size"]), _unit(d["opacity"]), float(d["x"]), float(d["y"]),
                        _text(d.get("text", "")), bool(d.get("bold")),
                        color=_rgba(d.get("color", (255, 238, 128, 255))))
    if t == "cover":
        return CoverItem(float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"]), _unit(d.get("opacity", 1.0)))
    if t == "stamp":
        kind = str(d["kind"])
        if kind not in STAMPS:
            raise ValueError(f"Sello desconocido: {kind!r}")
        return StampItem(kind, _rgba(d["rgba"]), _size(d["size"]), _unit(d["opacity"]),
                         float(d["x"]), float(d["y"]), str(d.get("label", ""))[:12])
    if t == "image":
        return ImageItem(base64.b64decode(d["png"]), float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"]),
                         _unit(d.get("opacity", 1.0)))
    if t == "group":
        return GroupItem([item_from_dict(i) for i in d.get("items", [])])
    if t == "text_edit":
        text = item_from_dict(d["text"])
        if not isinstance(text, TextItem):
            raise ValueError("Edición de texto no válida")
        text.uid = str(d["uid"])
        return TextEditItem(str(d["uid"]), text)
    if t == "transform":
        return TransformItem([str(u) for u in d["uids"]], float(d.get("dx", 0)), float(d.get("dy", 0)),
                             float(d.get("scale", 1)), float(d.get("ox", 0)), float(d.get("oy", 0)))
    if t == "delete":
        return DeleteItem([str(u) for u in d["uids"]])
    if t == "duplicate":
        return DuplicateItem([str(u) for u in d["uids"]], [str(u) for u in d["new_uids"]],
                             float(d.get("dx", 24)), float(d.get("dy", 24)))
    if t == "clear":
        return ClearItem()
    raise ValueError(f"Tipo de elemento desconocido: {t!r}")


def _dumps(obj) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except ValueError:
        # Algún número no finito (NaN, infinito): al abrir se rechazaría la sesión entera, así que
        # se quitan esos puntos (o se usa un valor neutro) para que el archivo siempre se pueda abrir.
        return json.dumps(_only_finite(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _session_json(pages: list[Page], screens: list[str], trim: bool):
    """El archivo por trozos, elemento a elemento: no hay que tener el texto entero en memoria y,
    al autoguardar en otro hilo, la pizarra sigue respondiendo entre uno y otro."""
    head = _dumps({"app": "PizarraVirtual", "format": FORMAT_VERSION, "version": __version__, "screens": screens})
    yield head[:-1] + ',"pages":['
    for n, pg in enumerate(pages):
        yield ("," if n else "") + _dumps({"background": pg.background, "pattern": pg.pattern})[:-1] + ',"items":['
        for i, (key, item) in enumerate(trimmed(pg.history) if trim else pg.history):
            yield ("," if i else "") + _dumps({"screen": key, "item": item_to_dict(item)})
        yield "]}"
    yield "]}"


def session_from_dict(data: dict, current_screens: list[str]) -> list[Page]:
    """Reconstruye las páginas. Las pantallas guardadas que no existen en este equipo se
    asignan por orden a las actuales que no tienen nombre igual a otra guardada (y si sobran,
    a la principal)."""
    if not isinstance(data, dict) or data.get("app") != "PizarraVirtual" or not isinstance(data.get("pages"), list):
        raise ValueError("El archivo no es una sesión de Pizarra Virtual.")
    if int(data.get("format", 0)) > FORMAT_VERSION:
        raise ValueError("La sesión se creó con una versión más nueva de Pizarra Virtual.")
    saved = [str(k) for k in (data.get("screens") or [])]
    mapping: dict[str, str] = {}
    if current_screens:
        # Primero las que existen con el mismo nombre; las demás, por orden, a las pantallas que
        # quedaron libres (nunca a una que ya tiene sus propios dibujos), y si no hay, a la principal.
        free = [k for k in current_screens if k not in saved]
        for key in saved:
            if key in current_screens:
                mapping[key] = key
            else:
                mapping[key] = free.pop(0) if free else current_screens[0]
    pages = []
    for pd in data["pages"]:
        bg = pd.get("background", "transparent")
        pat = pd.get("pattern", "none")
        page = Page(background=bg if bg in BACKGROUNDS else "transparent",
                    pattern=pat if pat in PATTERNS else "none")
        for entry in pd.get("items", []):
            key = entry.get("screen")
            if key is not None:
                # (una pantalla que falta en la lista guardada: la actual con ese nombre, si existe)
                key = mapping.get(key) or (key if key in current_screens or not current_screens
                                           else current_screens[0])
            page.history.append((key, item_from_dict(entry["item"])))
        pages.append(page)
    return pages or [Page()]


def save_session(path: str, pages: list[Page], screens: list[str], trim: bool = True) -> str:
    """Guarda la sesión. ``trim=False`` conserva también lo borrado (para poder deshacer): solo
    para las copias de seguridad."""
    if not path.lower().endswith(FILE_EXTENSION):
        path += FILE_EXTENSION
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=6) as f:
            for chunk in _session_json(pages, screens, trim):
                f.write(chunk.encode("utf-8"))
            f.close()
            raw.flush()
            os.fsync(raw.fileno())  # en disco antes de reemplazar (también si se corta la luz)
        os.replace(tmp, path)  # escritura atómica: nunca deja un archivo a medias
    except BaseException:
        try:
            os.remove(tmp)  # (sin restos .tmp si no se pudo escribir)
        except OSError:
            pass
        raise
    return path


_NEUTRAL_ONE = ("scale", "opacity")


def _only_finite(obj, key: str | None = None):
    """Copia de ``obj`` sin números no finitos: los puntos que los tengan se quitan de su lista y
    los demás valores pasan a uno neutro (1 para escala y opacidad, 0 para el resto)."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else (1.0 if key in _NEUTRAL_ONE else 0.0)
    if isinstance(obj, dict):
        return {k: _only_finite(v, k) for k, v in obj.items()}
    if isinstance(obj, list):
        if obj and all(isinstance(e, list) for e in obj):  # lista de puntos
            obj = [e for e in obj if all(not isinstance(v, float) or math.isfinite(v) for v in e)]
        return [_only_finite(e, key) for e in obj]
    return obj


def load_session(path: str, current_screens: list[str]) -> list[Page]:
    """Lee una sesión. Un archivo dañado o incompleto lanza OSError o ValueError (nunca otra cosa)."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return _load(raw, current_screens)
    except (OSError, ValueError):
        raise
    except Exception as exc:  # gzip cortado, JSON con otra forma, valores del tipo equivocado...
        raise ValueError(f"El archivo está dañado o incompleto ({type(exc).__name__}: {exc}).") from exc


def _load(raw: bytes, current_screens: list[str]) -> list[Page]:
    if raw[:2] == b"\x1f\x8b":
        # Con límite: un archivo dañado o malicioso no puede agotar la memoria al descomprimirse
        z = zlib.decompressobj(16 + zlib.MAX_WBITS)
        out = z.decompress(raw, MAX_SESSION_BYTES)
        if z.unconsumed_tail:
            raise ValueError("La sesión es demasiado grande o está dañada.")
        raw = out
    elif len(raw) > MAX_SESSION_BYTES:
        raise ValueError("La sesión es demasiado grande o está dañada.")
    return session_from_dict(json.loads(raw.decode("utf-8"), parse_constant=_reject_constant,
                                        parse_float=_finite_float, parse_int=_sane_int), current_screens)


def _reject_constant(name: str):
    raise ValueError(f"La sesión contiene un valor no válido ({name}).")


def _finite_float(text: str) -> float:
    """Un número no finito (p. ej. 1e999) dejaría la pizarra dibujando sin fin."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("La sesión contiene un número no válido.")
    return value


def _sane_int(text: str) -> int:
    if len(text.lstrip("-")) > 15:  # (convertido a decimal sería infinito o absurdo)
        raise ValueError("La sesión contiene un número no válido.")
    return int(text)


# ---------------------------------------------------------------------- imágenes y PDF


def render_page(page: Page, items, width: int, height: int, scale: float = 2.0,
                paper_for_transparent: QColor | None = QColor(255, 255, 255)) -> QImage:
    """Imagen de una página (fondo + pauta + dibujos) a ``scale`` píxeles por píxel lógico.

    Con fondo transparente u oscurecido se usa papel blanco (el escritorio no forma parte
    de la página), salvo que ``paper_for_transparent`` sea None.
    """
    size_w, size_h = max(1, math.ceil(width * scale)), max(1, math.ceil(height * scale))
    paper_bg = page.background if page.background in render.PAPER_COLORS else "white"
    paper = render.PAPER_COLORS.get(page.background, paper_for_transparent)
    out = QImage(size_w, size_h, QImage.Format.Format_ARGB32_Premultiplied)
    out.setDevicePixelRatio(scale)
    out.fill(paper if paper is not None else QColor(0, 0, 0, 0))
    canvas = QImage(size_w, size_h, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.setDevicePixelRatio(scale)
    canvas.fill(Qt.GlobalColor.transparent)
    layer = QImage(canvas)
    for item in items:
        render.apply_item_to_canvas(canvas, layer, item)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    render.draw_pattern(p, width, height, page.pattern, paper_bg)
    p.drawImage(QPointF(0, 0), canvas)
    p.end()
    return out


def export_pdf(path: str, images, title: str = "Pizarra Virtual", count: int | None = None) -> str:
    """Un PDF A4 apaisado con una imagen por página, centrada y con número de página.

    ``images`` puede ser una lista o un generador (cada página se escribe y se libera); con un
    generador, ``count`` es el número de páginas (para el pie «Página i de n»).
    """
    if count is None:
        images = list(images)
        count = len(images)
    if not path.lower().endswith(".pdf"):
        path += ".pdf"
    writer = QPdfWriter(path)
    writer.setTitle(title)
    writer.setCreator(f"Pizarra Virtual {__version__}")
    writer.setResolution(150)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Landscape,
                                     QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter))
    p = QPainter(writer)
    if not p.isActive():
        raise OSError(f"No se pudo crear el PDF en {path}")
    try:
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(writer.pageLayout().paintRectPixels(writer.resolution()))
        area.moveTo(0, 0)
        footer_h = 40.0
        font = QFont()
        font.setPointSizeF(9)
        for i, img in enumerate(images):
            if i:
                writer.newPage()
            box = QRectF(0, 0, area.width(), area.height() - footer_h)
            iw, ih = img.width(), img.height()
            if iw > 0 and ih > 0:  # (una página que no se pudo dibujar queda en blanco, con su pie)
                s = min(box.width() / iw, box.height() / ih)
                target = QRectF(0, 0, iw * s, ih * s)
                target.moveCenter(box.center())
                p.drawImage(target, img, QRectF(0, 0, iw, ih))
                p.setPen(QColor(150, 150, 150))
                p.drawRect(target)
            p.setFont(font)
            p.setPen(QColor(90, 90, 90))
            p.drawText(QRectF(0, area.height() - footer_h + 8, area.width(), footer_h - 8),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                       f"{title}  ·  Página {i + 1} de {count}")
    finally:
        # Siempre: destruir el PDF con el pintor aún activo cierra el programa de golpe
        p.end()
    return path


__all__ = ["Page", "FILE_EXTENSION", "save_session", "load_session", "render_page", "export_pdf",
           "item_to_dict", "item_from_dict"]
