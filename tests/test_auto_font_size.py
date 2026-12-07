"""The font size range follows the original lettering, not fixed numbers.

A fixed 9–40 range suits pages of one width: measured on the Korean test pages
shrunk to half size, 25 of 29 bubbles sat at the 9 pt minimum and overflowed
their bubble; at twice the size three stopped at the 40 pt maximum. The source
line height scales with the page, so a range taken from it does not.
"""

import numpy as np
import pytest
from PySide6.QtCore import Qt

from modules.rendering import render
from modules.rendering.render import font_size_range, pyside_word_wrap, source_line_height
from modules.utils.textblock import TextBlock

FONT = "Arial"
THAI = "ฉันไม่คิดเลยว่าวันนี้จะมาถึงเร็วขนาดนี้"


def _block(line_height, lines=3, direction="horizontal"):
    blk = TextBlock(text_bbox=np.array([0, 0, 200, 200]), text_class="text_bubble")
    blk.direction = direction
    if line_height:
        blk.lines = [[10, 10 + i * line_height, 150, 10 + (i + 1) * line_height] for i in range(lines)]
    return blk


def test_line_height_is_the_median_of_the_block_lines():
    blk = _block(20)
    blk.lines.append([10, 100, 150, 190])                    # one tall stray line
    assert source_line_height(blk) == 20


def test_polygon_lines_and_vertical_text_are_measured_too():
    blk = _block(None)
    blk.lines = [[[0, 0], [100, 0], [100, 30], [0, 30]]]
    assert source_line_height(blk) == 30
    column = _block(None, direction="vertical")
    column.lines = [[0, 0, 24, 300]]
    assert source_line_height(column) == 24


def test_a_block_without_lines_has_no_height():
    assert source_line_height(_block(None)) is None


def test_off_means_the_fixed_range(qapp):
    assert font_size_range(_block(20), [], FONT, 9, 40, auto=False) == (40, 9)


def test_the_range_grows_with_the_lettering(qapp):
    small = font_size_range(_block(16), [], FONT, 9, 40)
    large = font_size_range(_block(64), [], FONT, 9, 40)
    assert large[0] == pytest.approx(4 * small[0], rel=0.15)
    assert large[0] > 40, "big lettering is no longer capped at the fixed maximum"
    assert small[1] < 9, "small lettering may go under the fixed minimum"


def test_the_minimum_never_rises_above_the_fixed_one(qapp):
    """It only matters when nothing larger fits; raising it only overflows."""
    top, low = font_size_range(_block(200), [], FONT, 9, 40)
    assert low <= 9 < top


def test_a_block_without_lines_borrows_the_page(qapp):
    measured = _block(30)
    bare = _block(None)
    assert font_size_range(bare, [measured, bare], FONT, 9, 40) == font_size_range(measured, [], FONT, 9, 40)
    assert font_size_range(bare, [bare], FONT, 9, 40) == (40, 9)


def test_the_size_follows_the_font_metrics(qapp, monkeypatch):
    monkeypatch.setattr(render, "_line_height_per_point", {})
    top, _ = font_size_range(_block(40), [], FONT, 9, 40)
    per_point = render._line_height_per_point[FONT]
    assert top == round(40 * render.AUTO_MAX_SHARE / per_point)


@pytest.mark.parametrize("scale", [0.5, 1.0, 2.0])
def test_a_bubble_fits_at_any_page_size(qapp, scale):
    """The same bubble at half, normal and double size: the translation fits
    each time, at a size that scales with it."""
    width, height, line = 160 * scale, 80 * scale, 22 * scale
    blk = _block(line)
    top, low = font_size_range(blk, [], FONT, 9, 40)
    _, size, w, h = pyside_word_wrap(
        THAI, FONT, int(width), int(height), 1.0, 0, False, False, False,
        Qt.AlignmentFlag.AlignCenter, Qt.LayoutDirection.LeftToRight,
        top, low, False, True, return_metrics=True,
    )
    assert w <= width + 1 and h <= height + 1, (scale, size, w, h)


def test_half_size_overflowed_with_the_fixed_range(qapp):
    """What this replaces: at half size the fixed minimum does not fit."""
    _, size, w, h = pyside_word_wrap(
        THAI, FONT, 80, 40, 1.0, 0, False, False, False,
        Qt.AlignmentFlag.AlignCenter, Qt.LayoutDirection.LeftToRight,
        40, 9, False, True, return_metrics=True,
    )
    assert size == 9 and (w > 81 or h > 41)


def test_the_switch_survives_a_restart(qapp):
    import controller

    win = controller.ComicTranslate()
    try:
        box = win.settings_page.ui.auto_font_size_checkbox
        assert box.isChecked() and win.render_settings().auto_font_size
        box.setChecked(False)
        assert win.render_settings().auto_font_size is False
        win.project_ctrl.save_main_page_settings()
        box.setChecked(True)
        win.project_ctrl.load_main_page_settings()
        assert not box.isChecked()
    finally:
        win.settings_page.ui.auto_font_size_checkbox.setChecked(True)
        win.project_ctrl.save_main_page_settings()
        win._skip_close_prompt = True
        win.close()
