"""PDFをページ画像に変換し、リンクを取り出す。"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit

import pypdfium2 as pdfium
from pypdf import PdfReader
from pypdf.generic import ArrayObject, IndirectObject

LONG_EDGE = 2000
THUMB_EDGE = 320
ALLOWED_SCHEMES = {"http", "https", "mailto"}


def _text(value) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _fraction_rect(rect, box, rotation: int) -> list[float] | None:
    """PDF座標の矩形を、表示ページの左上を原点とした割合 [x, y, 幅, 高さ] にする。"""
    xs, ys = sorted((float(rect[0]), float(rect[2]))), sorted((float(rect[1]), float(rect[3])))
    w, h = float(box.width), float(box.height)
    left, bottom = float(box.left), float(box.bottom)

    def point(x, y):
        u, v = (x - left) / w, 1 - (y - bottom) / h
        return {0: (u, v), 90: (1 - v, u), 180: (1 - u, 1 - v), 270: (v, 1 - u)}[rotation]

    (ax, ay), (bx, by) = point(xs[0], ys[0]), point(xs[1], ys[1])
    clamp = lambda t: min(1.0, max(0.0, t))  # noqa: E731
    x0, x1 = clamp(min(ax, bx)), clamp(max(ax, bx))
    y0, y1 = clamp(min(ay, by)), clamp(max(ay, by))
    if x1 <= x0 or y1 <= y0:
        return None
    return [round(v, 5) for v in (x0, y0, x1 - x0, y1 - y0)]


def extract_links(pdf_path: Path) -> list[list[dict]]:
    """ページごとのリンク。{"rect", "url"} または {"rect", "page"}。"""
    reader = PdfReader(pdf_path)
    numbers = {p.indirect_reference.idnum: i for i, p in enumerate(reader.pages, 1)}
    named = None

    def resolve(dest) -> int | None:
        nonlocal named
        if isinstance(dest, IndirectObject):
            dest = dest.get_object()
        if isinstance(dest, (str, bytes)):
            if named is None:
                named = reader.named_destinations
            found = named.get(_text(dest))
            dest = found.dest_array if found is not None else None
        if not isinstance(dest, ArrayObject) or not dest:
            return None
        target = dest[0] if not isinstance(dest[0], IndirectObject) else None
        if target is None:
            return numbers.get(dest.raw_get(0).idnum if hasattr(dest, "raw_get") else dest[0].idnum)
        return int(target) + 1 if isinstance(target, int) else None

    result = []
    for page in reader.pages:
        links = []
        for ref in page.get("/Annots") or []:
            annot = ref.get_object()
            if not annot or annot.get("/Subtype") != "/Link" or "/Rect" not in annot:
                continue
            rect = _fraction_rect(annot["/Rect"], page.cropbox, page.rotation % 360)
            if rect is None:
                continue
            action = annot.get("/A")
            action = action.get_object() if action is not None else {}
            if action.get("/S") == "/URI" and "/URI" in action:
                url = _text(action["/URI"]).strip()
                if urlsplit(url).scheme.lower() in ALLOWED_SCHEMES:
                    links.append({"rect": rect, "url": url})
                continue
            dest = annot.get("/Dest")
            if dest is None and action.get("/S") == "/GoTo":
                dest = action.get("/D")
            number = resolve(dest) if dest is not None else None
            if number is not None:
                links.append({"rect": rect, "page": number})
        result.append(links)
    return result


def build(pdf_path: Path, out_dir: Path) -> int:
    """out_dir に N.webp, N.thumb.webp, N.json を作り、ページ数を返す。"""
    links = extract_links(pdf_path)
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        if len(pdf) == 0 or len(pdf) != len(links):
            raise ValueError("PDFのページを正しく読み取れませんでした")
        for i in range(len(pdf)):
            page = pdf[i]
            image = page.render(scale=LONG_EDGE / max(page.get_size())).to_pil().convert("RGB")
            page.close()
            n = i + 1
            image.save(out_dir / f"{n}.webp", quality=85)
            meta = {"width": image.width, "height": image.height, "links": links[i]}
            (out_dir / f"{n}.json").write_text(json.dumps(meta), "utf-8")
            image.thumbnail((THUMB_EDGE, THUMB_EDGE))
            image.save(out_dir / f"{n}.thumb.webp", quality=75)
        return len(pdf)
    finally:
        pdf.close()
