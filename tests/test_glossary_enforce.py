"""A block whose translation left out a glossary term is translated again,
told the term, and kept only if it now has it — names stay the same from
page to page instead of only being warned about."""

import json
import types

from modules.translation.llm.base import BaseLLMTranslation
from modules.translation.processor import Translator
from modules.utils.glossary import GlossaryEntry, GlossaryManager
from modules.utils.textblock import TextBlock


class Model(BaseLLMTranslation):
    def __init__(self, replies):
        super().__init__()
        self.replies, self.prompts = list(replies), []
        self.source_lang, self.target_lang = "Korean", "Thai"

    def get_system_prompt(self, source_lang, target_lang):
        return ""

    def _perform_translation(self, user_prompt, system_prompt, image):
        self.prompts.append(user_prompt)
        return self.replies.pop(0)


def _translator(tmp_path, replies):
    manager = GlossaryManager(str(tmp_path))
    manager.entries = [GlossaryEntry("한도윤", "ฮันโดยุน", "character", "male")]
    t = Translator.__new__(Translator)
    t.engine = Model(replies)
    t.is_llm_engine = True
    t.target_lang_en = "Thai"
    t.settings = types.SimpleNamespace(ui=types.SimpleNamespace(
        glossary_page=types.SimpleNamespace(manager=manager)))
    return t


def _blocks(*texts):
    out = []
    for text in texts:
        blk = TextBlock(text_bbox=[0, 0, 10, 10])
        blk.text = text
        out.append(blk)
    return out


def _reply(*values):
    return json.dumps({f"block_{i}": v for i, v in enumerate(values)}, ensure_ascii=False)


def test_a_block_that_dropped_the_name_is_asked_again_with_it(tmp_path):
    t = _translator(tmp_path, [_reply("ไปกันเถอะ", "ฮันโดอุน มาแล้ว"), _reply("ฮันโดยุน มาแล้ว")])
    blocks = _blocks("가자", "한도윤 왔다")
    t.translate(blocks, None, "")
    assert [b.translation for b in blocks] == ["ไปกันเถอะ", "ฮันโดยุน มาแล้ว"]
    retry = t.engine.prompts[1]
    assert "«한도윤» → «ฮันโดยุน»" in retry and "가자" not in retry


def test_a_retry_that_still_misses_keeps_the_first_translation(tmp_path):
    t = _translator(tmp_path, [_reply("โดอุนมาแล้ว"), _reply("คนนั้นมาแล้ว")])
    blocks = _blocks("한도윤 왔다")
    t.translate(blocks, None, "")
    assert blocks[0].translation == "โดอุนมาแล้ว"


def test_a_failed_retry_keeps_the_first_translation(tmp_path):
    t = _translator(tmp_path, [_reply("โดอุนมาแล้ว")])   # no reply left: the retry raises
    blocks = _blocks("한도윤 왔다")
    t.translate(blocks, None, "")
    assert blocks[0].translation == "โดอุนมาแล้ว"


def test_a_translation_that_follows_the_glossary_is_one_request(tmp_path):
    t = _translator(tmp_path, [_reply("ฮันโดยุนมาแล้ว")])
    t.translate(_blocks("한도윤 왔다"), None, "")
    assert len(t.engine.prompts) == 1


def test_a_disabled_glossary_asks_nothing_more(tmp_path):
    t = _translator(tmp_path, [_reply("โดอุนมาแล้ว")])
    t.settings.ui.glossary_page.manager.enabled = False
    t.translate(_blocks("한도윤 왔다"), None, "")
    assert len(t.engine.prompts) == 1
