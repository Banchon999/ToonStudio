"""A page loaded back from a project paints its text as it was rendered.

Reported with Sarabun installed on the system: "...ถึงขั้นนี้แล้ว / ไม่รู้ไม่ได้แล้วล่ะ"
showed without "ล่ะ" until the box was widened, and lost it again after going
to another page and back. A saved text item comes back from HTML whose
`<body>` names Qt's default face ("Sans Serif"), which becomes the document's
default font; the Skia painter took its base family from there instead of the
item's own font, measured each line in the wrong face, laid it out too narrow
and cut the end off. Only a font Skia can see shows it (an imported font is
painted by Qt, which was right all along).
"""

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from app.ui.canvas import skia_paint
from app.ui.canvas.save_renderer import build_text_item
from app.ui.canvas.text.text_item_properties import TextItemProperties
from core import text_engine, text_measure
from core.skia_text import is_available
from core.text_measure import Alignment, LayoutDirection
from core.text_style import build_text_item_state

pytestmark = pytest.mark.skipif(not is_available(), reason="skia-python not usable here")

TEXT = "...ถึงขั้นนี้แล้ว\nไม่รู้ไม่ได้แล้วล่ะ"


@pytest.fixture
def skia_engine():
    previous = text_engine.engine()
    text_engine.set_engine(text_engine.SKIA)
    text_measure.set_measurer(None)
    yield
    text_engine.set_engine(previous)
    text_measure.set_measurer(None)


def _system_font_other_than(family: str) -> str:
    """A face Skia can draw that is not the one a reloaded body names."""
    import skia

    manager = skia.FontMgr()
    names = [manager.getFamilyName(i) for i in range(manager.countFamilies())]
    preferred = [n for n in names if n in ("Garuda", "Loma", "Waree", "Sarabun", "Noto Sans Thai")]
    others = [n for n in preferred + names if n and n != family]
    if not others:
        pytest.skip("only one font family on this machine")
    return others[0]


def _rendered(font: str):
    state = build_text_item_state(
        object_id="", text=TEXT, font_family=font, font_size=22, text_color="#141418",
        alignment=Alignment.Center, line_spacing=1.0, outline_color="#ffffff", outline_width=2.0,
        bold=False, italic=False, underline=False, position=(10.0, 10.0), rotation=0.0,
        scale=1.0, transform_origin=None, width=None, height=None,
        direction=LayoutDirection.LeftToRight, vertical=False, outline=True)
    return build_text_item(state)


def _reloaded(item):
    """What a page change or reopening the project does: save, then rebuild."""
    return build_text_item(TextItemProperties.from_text_item(item).to_dict())


def _reloaded_default_family() -> str:
    probe = _rendered("Sans Serif")
    reloaded = _reloaded(probe)
    return reloaded.document().defaultFont().family()


def _paint(item):
    scene = QtWidgets.QGraphicsScene()
    scene.addItem(item)
    image = QtGui.QImage(420, 200, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtGui.QColor(255, 255, 255))
    painter = QtGui.QPainter(image)
    scene.render(painter, QtCore.QRectF(0, 0, 420, 200), QtCore.QRectF(0, 0, 420, 200))
    painter.end()
    scene.removeItem(item)
    bits = image.constBits()
    return np.frombuffer(bits, np.uint8).reshape(200, image.bytesPerLine() // 4, 4)[:, :420].copy()


def test_a_reloaded_item_is_measured_in_its_own_font(qapp, skia_engine):
    font = _system_font_other_than(_reloaded_default_family())
    rendered = _rendered(font)
    reloaded = _reloaded(rendered)
    # The trap itself: the document's default font is no longer the item's.
    assert reloaded.document().defaultFont().family() != font
    assert skia_paint.spec_for_item(reloaded).style.font_family == font


def test_a_reloaded_item_paints_like_the_one_that_was_saved(qapp, skia_engine):
    """A sanity check, not the guard: whether a wrong base face cuts a letter
    depends on the fonts installed (Sarabun did, the Linux Thai fonts do not),
    so the test above is the one that fails without the fix."""
    font = _system_font_other_than(_reloaded_default_family())
    first = _rendered(font)
    assert skia_paint.can_paint(first)
    _paint(_rendered(font))  # a font's first layout sits 1/64 px off; see test_skia_app_fonts
    assert np.array_equal(_paint(first), _paint(_reloaded(first)))
