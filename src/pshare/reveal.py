"""どのページまで公開してよいかを決める純粋関数。"""


def next_revealed(previous: int, position: int, page_count: int) -> int:
    """発表位置 position の1つ前までを公開する。1ページ目は常に含み、範囲は縮めない。

    最終ページの後（終了画面）は position = page_count + 1 で表す。
    """
    return min(page_count, max(previous, 1, position - 1))


def page_map(hidden: list[bool], page_count: int) -> dict[int, int]:
    """スライド番号からPDFページ番号への対応表（どちらも1始まり）。

    PDFに非表示スライドが含まれる場合と含まれない場合の両方を扱う。
    どちらとも枚数が合わなければ ValueError。
    """
    if page_count == len(hidden):
        return {i: i for i in range(1, len(hidden) + 1)}
    visible = [i for i, h in enumerate(hidden, 1) if not h]
    if page_count != len(visible):
        raise ValueError(
            f"PDFは{page_count}ページですが、PowerPointは全{len(hidden)}枚"
            f"（非表示を除くと{len(visible)}枚）です。PDFを書き出し直してください。"
        )
    mapping = {}
    page = 1
    for i, h in enumerate(hidden, 1):
        # 非表示スライドを直接映した場合は、次の表示スライドの位置とみなす
        mapping[i] = page
        if not h:
            page += 1
    return mapping
