"""Choosing how the precise text mask for a page gets made.

Two ways exist. The fast one thresholds each detected box on its own; the
precise one runs a text segmentation network over the whole page first and
uses its prediction to referee the thresholding. This module is the single
place that answers "which one, and on what device", so call sites do not each
have to reach into settings for it.
"""

from __future__ import annotations

import logging

import numpy as np

logger = logging.getLogger(__name__)


def model_segmentation_enabled(settings) -> bool:
    if settings is None:
        return False
    getter = getattr(settings, "get_use_text_segmentation_model", None)
    if getter is None:
        return False
    try:
        return bool(getter())
    except Exception:
        return False


#: The default: comic-text-detector's seg head over the whole page (text_seg_onnx).
WHOLE_PAGE = "ctd"
#: comic-text-mask, one detected box at a time (text_mask_onnx).
PER_BOX = "ctm"


def segmentation_engine(settings) -> str:
    """Which model makes the prediction: WHOLE_PAGE (default) or PER_BOX."""
    getter = getattr(settings, "get_text_segmentation_engine", None)
    try:
        value = getter() if getter is not None else WHOLE_PAGE
    except Exception:
        value = WHOLE_PAGE
    return PER_BOX if value == PER_BOX else WHOLE_PAGE


def _boxes(blocks) -> list:
    boxes = []
    for blk in blocks or ():
        box = getattr(blk, "xyxy", None)
        if box is not None and len(box) >= 4:
            boxes.append(box)
    return boxes


def segment_page(image: np.ndarray, settings, blocks=None) -> np.ndarray | None:
    """The page's text-probability map, or None to fall back to thresholding.

    ``blocks`` are the page's detected blocks in ``image``'s coordinates. The
    per-box model needs them; without them it answers with the whole-page model,
    so a caller that has none still gets a prediction.

    Returns None rather than raising when the model is off, unavailable or
    fails: cleaning with a slightly worse mask beats not cleaning at all.
    """
    if image is None or not model_segmentation_enabled(settings):
        return None
    if blocks is not None and not page_needs_model(image, blocks):
        logger.info("Text segmentation skipped: every block is a plain white bubble")
        return None

    try:
        from modules.utils.device import resolve_device

        device = resolve_device(settings.is_gpu_enabled(), backend="onnx")
        boxes = _boxes(blocks)
        if segmentation_engine(settings) == PER_BOX and boxes:
            try:
                from modules.detection.text_mask_onnx import get_masker

                return get_masker(device).page_map(image, boxes)
            except Exception:
                logger.exception("comic-text-mask unavailable; using the whole-page model")
        from modules.detection.text_seg_onnx import get_segmenter

        return get_segmenter(device).segment_cached(image)
    except Exception:
        logger.exception("Text segmentation model unavailable; falling back to thresholding")
        return None


#: How far inside a bubble its lettering is looked for, as Clean White Balloons
#: does (`InpaintingHandler.WHITE_BALLOON_INSET`).
BUBBLE_INSET = 3
#: Lettering this close to the bubble's inside edge is not trusted to be
#: lettering (a caption box's corner ornament, an outline), so the page keeps
#: the model.
EDGE_CLEARANCE = 2


def plain_white_bubble(image: np.ndarray, block) -> bool:
    """Whether thresholding alone cleans `block` as well as the model does:
    a speech bubble whose background around the lettering is light and flat
    (`core.balloons.plan_balloon`), with no dark piece against its edge.

    Measured on the Korean test pages, such bubbles came out of Clean the same
    with and without the model; the model only made a difference on text over
    artwork, glowing or dark bubbles and boxes over a scene.
    """
    if getattr(block, "text_class", None) != "text_bubble" or getattr(block, "bubble_xyxy", None) is None:
        return False
    from core import balloons
    from modules.utils.image_utils import build_block_mask_data, build_bubble_clip_mask

    try:
        mask, bounds = build_block_mask_data(
            image, block, require_text_or_translation=False, clip_to_bubble=True,
            page_text_mask=None,
        )
        if mask is None or bounds is None:
            return False
        bubble = build_bubble_clip_mask(
            mask.shape[:2], bounds, block.bubble_xyxy,
            inset=BUBBLE_INSET, image=image, seed_bbox=block.xyxy,
        )
        if bubble is None:
            return False
        x1, y1, x2, y2 = bounds
        crop = image[y1:y2, x1:x2]
        if not balloons.plan_balloon(crop, mask, bubble).ok:
            return False
        text = np.asarray(mask) > 0
        rim = np.asarray(balloons.grow(~(np.asarray(bubble) > 0), EDGE_CLEARANCE)) > 0
        return not bool((text & rim).any())
    except Exception:
        logger.debug("Could not judge a bubble for skipping segmentation", exc_info=True)
        return False


def page_needs_model(image: np.ndarray, blocks) -> bool:
    """False only when every block is a plain white bubble (see above).

    A page of ordinary speech bubbles is cleaned without running the model
    (~1.5 s a page on a 4-core CPU with OpenVINO, ~40 s with ONNX Runtime on
    the Mac build); one block over artwork, a glowing caption or free text
    keeps it, for the whole page.
    """
    blocks = list(blocks or [])
    if not blocks:
        return False
    # Free text decides at once, before any bubble is measured.
    if any(getattr(b, "text_class", None) != "text_bubble" or getattr(b, "bubble_xyxy", None) is None
           for b in blocks):
        return True
    return not all(plain_white_bubble(image, block) for block in blocks)


def peek_page_mask(image: np.ndarray, settings) -> np.ndarray | None:
    """The page's prediction if it has already been computed, else None.

    For interactive code paths. Running the model takes seconds, which is fine
    inside a batch job and not fine between a brush stroke and its result — so
    the editor takes the better mask when cleaning has already produced one and
    thresholds otherwise, rather than freezing.
    """
    if image is None or not model_segmentation_enabled(settings):
        return None
    try:
        if segmentation_engine(settings) == PER_BOX:
            from modules.detection.text_mask_onnx import peek_masker

            found = peek_masker(image)
            if found is not None:
                return found
        from modules.detection.text_seg_onnx import peek_cached_mask

        return peek_cached_mask(image)
    except Exception:
        return None
