"""Facts about a game (Size, Format, Region…) as label-over-value cells in columns, filling a
box or scrolling in it."""
import pygame
from rbui import theme
from rbui.theme import T
from rbui.draw import line_extra, scroll_box, SCROLL_BAR, text, wrapped

LABEL_H, LINE_H, CELL_GAP, COL_GAP = 17, 20, 10, 16
FACT_ROW = LABEL_H + LINE_H + CELL_GAP           # a row of one-line facts (at Default: fact_row_h has the text size's)


def fact_row_h(f, pairs):
    """A row of one-line facts as tall as these pairs make it: FACT_ROW, more for labels or values
    in taller letters (CJK)."""
    pairs = [(k, str(v)) for k, v in pairs if v not in (None, "")]
    return T(LABEL_H) + T(LINE_H) + CELL_GAP + max([line_extra(f.small, k) for k, _v in pairs] or [0]) + \
        max([line_extra(f.cond, v) for _k, v in pairs] or [0])


def facts_layout(f, pairs, width, cols=2):
    """Cells for (label, value) pairs, row by row in cols columns across width; an empty value
    drops its fact; a long value wraps in its column. Returns ([(label, [(value line, its y
    under the label's)], x, y)] relative to the box, total height)."""
    pairs = [(k, str(v)) for k, v in pairs if v not in (None, "")]
    colw = (width - COL_GAP * (cols - 1)) / cols
    cells, y = [], 0
    for r in range(0, len(pairs), cols):
        row = [(label, wrapped(f.cond, value, int(colw)) or [""]) for label, value in pairs[r:r + cols]]
        # a label in taller letters (CJK) pushes the row's values down by what it adds, a value
        # line in them the lines under it: their tops stay level across the row
        label_h = T(LABEL_H) + max(line_extra(f.small, label) for label, _lines in row)
        row_h = 0
        for k, (label, lines) in enumerate(row):
            ys, ly = [], label_h
            for ln in lines:
                ys.append(ly)
                ly += T(LINE_H) + line_extra(f.cond, ln)
            cells.append((label, list(zip(lines, ys)), int(round(k * (colw + COL_GAP))), y))
            row_h = max(row_h, ly + CELL_GAP)
        y += row_h
    return cells, y


def facts(c, f, pairs, rect, cols=2, key=None, slot=None, bg=None, strong=(), colors=None):
    """The facts in rect (logical): label (faint) over value (labels in strong: the value in TEXT;
    colors: {label: colour} for others; the rest DIM). When they're taller than rect they scroll
    in it like prose does (scroll_box). bg: the colour behind (default PANEL). Returns the rect
    they took up."""
    colors = colors or {}
    rect = pygame.Rect(rect)
    cells, total = facts_layout(f, pairs, rect.width, cols)
    if total > rect.height:
        cells, total = facts_layout(f, pairs, rect.width - SCROLL_BAR, cols)

    def paint(top):
        for label, lines, x, y in cells:
            text(c, f.small, label, (rect.left + x, top + y), theme.FAINT)
            for ln, ly in lines:
                text(c, f.cond, ln, (rect.left + x, top + y + ly),
                     colors.get(label) or (theme.TEXT if label in strong else theme.DIM))
    return scroll_box(c, rect, total, paint, (tuple(cells), key), slot or ("facts",) + tuple(rect), bg)
