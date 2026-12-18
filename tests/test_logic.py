import pytest
from helpers import make_pdf

from pshare import deck
from pshare.powerpoint import Presentation, Show
from pshare.reveal import next_revealed, page_map
from pshare.tracker import Tracker


@pytest.mark.parametrize(
    "previous, position, expected",
    [
        (0, 1, 1),    # タイトルは常に公開
        (1, 2, 1),
        (1, 3, 2),    # 現在の1つ前まで
        (2, 8, 7),    # ジャンプすると、飛ばした分も公開
        (7, 3, 7),    # 戻っても縮まない
        (9, 10, 9),   # 最終ページを表示中は、まだ公開しない
        (9, 11, 10),  # 終了画面
        (9, 99, 10),
    ],
)
def test_next_revealed(previous, position, expected):
    assert next_revealed(previous, position, 10) == expected


def test_page_map():
    hidden = [False, False, True, False]
    assert page_map(hidden, 4) == {1: 1, 2: 2, 3: 3, 4: 4}
    assert page_map(hidden, 3) == {1: 1, 2: 2, 3: 3, 4: 3}
    with pytest.raises(ValueError):
        page_map(hidden, 5)


def running(n):
    return Show("a.pptx", n, False)


def test_tracker_reveals_last_slide_only_when_finished():
    t = Tracker(Presentation("a.pptx", [False] * 3), 3)
    assert t.observe(None) is None
    assert t.observe(running(2)) == 2
    assert t.observe(None) is None  # 途中で抜けても増えない
    assert t.observe(running(3)) == 3
    assert t.observe(None) == 4
    assert t.observe(None) is None
    assert t.observe(Show("a.pptx", None, True)) == 4


def test_tracker_ignores_other_files_and_trailing_hidden_slides():
    t = Tracker(Presentation("a.pptx", [False, False, True]), 3)
    assert t.observe(Show("b.pptx", 2, False)) is None
    assert t.observe(Show("a.pptx", None, True)) == 3  # 末尾の非表示スライドは公開しない


def test_links(tmp_path):
    links = deck.extract_links(make_pdf(tmp_path / "a.pdf"))
    assert links[1] == [{"rect": [0.1, 0.4, 0.4, 0.1], "url": "https://example.com/a"}]
    assert links[2] == [{"rect": [0.0, 0.9, 0.1, 0.1], "page": 5}]  # javascript: は捨てる
    assert links[0] == links[3] == links[4] == []
