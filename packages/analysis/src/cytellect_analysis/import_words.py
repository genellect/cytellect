"""What the product says about an import: how a field was read, what was set aside, and why a file gave no picture.

One place for the sentences, so that the list of images, the axis of a figure and the methods say the same. Every reason has a
next step where there is one. The researcher is told what happened, never asked before going on.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

# A picture of red, green and blue in one of these was saved for the eye: its values are those after its contrast was set.
FOR_A_SCREEN = frozenset({"TIFF", "PNG", "JPEG", "BMP", "GIF", "WEBP"})


def for_a_screen(reading: Mapping[str, Any]) -> bool:
    """Whether an image is a picture that was made for looking at: one of red, green and blue in a format of pictures, or any
    JPEG. Its values may have been changed when it was written, and differently from image to image."""
    return reading.get("format") == "JPEG" or bool(reading.get("exported")) and reading.get("format") in FOR_A_SCREEN


def _number(value: float) -> str:
    return f"{value:.3g}" if abs(value) < 1000 else f"{value:,.0f}"


def _planes(numbers: Sequence[int]) -> str:
    """Planes counted from 1, runs written as one: 4〜6、9."""
    runs: list[list[int]] = []
    for number in sorted(set(numbers)):
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return "、".join(f"{first + 1}" if first == last else f"{first + 1}〜{last + 1}" for first, last in runs)


def moment(times: Mapping[str, Any]) -> str:
    """The time point as a figure names it."""
    used, seconds = times["used"], times.get("used_s")
    if used == 0:
        return "0 分"
    if seconds is None:
        return f"{used + 1} 番目の時刻"
    return (f"{_number(seconds)} 秒" if seconds < 60 else f"{_number(seconds / 60)} 分" if seconds < 7200 else f"{_number(seconds / 3600)} 時間")


def axis_note(reading: Mapping[str, Any]) -> str | None:
    """What changes the values, for the name of the axis of a figure: "Z 14 枚の合計、0 分"."""
    heights, times = reading.get("heights"), reading.get("times")
    parts = []
    if heights and heights["mode"] == "projection":
        parts.append(f"Z {heights['last'] - heights['first'] + 1} 枚の合計")
    elif heights and heights["mode"] == "plane":
        parts.append(f"Z の {heights['first'] + 1} 枚目")
    elif heights:
        parts.append(f"{heights['count']} 枚の真ん中の 1 枚")
    if times:
        parts.append(moment(times))
    if reading.get("exported") in ("three", "one_hue", "largest") and reading.get("format") in FOR_A_SCREEN:
        parts.append("書き出した画像の値")
    return "、".join(parts) or None


def reading_lines(reading: Mapping[str, Any]) -> list[str]:
    """How the field was read, one line for each thing that the researcher can see or change."""
    lines, heights, times = [], reading.get("heights"), reading.get("times")
    if heights:
        count, first, last = heights["count"], heights["first"], heights["last"]
        step = f"（間隔 {_number(heights['step_um'])} µm）" if heights.get("step_um") else ""
        if heights["mode"] == "middle":
            lines.append(f"並びの記録がない {count} 枚のうち、真ん中の {first + 1} 枚目")
        elif heights["mode"] == "plane":
            lines.append(f"Z {count} 枚{step}のうち、{first + 1} 枚目")
        else:
            used = f"Z {count} 枚{step}" if (first, last) == (0, count - 1) else f"Z {count} 枚{step}のうち、{first + 1}〜{last + 1} 枚目"
            lines.append(f"{used}：明るさは合計、輪郭は最大値")
    if times:
        lines.append(f"時刻 {times['count']} のうち、{times['used'] + 1} 番目（{moment(times)}）" if times.get("used_s") is not None or times["used"] == 0
                     else f"時刻 {times['count']} のうち、{times['used'] + 1} 番目")
    if reading.get("lines_over_time"):
        lines.append("1 本の線を繰り返し走査した記録：縦が時刻")
    if reading.get("upright"):
        lines.append("立てて撮った断面：縦が Z")
    colours = reading.get("colours") or []
    if reading.get("axis") == "not_recorded" and not heights and len(colours) > 1:
        lines.append(f"並びの記録がない {len(colours)} 枚を、{len(colours)} つの色として")
    exported = {"three": "色つきの画像の赤、緑、青を、3 つの色として", "equal": "赤、緑、青が同じ値の画像：灰色の 1 色として",
                "one_hue": "1 つの色合いの画像：1 色として", "largest": "色つきの画像の赤、緑、青のうち、いちばん大きい値を 1 色として"}
    if reading.get("exported"):
        lines.append(exported[reading["exported"]])
    if beside := reading.get("resolution"):
        unit = f" {beside['unit']}" if beside.get("unit") else "（単位の記録なし）"
        lines.append(f"画素の大きさの記録なし。TIFF の解像度の欄：1 画素 {_number(beside['size'])}{unit}")
    if reading.get("inverted"):
        lines.append("大きい値を暗く表示する設定のファイル：ここでは明るく表示する。値は同じ")
    if reading.get("bright_ground"):
        lines.append("明るい背景の色つきの画像：明るさは、染まりの強さを表さない。数と面積で比べる")
    behind = [one.get("name") for one in colours if one.get("transmitted")]
    if behind:
        told = [name for name in behind if name and name.casefold() not in ("gray", "grey", "white")]
        lines.append(f"透過光：{'、'.join(told)}" if told else "透過光の画像を含む")
    if not reading.get("bright_ground") and any(one.get("matched") == "shade" for one in colours):
        lines.append("染色の名前ではなく、表示の色（緑など）で、ほかの画像と色をそろえた")
    if any(one.get("matched") == "nuclear" for one in colours):
        lines.append("核の染色の名前がほかの画像と違う。同じ核の色として扱う")
    if _by_position(reading):
        lines.append("色の名前の記録がないため、ほかの画像と、色の並びの順でそろえた")
    elif _without_a_name(reading):
        lines.append("色の名前の記録がない画像：名前の記録がないほかの 1 色の画像と、同じ色として扱う")
    elif any(one.get("matched") == "number" for one in colours):
        lines.append("染色の名前の記録がないため、ほかの画像と、色の番号でそろえた")
    if any(one.get("matched") == "apart" for one in colours):
        lines.append("ファイルの名前にある染色がほかの画像と違うため、色の並びの順や番号ではそろえず、別の色にした")
    if reading.get("how") == "undecided":
        lines.append("名前でも画素でも、同じ場所の別の色か、別の場所の画像かが決まらないため、別々の画像にした")
    elif reading.get("how"):
        lines.append(f"名前だけでは決まらないため、画素を比べて、{'同じ場所の別の色' if reading['how'] == 'one_place' else '別の場所の画像'}と判断した")
    if reading.get("cut_off"):
        lines.append("途中で切れているファイル：読めた面だけを使った")
    for lost in reading.get("not_read") or []:
        whole = f"{lost['colour']} の Z {_planes(lost['planes'])} 枚目" if heights and heights["count"] > 1 else lost["colour"]
        lines.append(f"ファイルから読めなかった面：{whole}")
    if reading.get("absent"):
        lines.append(f"一緒に選ばれていないファイル：{_some(reading['absent'])}")
    if reading.get("same_place"):
        lines.append(f"同じ場所を撮った画像：{_some(reading['same_place'])}")
    if reading.get("other_size"):
        lines.append(f"縦横の画素数か、重ねた枚数が違うため、別の視野にした画像：{_some(reading['other_size'])}")
    return lines


def summed(info: Mapping[str, Any] | None) -> bool:
    """Whether the values of a field are the sum of several planes."""
    heights = ((info or {}).get("reading") or {}).get("heights") or {"mode": "none"}
    return heights["mode"] == "projection" and heights["first"] != heights["last"]


def methods_lines(readings: Sequence[Mapping[str, Any] | None]) -> list[str]:
    """How the images of an analysis were read, for the Methods of a paper: one sentence for each way, in English and without the
    names of files. An image that no import read has None."""
    ways: dict[Any, list[Mapping[str, Any]]] = {}
    for reading in readings:
        if reading:
            heights, times = reading.get("heights"), reading.get("times")
            planes = heights and ("all" if heights["mode"] == "projection" and (heights["first"], heights["last"]) == (0, heights["count"] - 1)
                                  else (heights["mode"], *(() if heights["mode"] == "middle" else (heights["first"], heights["last"]))))
            ways.setdefault((reading["format"], reading["reader"], reading.get("reader_version"), planes, times and times["used"], reading.get("exported"),
                             reading.get("lines_over_time"), reading.get("upright"), _by_position(reading), _without_a_name(reading),
                             reading.get("how") == "one_place"), []).append(reading)
    return [f"{len(alike)} of {len(readings)} images: {methods_sentence(*alike)}" for alike in ways.values()]


def methods_sentence(first: Mapping[str, Any], *others: Mapping[str, Any]) -> str:
    """How one image was read, or several in the same way."""
    alike, heights, times = [first, *others], first.get("heights"), first.get("times")
    said = [f"read with {first['reader']}{' ' + first['reader_version'] if first.get('reader_version') else ''} ({first['format']})"]
    if heights:
        stacks = [one["heights"] for one in alike]
        count, low, high = _range([stack["count"] for stack in stacks]), heights["first"] + 1, heights["last"] + 1
        steps = [stack["step_um"] for stack in stacks if stack.get("step_um")]
        step = f", {_range(steps)} um apart" if len(steps) == len(stacks) else ""
        if heights["mode"] == "projection":
            planes = f"Z planes {low}-{high} of {count}" if (low, high) != (1, heights["count"]) else f"all Z planes ({count})"
            said.append(f"the values are the sum of {planes}{step}, pixel by pixel and without scaling, and outlines were detected on the largest "
                        "value of the same planes")
        elif heights["mode"] == "plane":
            said.append(f"Z plane {low} of {count}{step} was used")
        else:
            said.append(f"the file does not record what its {count} planes are, so the one in the middle was used and none were combined")
    if times:
        moments = [one["times"].get("used_s") for one in alike]
        when = f" ({_range(moments)} s)" if None not in moments else ""
        said.append(f"time point {times['used'] + 1} of {_range([one['times']['count'] for one in alike])}{when} was used")
    exported = {"three": "red, green and blue of a colour picture are three channels", "equal": "red, green and blue were equal, and one was used",
                "one_hue": "a colour picture of one hue gives one channel, that with its largest values",
                "largest": "a colour picture gives one channel, the largest of red, green and blue"}
    if first.get("exported"):
        said.append(exported[first["exported"]] + ("; these are values as they were saved for display" if first["format"] in FOR_A_SCREEN else ""))
    if first.get("lines_over_time"):
        said.append("the rows are successive scans of one line")
    if first.get("upright"):
        said.append("the image is a section along Z, whose rows are heights")
    if _by_position(first):
        said.append("its channels are matched to those of the other images by their order, because the file names none")
    if _without_a_name(first):
        said.append("the file does not name its one channel, which is taken as the same in all images of one channel without a name")
    if first.get("how") == "one_place":
        said.append("its files are taken as channels of one place because their patterns agree where they lie on each other (same-place/1.0.0)")
    lacking = [one for one in alike if one.get("not_read") or one.get("cut_off")]
    if lacking and others:
        said.append(f"in {len(lacking)} of them planes that could not be read were left out")
    elif lacking:
        for lost in first.get("not_read") or []:
            said.append(f"planes that could not be read were left out ({lost['colour']}: {', '.join(str(number + 1) for number in lost['planes'])})")
        said += ["the file ends before all of its planes do"] if first.get("cut_off") else []
    return "; ".join(said) + "."


def _by_position(reading: Mapping[str, Any]) -> bool:
    colours = reading.get("colours") or ()
    return len(colours) > 1 and any(one.get("matched") == "position" for one in colours)


def _without_a_name(reading: Mapping[str, Any]) -> bool:
    """One colour of which nothing is recorded: there is no order that could tell it, either."""
    colours: Sequence[Mapping[str, Any]] = reading.get("colours") or []
    return len(colours) == 1 and not any(colours[0].get(what) for what in ("name", "dye", "excitation_nm", "emission_nm", "transmitted"))


def _range(numbers: Sequence[float]) -> str:
    low, high = _number(min(numbers)), _number(max(numbers))
    return low if low == high else f"{low} to {high}"


def _some(names: Sequence[str], most: int = 3) -> str:
    shown = "、".join(f"「{name}」" for name in names[:most])
    return shown if len(names) <= most else f"{shown} ほか {len(names) - most}"


# The analysis takes any number of colours and pixels now. An import that an earlier version read can still name a picture for these.
OF_AN_EARLIER_VERSION = frozenset({"too_many_colours", "too_large"})
# Reasons that may have gone when the researcher starts an import again.
MAY_HAVE_GONE = frozenset({"held", "disk_full", "failed", "reader_missing", *OF_AN_EARLIER_VERSION})


def aside_reason(why: str, of: str | None = None, count: int = 1) -> str:
    """Why a picture was set aside. ``of``: the name of what is used instead, or of what it belongs to."""
    whose = f"「{of}」" if of else "ほかの画像"
    if why == "instead":  # it was added later and shows what these already show
        return (f"先に入れた{whose}と同じところの画像。こちらを使うと、{whose}は外れる" if count == 1
                else f"先に入れた{whose}など {count} 枚と同じところの画像。こちらを使うと、その {count} 枚は外れる")
    return {
        "regions": "領域の番号が入った画像。測る画像ではなく、輪郭の絵",
        "overview": "スライド全体やラベルの写真",
        "reduced": f"{whose}を縮小した写し",
        "tiles": f"{whose}に、つなぎ合わせてある区画 {count} 枚",
        "overlay": f"{whose}の色を重ねた絵。色ごとの画像を使う",
        "snapshot": f"{whose}を表示した画面の写し",
        "projection": f"{whose}の Z を重ねた絵。元の Z を使う",
        "computed": f"{whose}から計算された絵 {count} 枚",
        "repeats": f"{whose}と同じ場所を、向きや位相を変えて撮った {count} 枚",
        "reference": f"{whose}を走査した場所を示す画像",
        "copy": f"{whose}と同じ中身",
    }[why]


COPY_AGAIN = "顕微鏡のパソコンから、もう一度コピーして選ぶ。"
EXPORT = "顕微鏡のソフトか Fiji で、TIFF か OME-TIFF に書き出して選ぶ。"


def _bytes(count: int) -> str:
    """So many bytes, as a system tells the room on a disk."""
    for unit, size in (("GB", 1024**3), ("MB", 1024**2)):
        if count >= size:
            return f"{count / size:,.{0 if count >= 10 * size else 1}f} {unit}"
    return "1 MB 未満" if count else "0 MB"


IN_THE_WEB = {
    "held": ("今は開けなかったファイル", "少し待って、もう一度読む。"),
    "memory": ("画像が大きく、開き切れなかったファイル", "使う範囲を切り出して選ぶ。"),
    "reader_missing": ("この形式を読む部品が、今は使えない", f"少し待って、もう一度読む。同じ時は、{EXPORT}"),
    "disk_full": ("今は読めなかった画像", "少し待って、もう一度読む。"),
}


def no_picture_words(why: str, *, names: Sequence[str] = (), needs: Sequence[str] = (), form: str | None = None, size: int | None = None,
                     kept: bool = False, chosen: bool = False, count: int | None = None, pixels: Sequence[int] = (), needed: int | None = None,
                     free: int | None = None, web: bool = False) -> tuple[str, str | None]:
    """Why files gave no picture, and what to do next. ``needs``: what belongs to them and was not chosen. ``kept``: an image of
    them is there all the same; ``chosen``: because only the way to read that was chosen for it failed. ``count``: of colours;
    ``pixels``: of the largest one, X and Y; ``needed`` and ``free``: bytes on the disk. ``web``: for the Web service, where neither the
    computer nor its disk is that of the researcher."""
    if web and why in IN_THE_WEB and not kept:
        return IN_THE_WEB[why]
    if kept and chosen and why in ("failed", "damaged", "cut_off"):
        return "選んだ読み方では読めず、ほかの読み方で読んだ画像", "読み方を選び直す。"
    if kept and not chosen and why == "held":
        return "一部の面を、今は読み出せなかった画像。読めた面だけで作った", "もう一度読む。"
    if kept:
        reason, next_ = no_picture_words(why, names=names, needs=needs, form=form, size=size, count=count, pixels=pixels, needed=needed, free=free, web=web)
        return f"{reason}。{'ほかの読み方で' if chosen else '前に'}読んだ画像は、そのまま使える", next_
    which = _some(names)
    if why == "not_an_image":
        return "画像ではないファイル", None
    if why == "format_not_read_yet":
        return f"まだ読めない形式：{form or '不明'}", EXPORT
    if why == "companions_missing":
        folders = _some(needs)
        return f"{which}の画像は、一緒に保存された{folders}に入っている", f"{folders}を選んで足す。"
    if why == "part_of_another":
        return f"{which}は、ほかのファイルの一部", (f"{_some(needs)}を選んで足す。" if needs else "顕微鏡が保存したフォルダーごと選ぶ。")
    if why == "empty":
        return "中身のないファイル（0 バイト）", COPY_AGAIN
    if why == "cut_off":
        return "途中で切れているファイル" + (f"（{size:,} バイトしかない）" if size is not None and size < 1000 else ""), COPY_AGAIN
    if why == "damaged":
        return "画像を取り出せないファイル（壊れているか、画像が入っていない）", f"{COPY_AGAIN}同じ時は、{EXPORT}"
    if why == "held":
        return "今は開けなかったファイル（ほかのアプリが使っているか、ディスクが答えない）", "少し待って、もう一度読む。"
    if why == "failed":
        return "取り込みの途中で止まったファイル", f"もう一度読む。同じ時は、{EXPORT}"
    if why == "memory":
        return "画像が大きく、このパソコンのメモリーでは開き切れなかったファイル", "ほかのアプリを閉じて、もう一度読む。同じ時は、使う範囲を切り出して選ぶ。"
    if why == "time":
        return "時間内に読み終わらなかったファイル", f"もう一度読む。同じ時は、{EXPORT}"
    if why == "too_many_colours":
        return f"{count} 色の画像。前の版の Cytellect は 4 色まで", "もう一度読む。"
    if why == "too_large":
        width, height = pixels
        return f"{'最大 ' if len(names) > 1 else ''}{width:,} × {height:,} 画素の画像。前の版の Cytellect は 1 辺 4,096 画素まで", "もう一度読む。"
    if why == "password":
        return "パスワードの付いた ZIP", "パスワードを外して選ぶ。"
    if why == "archive":
        return f"まだ開けない圧縮ファイル：{form or '不明'}", "展開して、中のファイルを選ぶ。"
    if why == "reader_missing":
        return "この形式を読む部品（Fiji）が、入っていない", "Fiji の入った Cytellect を入れ直す。"
    if why == "too_much_at_once":
        return "1 回に読める大きさを超えたファイル。ほかのファイルは読んだ", "これらのファイルを、別の取り込みで選ぶ。"
    if why == "not_received":
        return "送り終わっていないファイル", "同じファイルを選ぶと、続きから送る。"
    if why == "disk_full":
        room = f"（必要 {_bytes(needed)}、空き {_bytes(free or 0)}）" if needed else ""
        return f"ディスクの空きが足りず、読めなかった画像{room}", "空きを作って、もう一度読む。"
    raise ValueError(why)


def problem_words(code: str, web: bool = False) -> tuple[str, str]:
    """What stopped a whole import, and what to do next. ``web`` as above."""
    if code == "job_time_limit":
        return "ファイルが多く、時間内に読み終わらなかった", "残りのファイルを、分けて選ぶ。読めた画像は、そのまま使える。"
    if code == "storage_unavailable":
        return "保管先につながらず、読み取りが途中で止まった", "しばらく待って、もう一度読む。読めた画像は、そのまま使える。"
    if code == "disk_full" and not web:
        return "ディスクの空きが足りない", "空きを作って、もう一度読む。読めた画像は、そのまま使える。"
    return "読み取りが途中で止まった", "もう一度読む。読めた画像は、そのまま使える。"
