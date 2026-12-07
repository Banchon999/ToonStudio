"""The text segmentation model runs only on pages that need it.

Measured on the Korean test pages (tests/data/webtoon_ko): plain white speech
bubbles came out of Clean the same with and without the model (at most 4 grey
levels apart on a page of six), while text over artwork, glowing or dark
bubbles kept letters without it. So a page whose every block is a plain white
bubble is cleaned with thresholding alone, saving the model's ~1.5 s (OpenVINO)
or ~40 s (ONNX Runtime, the Mac build) a page.
"""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from modules.utils import text_segmentation as ts
from modules.utils.textblock import TextBlock


def _page(bubble_fill=(255, 255, 255), tone=False):
    rng = np.random.default_rng(1)
    art = rng.integers(40, 120, (400, 400, 3), dtype=np.uint8)  # busy artwork round it
    img = Image.fromarray(art)
    draw = ImageDraw.Draw(img)
    draw.ellipse((60, 80, 340, 300), fill=bubble_fill, outline=(0, 0, 0), width=4)
    if tone:
        for y in range(90, 295, 6):
            for x in range(70, 335, 6):
                draw.ellipse((x, y, x + 2, y + 2), fill=(90, 90, 90))
    font = ImageFont.load_default(size=28)
    draw.text((120, 150), "HELLO", fill=(0, 0, 0), font=font)
    draw.text((120, 195), "THERE!", fill=(0, 0, 0), font=font)
    return np.asarray(img).copy()


def _bubble():
    blk = TextBlock(text_bbox=np.array([110, 140, 260, 240]), bubble_bbox=np.array([60, 80, 340, 300]),
                    text_class="text_bubble")
    blk.text = "HELLO THERE!"
    return blk


def test_a_page_of_plain_white_bubbles_skips_the_model():
    assert ts.page_needs_model(_page(), [_bubble()]) is False


def test_free_text_keeps_the_model():
    free = TextBlock(text_bbox=np.array([110, 140, 260, 240]), text_class="text_free")
    assert ts.page_needs_model(_page(), [_bubble(), free]) is True


def test_a_grey_bubble_keeps_the_model():
    assert ts.page_needs_model(_page(bubble_fill=(150, 150, 150)), [_bubble()]) is True


def test_a_screentone_bubble_keeps_the_model():
    assert ts.page_needs_model(_page(tone=True), [_bubble()]) is True


def test_no_blocks_needs_nothing():
    assert ts.page_needs_model(_page(), []) is False


class _Settings:
    def get_use_text_segmentation_model(self):
        return True

    def get_text_segmentation_engine(self):
        return ts.WHOLE_PAGE

    def is_gpu_enabled(self):
        return False


def test_segment_page_does_not_load_the_model_for_plain_bubbles(monkeypatch):
    import modules.detection.text_seg_onnx as seg

    def refuse(*_a, **_k):
        raise AssertionError("the model was loaded for a page of plain bubbles")

    monkeypatch.setattr(seg, "get_segmenter", refuse)
    assert ts.segment_page(_page(), _Settings(), [_bubble()]) is None


def test_segment_page_still_runs_the_model_without_blocks(monkeypatch):
    import modules.detection.text_seg_onnx as seg

    class Fake:
        def segment_cached(self, image):
            return np.ones(image.shape[:2], np.float32)

    monkeypatch.setattr(seg, "get_segmenter", lambda device: Fake())
    assert ts.segment_page(_page(), _Settings(), None) is not None


@pytest.mark.parametrize("dark", [True, False])
def test_a_dark_piece_against_the_bubble_edge_keeps_the_model(dark):
    # A caption box's corner ornament reads as "lettering" to thresholding.
    img = _page()
    if dark:
        img[180:200, 66:80] = 0
    assert ts.page_needs_model(img, [_bubble()]) is dark
