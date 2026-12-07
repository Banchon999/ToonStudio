"""Batch mode works on the next page while the current one is translated.

Translation waits on the network (~2 s a page measured with
gemini-3.1-flash-lite), and detection + OCR of a page do not depend on the page
before it, so they run one page ahead on a thread of their own. Measured on the
Korean test pages: detect + OCR ~2 s, translate ~2 s, of ~6.5 s a page.
"""

import json
import re
import threading
import time

import numpy as np
import pytest
from PIL import Image

from modules.translation.llm.base import BaseLLMTranslation
from modules.utils.textblock import TextBlock

LOG: list = []
LOCK = threading.Lock()


def _note(event, page):
    with LOCK:
        LOG.append((event, page, time.perf_counter()))


class SlowLLM(BaseLLMTranslation):
    def get_system_prompt(self, source_lang, target_lang):
        return ""

    def _perform_translation(self, user_prompt, system_prompt, image):
        page = int(image[0, 0, 0])
        _note("translate-start", page)
        time.sleep(0.4)
        _note("translate-end", page)
        blocks = json.loads(re.search(r"\{[\s\S]*\}", user_prompt.split("Translate this:")[-1]).group(0))
        return json.dumps({k: f"แปล:{v}" for k, v in blocks.items()}, ensure_ascii=False)


class FakeDetector:
    def detect(self, image):
        return [TextBlock(text_bbox=np.array([20, 20, 140, 60]), text_class="text_free")]


class FakeOCR:
    def __init__(self, fail_on=None):
        self.fail_on = fail_on

    def initialize(self, main, lang):
        pass

    def process(self, image, blk_list):
        page = int(image[0, 0, 0])
        _note("ocr", page)
        if page == self.fail_on:
            raise RuntimeError("OCR refused this page")
        for blk in blk_list:
            blk.text = f"글자{page}"


def _pump_until(qapp, condition, timeout_ms=60000):
    from PySide6.QtCore import QElapsedTimer

    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < timeout_ms:
        qapp.processEvents()
    return condition()


@pytest.fixture
def window(qapp, monkeypatch, tmp_path):
    import controller as controller_mod
    from modules.translation import factory
    from pipeline import batch_processor

    monkeypatch.setattr(factory.TranslationFactory, "create_engine",
                        classmethod(lambda cls, *a, **k: SlowLLM()))
    monkeypatch.setattr(batch_processor, "segment_page", lambda image, settings, blocks=None: None)
    win = controller_mod.ComicTranslate()
    paths = []
    for index in range(3):
        page = np.full((200, 300, 3), 230, np.uint8)
        page[0, 0] = index + 1
        page[30:50, 30:130] = 20
        path = str(tmp_path / f"{index:03d}.png")
        Image.fromarray(page).save(path)
        paths.append(path)
    win.image_ctrl.thread_load_images(paths)
    assert _pump_until(qapp, lambda: win.image_viewer.hasPhoto() and len(win.image_files) == 3)
    win.pipeline.block_detection.block_detector_cache = FakeDetector()
    win.pipeline.inpainting.inpaint_image = lambda image, mask, config, blk_list=None: np.where(
        mask[..., None] > 0, 255, image).astype(np.uint8)
    win.settings_page.ui.glossary_page.manager.enabled = False
    LOG.clear()
    yield win, paths
    win._skip_close_prompt = True
    win.close()


def _when(event, page):
    return next(t for e, p, t in LOG if e == event and p == page)


def test_the_next_page_is_read_while_this_one_is_translated(window):
    win, paths = window
    win.pipeline.ocr_handler.ocr = FakeOCR()
    win.pipeline.batch_processor.batch_process(paths)

    for page in (1, 2):
        assert _when("ocr", page + 1) < _when("translate-end", page), LOG
    for index, path in enumerate(paths, start=1):
        blocks = win.image_states.get_page_state(path)["blk_list"]
        assert [b.translation for b in blocks] == [f"แปล:글자{index}"]


def test_a_page_whose_ocr_fails_is_skipped_and_the_rest_go_on(window):
    win, paths = window
    skipped = []
    win.image_skipped.connect(lambda path, step, msg: skipped.append((path, step, msg)))
    win.pipeline.ocr_handler.ocr = FakeOCR(fail_on=2)
    win.pipeline.batch_processor.batch_process(paths)

    assert [(p, s) for p, s, _ in skipped] == [(paths[1], "OCR")]
    assert "OCR refused this page" in skipped[0][2]
    for index in (0, 2):
        blocks = win.image_states.get_page_state(paths[index])["blk_list"]
        assert [b.translation for b in blocks] == [f"แปล:글자{index + 1}"]


def test_a_skipped_page_is_never_read(window):
    win, paths = window
    win.image_states.get_page_state(paths[1])["skip"] = True
    win.pipeline.ocr_handler.ocr = FakeOCR()
    win.pipeline.batch_processor.batch_process(paths)
    assert sorted(p for e, p, _ in LOG if e == "ocr") == [1, 3]


class CountingLLM(SlowLLM):
    """Records how many requests were in flight at once."""

    now = most = 0

    def _perform_translation(self, user_prompt, system_prompt, image):
        with LOCK:
            CountingLLM.now += 1
            CountingLLM.most = max(CountingLLM.most, CountingLLM.now)
        try:
            return super()._perform_translation(user_prompt, system_prompt, image)
        finally:
            with LOCK:
                CountingLLM.now -= 1


def test_a_multi_page_translate_sends_several_pages_at_once(window, qapp, monkeypatch):
    """What Smart Workflow's Translate step runs: pages are separate requests."""
    from modules.translation import factory

    win, paths = window
    engine = CountingLLM()
    CountingLLM.now = CountingLLM.most = 0
    monkeypatch.setattr(factory.TranslationFactory, "create_engine",
                        classmethod(lambda cls, *a, **k: engine))
    more = []
    for index in range(3, 6):
        page = np.full((200, 300, 3), 230, np.uint8)
        page[0, 0] = index + 1
        more.append(paths[0].replace("000.png", f"{index:03d}.png"))
        Image.fromarray(page).save(more[-1])
    all_paths = list(paths) + more
    for index, path in enumerate(all_paths, start=1):
        state = win.image_states.get_page_state(path) if path in paths else None
        if state is None:
            win.image_states.ensure_page(path)
            state = win.image_states.get_page_state(path)
        blk = TextBlock(text_bbox=np.array([20, 20, 140, 60]), text_class="text_free", text=f"글자{index}")
        state["blk_list"] = [blk]
        if path == win.image_files[win.curr_img_idx]:
            win.blk_list = state["blk_list"]   # the page in view keeps its blocks here
    from app.controllers import manual_workflow
    monkeypatch.setattr(manual_workflow, "validate_translator", lambda *a, **k: True)

    finished = []
    started = time.perf_counter()
    win.manual_workflow_ctrl.translate_image(paths=all_paths, on_done=finished.append)
    assert _pump_until(qapp, lambda: finished, 30000)
    took = time.perf_counter() - started

    assert finished == [True]
    assert CountingLLM.most == manual_workflow.TRANSLATE_CONCURRENCY
    assert took < 6 * 0.4, f"six pages of 0.4 s took {took:.1f} s: one at a time"
    current = win.image_files[win.curr_img_idx]
    for index, path in enumerate(all_paths, start=1):
        blocks = win.blk_list if path == current else win.image_states.get_page_state(path)["blk_list"]
        assert [b.translation for b in blocks] == [f"แปล:글자{index}"], (path == current)
