"""スライドショーの観測結果を、サーバーへ送る発表位置に変換する。"""

from __future__ import annotations

from .powerpoint import Presentation, Show
from .reveal import page_map


class Tracker:
    def __init__(self, presentation: Presentation, page_count: int):
        self.name = presentation.name
        self.pages = page_map(presentation.hidden, page_count)
        visible = [i for i, h in enumerate(presentation.hidden, 1) if not h]
        self.last_slide = visible[-1] if visible else len(presentation.hidden)
        self._slide: int | None = None

    def observe(self, show: Show | None) -> int | None:
        """送るべき発表位置。変化がわからないときは None。"""
        if show is None:
            # 最終スライドで終えたときだけ、そのスライドも公開する
            ended_on_last = self._slide == self.last_slide
            self._slide = None
            return self._after_last() if ended_on_last else None
        if show.presentation != self.name:
            return None
        if show.done:
            self._slide = None
            return self._after_last()
        if show.slide is None and self._slide == self.last_slide:
            # 最終スライドの次に番号が取れなくなったら、done でなくても終了画面とみなす
            return self._after_last()
        if show.slide not in self.pages:
            return None
        self._slide = show.slide
        return self.pages[show.slide]

    def _after_last(self) -> int:
        return self.pages[self.last_slide] + 1
