"""LLM OCR reads up to OCR_BATCH crops in one request (from the Pure Chrome
extension), and falls back to one request per crop where that answer is
unusable — never losing a block."""

import json
import types

import numpy as np
import pytest

from modules.ocr.gpt_ocr import OCR_BATCH
from modules.ocr.openrouter_ocr import OpenRouterOCR
from modules.utils.textblock import TextBlock


class Server:
    """requests.post: answers batches from `batch_reply(n)` and single crops with "one"."""

    def __init__(self, batch_reply, status=200):
        self.batch_reply, self.status, self.calls = batch_reply, status, []

    def __call__(self, url, headers=None, data=None, **kw):
        payload = json.loads(data)
        images = sum(1 for part in payload["messages"][0]["content"] if part["type"] == "image_url")
        self.calls.append(images)
        text = self.batch_reply(images) if images > 1 else "one"
        status = self.status if images > 1 else 200
        body = {"choices": [{"message": {"content": text}}]}
        return types.SimpleNamespace(status_code=status, text="err", json=lambda: body)


def _engine():
    e = OpenRouterOCR()
    creds = {"api_key": "sk-or-test", "model": "google/gemini-2.5-flash-lite"}
    e.initialize(types.SimpleNamespace(ui=types.SimpleNamespace(tr=lambda s: s),
                                       get_credentials=lambda s: creds))
    return e


def _page(count):
    img = np.full((60 * count + 20, 200, 3), 255, np.uint8)
    blocks = []
    for i in range(count):
        blk = TextBlock(text_bbox=np.array([20, 10 + 60 * i, 180, 50 + 60 * i]))
        blk.text_class = "text_free"
        blocks.append(blk)
    return img, blocks


def _numbered(n):
    return json.dumps({f"block_{i}": f"text {i}" for i in range(n)})


@pytest.fixture
def server(monkeypatch):
    def make(reply, status=200):
        s = Server(reply, status)
        monkeypatch.setattr("modules.ocr.gpt_ocr.requests.post", s)
        return s
    return make


def test_a_page_is_read_six_crops_to_a_request(server):
    s = server(_numbered)
    img, blocks = _page(14)
    _engine().process_image(img, blocks)
    assert sorted(s.calls) == [2, OCR_BATCH, OCR_BATCH]
    assert [b.text for b in blocks] == [f"text {i}" for i in range(6)] * 2 + ["text 0", "text 1"]


def test_a_crop_the_answer_left_out_is_read_on_its_own(server):
    s = server(lambda n: json.dumps({"block_0": "a", "block_2": "c"}))
    img, blocks = _page(3)
    _engine().process_image(img, blocks)
    assert [b.text for b in blocks] == ["a", "one", "c"]
    assert s.calls == [3, 1]


def test_an_unreadable_answer_reads_every_crop_on_its_own(server):
    s = server(lambda n: "Sorry, I can't read these.")
    img, blocks = _page(3)
    _engine().process_image(img, blocks)
    assert [b.text for b in blocks] == ["one"] * 3 and s.calls == [3, 1, 1, 1]


def test_a_refused_batch_reads_every_crop_on_its_own(server):
    server(lambda n: "", status=400)
    img, blocks = _page(2)
    _engine().process_image(img, blocks)
    assert [b.text for b in blocks] == ["one", "one"]


def test_an_empty_text_is_kept_as_empty_not_asked_again(server):
    s = server(lambda n: json.dumps({"block_0": "", "block_1": "b"}))
    img, blocks = _page(2)
    _engine().process_image(img, blocks)
    assert [b.text for b in blocks] == ["", "b"] and s.calls == [2]


def test_line_breaks_in_an_answer_become_spaces(server):
    server(lambda n: json.dumps({"block_0": "GO\nNOW", "block_1": "b"}))
    img, blocks = _page(2)
    _engine().process_image(img, blocks)
    assert blocks[0].text == "GO NOW"


def test_a_missing_key_still_stops_before_any_request(server):
    s = server(_numbered)
    e = _engine()
    e.api_key = ""
    img, blocks = _page(3)
    with pytest.raises(ValueError):
        e.process_image(img, blocks)
    assert s.calls == []


def test_batches_are_in_flight_together(monkeypatch):
    """The requests wait on the network, so a page's batches overlap."""
    import threading
    import time

    lock, state = threading.Lock(), {"now": 0, "most": 0}

    def post(url, headers=None, data=None, **kw):
        n = sum(1 for p in json.loads(data)["messages"][0]["content"] if p["type"] == "image_url")
        with lock:
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
        time.sleep(0.2)
        with lock:
            state["now"] -= 1
        body = {"choices": [{"message": {"content": _numbered(n)}}]}
        return types.SimpleNamespace(status_code=200, text="", json=lambda: body)

    monkeypatch.setattr("modules.ocr.gpt_ocr.requests.post", post)
    img, blocks = _page(18)
    started = time.perf_counter()
    _engine().process_image(img, blocks)
    assert state["most"] == 3
    assert time.perf_counter() - started < 0.5, "three batches of 0.2 s ran one after another"
    assert [b.text for b in blocks] == [f"text {i}" for i in range(6)] * 3
