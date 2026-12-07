"""Thai word breaking for the wrap: pythainlp (default) or ICU.

ICU is the word breaker JavaScript's Intl.Segmenter uses. On 84 Thai lines
from this repository the two cut 51 differently — ICU splits เหรอ, ประเทศ,
ปกติ and keeps ไม่รู้ whole — and the owner found ICU's wrapping better on
their pages, so it is a choice (Settings › Tools › Thai word breaking), not
the default.
"""

import pytest

from modules.rendering import render

pytestmark = pytest.mark.skipif(not render.icu_available(), reason="icu4py not installed")

LINE = "ไม่รู้ไม่ได้แล้วล่ะ ประเทศเล็กๆ"


@pytest.fixture(autouse=True)
def restore():
    before = render.thai_segmenter()
    yield
    render.set_thai_segmenter(before)


def test_the_default_is_pythainlp():
    assert render.thai_segmenter() == render.PYTHAINLP
    assert render._segment_no_space_paragraph(LINE)[:2] == ["ไม่", "รู้"]


def test_icu_cuts_where_intl_segmenter_does():
    render.set_thai_segmenter(render.ICU)
    tokens = render._segment_no_space_paragraph(LINE)
    assert tokens[0] == "ไม่รู้"                 # ICU keeps it whole
    assert "ประ" in tokens and "เทศ" in tokens   # and splits this
    assert "".join(tokens) == LINE               # nothing lost, spaces kept


def test_punctuation_still_sticks_to_its_word_under_icu():
    render.set_thai_segmenter(render.ICU)
    assert render._segment_no_space_paragraph("จริงเหรอ...")[-1].endswith("...")


def test_an_unknown_name_means_the_default():
    render.set_thai_segmenter("nonsense")
    assert render.thai_segmenter() == render.PYTHAINLP


def test_a_broken_icu_falls_back_to_pythainlp(monkeypatch):
    render.set_thai_segmenter(render.ICU)

    def broken(_text):
        raise OSError("ICU data missing")

    monkeypatch.setattr(render, "icu_words", broken)
    assert render._segment_no_space_paragraph(LINE)[:2] == ["ไม่", "รู้"]


def test_settings_offer_it_remember_it_and_default_to_pythainlp(qapp):
    from app.ui.settings.settings_page import SettingsPage

    page = SettingsPage()
    try:
        combo = page.ui.thai_wrap_combo
        assert combo.currentData() == render.PYTHAINLP
        assert page.get_thai_word_breaker() == render.PYTHAINLP
        combo.setCurrentIndex(combo.findData(render.ICU))
        assert page.get_thai_word_breaker() == render.ICU
        page.save_settings()
    finally:
        page.deleteLater()

    again = SettingsPage()
    try:
        again.load_settings()
        assert again.ui.thai_wrap_combo.currentData() == render.ICU
    finally:
        again.ui.thai_wrap_combo.setCurrentIndex(0)
        again.save_settings()
        again.deleteLater()


def test_without_icu4py_the_choice_is_greyed_and_never_used(qapp, monkeypatch):
    from app.ui.settings.settings_page import SettingsPage

    monkeypatch.setattr(render, "icu_available", lambda: False)
    page = SettingsPage()
    try:
        combo = page.ui.thai_wrap_combo
        assert not combo.model().item(combo.findData(render.ICU)).isEnabled()
        combo.setCurrentIndex(combo.findData(render.ICU))   # a saved choice, say
        assert page.get_thai_word_breaker() == render.PYTHAINLP
    finally:
        page.deleteLater()


def test_the_window_applies_the_choice_to_the_renderer(qapp):
    import controller as controller_mod

    win = controller_mod.ComicTranslate()
    try:
        combo = win.settings_page.ui.thai_wrap_combo
        combo.setCurrentIndex(combo.findData(render.ICU))
        assert render.thai_segmenter() == render.ICU
        combo.setCurrentIndex(combo.findData(render.PYTHAINLP))
        assert render.thai_segmenter() == render.PYTHAINLP
    finally:
        win.close()


def test_every_build_collects_icu_and_proves_it_runs():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    assert (root / "pyinstaller_hooks" / "hook-icu4py.py").is_file()
    for name in ("build-windows.yml", "build-windows-full.yml", "build-linux.yml", "build-macos-dmg.yml"):
        text = (root / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert "--additional-hooks-dir pyinstaller_hooks" in text, name
        assert "--icu-self-test" in text, name
