"""The Text panel's ครับ ⇄ ค่ะ button gives the line to the other gender,
as one edit of the translation box (so it reaches the item like typing)."""

import types

from PySide6 import QtWidgets

from app.controllers.text import TextController


def _controller(text, setting="auto"):
    edit = QtWidgets.QTextEdit()
    edit.setPlainText(text)
    manager = types.SimpleNamespace(setting=setting)
    main = types.SimpleNamespace(
        t_text_edit=edit,
        settings_page=types.SimpleNamespace(ui=types.SimpleNamespace(
            glossary_page=types.SimpleNamespace(manager=manager))))
    ctrl = TextController.__new__(TextController)
    ctrl.main = main
    return ctrl, edit


def test_the_button_swaps_the_line_in_one_edit(qapp):
    ctrl, edit = _controller("ผมไปก่อนนะครับ")
    changes = []
    edit.textChanged.connect(lambda: changes.append(edit.toPlainText()))
    ctrl.swap_polite_particles()
    assert edit.toPlainText() == "ฉันไปก่อนนะคะ"
    edit.undo()
    assert edit.toPlainText() == "ผมไปก่อนนะครับ"


def test_a_line_with_nothing_to_swap_is_left_alone(qapp):
    ctrl, edit = _controller("ไปกันเถอะ")
    changes = []
    edit.textChanged.connect(lambda: changes.append(1))
    ctrl.swap_polite_particles()
    assert changes == [] and edit.toPlainText() == "ไปกันเถอะ"


def test_the_series_setting_is_followed(qapp):
    ctrl, edit = _controller("ข้าไปขอรับ", "historical")
    ctrl.swap_polite_particles()
    assert edit.toPlainText() == "ข้าไปเจ้าค่ะ"
