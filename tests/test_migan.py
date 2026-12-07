"""MI-GAN as a choice of inpainter (modules/inpainting/mi_gan.py).

It was in inpaint_map but not in Settings, and could not have worked: the
model it loaded had no download address, the address of the other file
answered 404, the code meant for the author's two-input export checked a
flag that was never set, every call imported torch (absent from the standard
build), and it ran the model once per mask piece — per letter.
"""

import builtins
import dataclasses

import numpy as np
import pytest

from modules.inpainting import mi_gan
from modules.inpainting.schema import Config
from modules.utils.download import ModelDownloader, ModelID


class FakeSession:
    """The author's export: uint8 image and mask in, image out; 0 = fill."""

    def __init__(self):
        self.calls = []

    def get_inputs(self):
        return [type("I", (), {"name": "image"}), type("I", (), {"name": "mask"})]

    def run(self, _outputs, feeds):
        image, mask = feeds["image"], feeds["mask"]
        self.calls.append((image.shape, mask.shape))
        out = image.copy()
        out[:, :, mask[0, 0] == 0] = 200  # paint the holes
        return [out]


@pytest.fixture
def engine(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(mi_gan.ModelDownloader, "get", lambda *a, **k: None)
    monkeypatch.setattr(mi_gan.ModelDownloader, "primary_path", lambda *a, **k: "migan.onnx")
    monkeypatch.setattr(mi_gan, "make_session", lambda *a, **k: session)
    model = mi_gan.MIGAN("cpu", backend="onnx")
    return model, session


def _page_with_two_bubbles_of_letters():
    image = np.full((900, 700, 3), 255, np.uint8)
    mask = np.zeros((900, 700), np.uint8)
    for top in (100, 600):                     # two bubbles far apart
        for i in range(6):                     # six letters each, a few px apart
            x = 100 + i * 30
            mask[top:top + 20, x:x + 20] = 255
    return image, mask


def test_the_letters_of_a_bubble_are_cropped_together():
    _, mask = _page_with_two_bubbles_of_letters()
    assert len(mi_gan.grouped_boxes(mask)) == 2


def test_one_model_call_per_bubble_not_per_letter(engine):
    model, session = engine
    image, mask = _page_with_two_bubbles_of_letters()
    model(image, mask, Config())
    assert len(session.calls) == 2


def test_it_fills_the_holes_and_leaves_the_rest(engine):
    model, _ = engine
    image, mask = _page_with_two_bubbles_of_letters()
    out = model(image, mask, Config())
    assert (out[mask > 0] != 255).all()
    assert (out[mask == 0] == 255).all()


def test_the_callers_config_is_left_alone(engine):
    model, _ = engine
    image, mask = _page_with_two_bubbles_of_letters()
    config = Config()
    before = dataclasses.asdict(config)
    model(image, mask, config)
    assert dataclasses.asdict(config) == before


def test_the_onnx_path_needs_no_torch(engine, monkeypatch):
    model, _ = engine
    real_import = builtins.__import__

    def no_torch(name, *args, **kwargs):
        if name == "torch" or name.startswith("torch."):
            raise ImportError("torch is not in the standard build")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_torch)
    image, mask = _page_with_two_bubbles_of_letters()
    model(image, mask, Config())


def test_the_model_files_come_from_the_author_pinned_and_hashed():
    for model_id in (ModelID.MIGAN_PIPELINE_ONNX, ModelID.MIGAN_ONNX):
        spec = ModelDownloader.registry[model_id]
        assert spec.url.startswith("https://huggingface.co/andraniksargsyan/migan/resolve/")
        assert len(spec.url.rstrip("/").rsplit("/", 1)[-1]) == 40  # a commit, not a branch
        assert all(len(h) == 64 for h in spec.sha256)


def test_settings_offer_it(qapp):
    from app.ui.settings.settings_page import SettingsPage

    page = SettingsPage()
    try:
        names = [page.ui.inpainter_combo.itemText(i) for i in range(page.ui.inpainter_combo.count())]
        assert "MI-GAN" in names
        page.ui.inpainter_combo.setCurrentText("MI-GAN")
        assert page.get_tool_selection("inpainter") == "MI-GAN"
    finally:
        page.deleteLater()
