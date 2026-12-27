"""Room for the names on the figure of a comparison 3.0.0 (presentation only).

Such a figure is always drawn, whatever its width and however long and many its names are. Names are broken over lines
first, then written smaller, then slanted, then upright; the figure becomes as high as its names need. Only a figure whose
names still touch becomes wider (common_statistics_figures.py). No name is shortened.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from itertools import combinations, pairwise

import numpy as np
from matplotlib.text import Text

from .figure_style import MM, fit_axis_title, keep_together

SMALLEST = 5.0
# A slanted name is broken over lines above the first length where the lines fit, and stands upright above the second. The
# name of an experiment beside the panel is broken above the third.
SLANTED_MM, UPRIGHT_MM, BESIDE_MM = 30.0, 38.0, 24.0
# What a group takes at least, with its name upright and small.
LEAST_MM = 2.2
# The height of the axes at least, and of the names below it that a figure has room for anyway.
AXES_MM, NAMES_MM = 26.0, 11.0
MOST_ROWS = 30
# Signs that never begin a line of Japanese.
_CLOSING = frozenset("ーぁぃぅぇぉっゃゅょァィゥェォッャュョ、。，．）」』】・％％")


def _wide(char: str) -> bool:
    return unicodedata.east_asian_width(char) in "WF"


def width_mm(text: str, font: float) -> float:
    """The width of a line in Liberation Sans, near enough to break lines; the drawn width is checked afterwards."""
    ems = sum(1.0 if _wide(char) else .3 if char in " .,:;'|!()[]iljtfrI" else .8 if char in "mwMW%µ" or char.isupper() else .56 for char in text)
    return ems * font / 72 * 25.4


def _pieces(word: str, limit: float, font: float) -> list[str]:
    """A word that is too wide, in parts that can stand on different lines: Japanese between any two characters, another word
    after a sign, and only then anywhere."""
    if width_mm(word, font) <= limit:
        return [word]
    if any(map(_wide, word)):
        parts: list[str] = []
        for char in word:
            if parts and (char in _CLOSING or not _wide(char) and not _wide(parts[-1][-1])):
                parts[-1] += char
            else:
                parts.append(char)
        return parts
    parts = [part for part in re.split(r"(?<=[-_/+.,;:)])", word) if part]
    return [piece for part in parts for piece in (list(part) if width_mm(part, font) > limit else [part])]


def _filled(text: str, limit: float, font: float, inside: bool) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in keep_together(text).split(" ") if text.strip() else [text]:
        for index, piece in enumerate(_pieces(word, limit, font) if inside or any(map(_wide, word)) else [word]):
            joint = " " if line and not index else ""
            if line and width_mm(line + joint + piece, font) > limit:
                lines.append(line)
                line = piece
            else:
                line += joint + piece
    return [part.replace("\u00a0", " ") for part in [*lines, line]]


def broken(text: str, limit: float, font: float, *, inside: bool = True) -> list[str]:
    """The lines of a name, none wider than ``limit`` mm and all of about the same length; without ``inside`` a word that is
    too wide stays whole."""
    lines = _filled(text, limit, font, inside)
    while len(lines) > 1:
        limit *= .93
        closer = _filled(text, limit, font, inside)
        if len(closer) > len(lines) or max(width_mm(line, font) for line in closer) > limit:
            break
        lines = closer
    return lines


def beside(names: Sequence[str], font: float, limit: float = BESIDE_MM) -> tuple[list[str], int, float, float]:
    """The names of the experiments beside the panel, in how many columns, and the width and the height that they take."""
    texts = ["\n".join(broken(name, limit, font)) for name in names]
    columns = -(-len(names) // MOST_ROWS) or 1
    rows = -(-len(names) // columns)
    pitch = font / 72 * 25.4
    height = max((sum((text.count("\n") + 1) * 1.2 * pitch + .35 * pitch for text in texts[start:start + rows]) for start in range(0, len(texts), rows)), default=0.0)
    width = max((width_mm(line, font) for text in texts for line in text.split("\n")), default=0.0) + 3.5
    return texts, columns, width * columns, height + 2 * pitch


def slot_mm(names: Sequence[str], font: float) -> float:
    """What a group takes in a panel of free width: at least 11 mm, or its longest word up to 24 mm."""
    return max([11.0, *(min(24.0, max(width_mm(line, font) for line in broken(str(name), 20.0, font, inside=False)) + 2) for name in names)])


def spacing_mm(ax, widest: float | None = None) -> float:
    """The distance between neighbouring groups as the axes are laid out; ``widest``: the width to which they are narrowed."""
    width = ax.get_window_extent().width
    return (min(width, widest) if widest is not None else width) / float(np.diff(ax.get_xlim())[0]) / ax.figure.dpi * 25.4


def _write(ax, labels: Sequence[str], font: float, angle: float) -> None:
    ax.set_xticks(range(len(labels)), labels, fontsize=font, rotation=angle, ha="center" if not angle else "right",
                  va="top" if angle != 90 else "center", rotation_mode="default" if not angle else "anchor", linespacing=1.15)


def names_apart(ax, spacing: float) -> bool:
    """Whether the names below the axis do not touch: side by side, or, where they are slanted, one above the other."""
    renderer, scale = ax.figure.canvas.get_renderer(), 25.4 / ax.figure.dpi
    labels = [label for label in ax.get_xticklabels() if label.get_text()]
    if not labels:
        return True
    angle = labels[0].get_rotation()
    if not angle:
        widths = [label.get_window_extent(renderer).width * scale for label in labels]
        return all(spacing - (a + b) / 2 >= .6 for a, b in pairwise(widths))
    thick = []
    for label in labels:
        label.set_rotation(0)
        thick.append(label.get_window_extent(renderer).height * scale)
        label.set_rotation(angle)
    return len(labels) < 2 or spacing * float(np.sin(np.radians(angle))) >= max(thick) + .2


def _sizes(font: float) -> list[float]:
    return [font, *np.arange(np.floor(font * 2 - .001) / 2, SMALLEST - .01, -.5)]


def _settle(fig, ax) -> None:
    """Lays the figure out until its axes stay where they are: names that hang beside them free room as the axes grow."""
    before = None
    for _ in range(8):
        fig.canvas.draw()
        box = ax.get_window_extent()
        if before is not None and max(abs(box.height - before.height), abs(box.width - before.width)) < .5:
            return
        before = box


def write_groups(fig, ax, names: Sequence[str], numbers: Sequence[int], font: float, bind, widest: float | None = None) -> bool:
    """Writes the names of the groups with n below the axis, in the first way in which they do not touch. False: in none."""
    sizes = _sizes(font)

    def fits(labels: Sequence[str], size: float, angle: float) -> bool:
        _write(ax, labels, size, angle)
        bind(fig)
        _settle(fig, ax)
        return names_apart(ax, spacing_mm(ax, widest))

    for size in [own for own in sizes if own >= min(font, SMALLEST + .5)]:
        room = spacing_mm(ax, widest) - .8
        lines = [broken(name, room, size, inside=False) for name in names]
        deepest = max(map(len, lines))
        # Every group takes as many lines as the longest name, so that n reads across at one height.
        if deepest <= 5 and max(width_mm(line, size) for own in lines for line in own) <= room * 1.25 and fits(
                ["\n".join([*own, *[""] * (deepest - len(own)), f"n = {number}"]) for own, number in zip(lines, numbers, strict=True)], size, 0):
            return True
    for angle in (45.0, 90.0):
        for size in sizes:
            most = int(spacing_mm(ax, widest) * np.sin(np.radians(angle)) / (size * 1.2 / 72 * 25.4))
            if most < 1:
                continue
            labels: list[list[str]] = []
            for name, number in zip(names, numbers, strict=True):
                full = f"{name} (n\u00a0=\u00a0{number})"
                written, limit = [full.replace("\u00a0", " ")], SLANTED_MM
                while width_mm(full, size) > limit and len(parts := broken(full, limit, size)) > 1:
                    if len(parts) <= most:
                        written = parts
                        break
                    limit *= 1.25
                labels.append(written)
            if angle < 90 and max(width_mm(line, size) for written in labels for line in written) > UPRIGHT_MM:
                continue
            if fits(["\n".join(written) for written in labels], size, angle):
                return True
    return False


def write_title(fig, ax, text: str, font: float, bind) -> None:
    """The title along the value axis: broken over lines, and smaller, until all of it lies on the figure."""
    for size in _sizes(font):
        box, height, scale = ax.get_window_extent(), fig.bbox.height, 25.4 / fig.dpi
        middle = (box.y0 + box.y1) / 2
        length = 2 * min(middle, height - middle) * scale - 2
        for lines in (fit_axis_title(text, max(24.0, min(length, height * scale - 16)), size), "\n".join(broken(text, max(12.0, length), size))):
            ax.set_ylabel(lines, fontsize=size)
            bind(fig)
            fig.canvas.draw()
            if _inside(fig, ax.yaxis.label):
                return


def make_room(fig, ax, names: Sequence[str], numbers: Sequence[int], title: str, font: float, bind, *, narrowed: float | None, panel: bool, custom: bool) -> None:
    """Writes the names of the groups and the title, and makes the figure as high as they and the names beside it need.

    ``narrowed``: the width in pixels to which the axes of a panel are narrowed afterwards. A ``panel`` takes the width of
    every line of the title past the second. A ``custom`` height changes only where the axes would become too low."""
    width, beside_axes, scale = fig.get_figwidth(), ax.get_legend(), 25.4 / fig.dpi
    for _ in range(4):
        # Each needs the place that the others leave: the title that of the axes, the names that beside the title.
        write_title(fig, ax, title, font, bind)
        if panel:
            fig.set_figwidth(width + max(0, ax.get_ylabel().count("\n") - 1) * 3.2 * MM)
        if not write_groups(fig, ax, names, numbers, max(SMALLEST, font - .5), bind, narrowed):
            raise ValueError("figure_labels_overlap")
        height = fig.get_figheight() / MM
        needed = max(height + AXES_MM - ax.get_window_extent().height * scale, 0.0 if custom else height + names_height_mm(ax) - NAMES_MM,
                     beside_axes.get_window_extent(fig.canvas.get_renderer()).height * scale + 3 if beside_axes is not None else 0.0)
        custom = True  # The names below have their room now.
        if needed > height + .5:
            fig.set_figheight(needed * MM)
            _settle(fig, ax)
        elif _inside(fig, ax.yaxis.label):
            return


def _inside(fig, label) -> bool:
    box = label.get_window_extent(fig.canvas.get_renderer())
    return box.y0 >= -1 and box.y1 <= fig.bbox.height + 1


def check_texts(fig, ax) -> None:
    """That no text of the figure touches another or lies outside: names below the axis, what stands on the brackets, the
    names beside the panel and the numbers of the axis."""
    fig.canvas.draw()
    renderer, canvas = fig.canvas.get_renderer(), fig.bbox
    low, high = sorted(ax.yaxis.get_view_interval())
    values = [tick.label1 for tick in ax.yaxis.get_major_ticks() if low <= tick.get_loc() <= high and tick.label1.get_text()]
    hidden = {tick.label1 for tick in ax.yaxis.get_major_ticks()} - set(values)
    legend = ax.get_legend()
    boxes = [item.get_window_extent(renderer) for item in [*(text for text in ax.texts if text.get_text()), *([legend] if legend is not None else [])]]
    numbers = [label.get_window_extent(renderer) for label in values]
    if any(first.overlaps(second) for own in (boxes, numbers) for first, second in combinations(own, 2)) or not names_apart(ax, spacing_mm(ax)):
        raise ValueError("figure_labels_overlap")
    for label in fig.findobj(match=Text):
        if not label.get_visible() or not label.get_text() or label in hidden:
            continue
        box = label.get_window_extent(renderer)
        # One display pixel tolerates the rounding of fonts at the edge of the canvas.
        if box.x0 < canvas.x0 - 1 or box.y0 < canvas.y0 - 1 or box.x1 > canvas.x1 + 1 or box.y1 > canvas.y1 + 1:
            raise ValueError("figure_text_outside_canvas")


def names_height_mm(ax) -> float:
    """How far the names of the groups reach below the axis."""
    renderer = ax.figure.canvas.get_renderer()
    return max((label.get_window_extent(renderer).height for label in ax.get_xticklabels() if label.get_text()), default=0.0) / ax.figure.dpi * 25.4
