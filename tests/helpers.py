"""テスト用PDFを作る。"""

from pathlib import Path

from pypdf import PdfWriter
from pypdf.annotations import Link
from pypdf.generic import Fit


def make_pdf(path: Path, pages: int = 5) -> Path:
    """960x540。2ページ目に外部リンク、3ページ目に最終ページへの移動と危険なURL。"""
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(960, 540)
    if pages >= 3:
        w.add_annotation(1, Link(rect=(96, 270, 480, 324), url="https://example.com/a"))
        w.add_annotation(2, Link(rect=(0, 0, 96, 54), target_page_index=pages - 1, fit=Fit.fit()))
        w.add_annotation(2, Link(rect=(0, 0, 96, 54), url="javascript:alert(1)"))
    w.write(path)
    return path
