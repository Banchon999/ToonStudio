import logging

import numpy as np

from ..utils.textblock import TextBlock
from ..utils.thai_speech import check_speech, targets_thai
from ..utils.translator_utils import join_translation_line_breaks
from .base import LLMTranslation
from .factory import TranslationFactory

logger = logging.getLogger(__name__)


class Translator:
    """
    Main translator class that orchestrates the translation process.
    
    Supports multiple translation engines including:
    - Traditional translators (e.g Google, Microsoft, DeepL, Yandex)
    - LLM-based translators (e.g GPT, Claude, Gemini, Deepseek, Custom)
    """
    
    def __init__(self, main_page, source_lang: str = "", target_lang: str = ""):
        """
        Initialize translator with settings and languages.
        
        Args:
            main_page: Main application page with settings
            source_lang: Source language name (localized)
            target_lang: Target language name (localized)
        """
        self.main_page = main_page
        self.settings = main_page.settings_page
        
        self.translator_key = self._get_translator_key(self.settings.get_tool_selection('translator'))
        
        self.source_lang = source_lang
        self.source_lang_en = self._get_english_lang(main_page, self.source_lang)
        self.target_lang = target_lang
        self.target_lang_en = self._get_english_lang(main_page, self.target_lang)
        
        # Create appropriate engine using factory
        self.engine = TranslationFactory.create_engine(
            self.settings,
            self.source_lang_en,
            self.target_lang_en,
            self.translator_key
        )
        
        # Track engine type for method dispatching
        self.is_llm_engine = isinstance(self.engine, LLMTranslation)
    
    def _get_translator_key(self, localized_translator: str) -> str:
        """
        Map localized translator names to standard keys.
        
        Args:
            localized_translator: Translator name in UI language
            
        Returns:
            Standard translator key
        """
        translator_map = {
            self.settings.ui.tr("Custom"): "Custom",
            self.settings.ui.tr("OpenRouter"): "OpenRouter",
            self.settings.ui.tr("Deepseek"): "Deepseek",
            self.settings.ui.tr("GPT-4.1"): "GPT-4.1",
            self.settings.ui.tr("GPT-4.1-mini"): "GPT-4.1-mini",
            self.settings.ui.tr("Claude-4.6-Sonnet"): "Claude-4.6-Sonnet",
            self.settings.ui.tr("Claude-4.5-Haiku"): "Claude-4.5-Haiku",
            self.settings.ui.tr("Gemini-3.1-Flash-Lite"): "Gemini-3.1-Flash-Lite",
            self.settings.ui.tr("Gemini-2.5-Pro"): "Gemini-2.5-Pro",
            self.settings.ui.tr("Microsoft Translator"): "Microsoft Translator",
            self.settings.ui.tr("DeepL"): "DeepL",
            self.settings.ui.tr("Yandex"): "Yandex"
        }
        return translator_map.get(localized_translator, localized_translator)
    
    def _get_english_lang(self, main_page, translated_lang: str) -> str:
        """
        Get English language name from localized language name.
        
        Args:
            main_page: Main application page with language mapping
            translated_lang: Language name in UI language
            
        Returns:
            Language name in English
        """
        return main_page.lang_mapping.get(translated_lang, translated_lang)
    
    def translate(self, blk_list: list[TextBlock], image: np.ndarray = None, extra_context: str = "") -> list[TextBlock]:
        """
        Translate text in text blocks using the configured translation engine.
        
        Args:
            blk_list: List of TextBlock objects to translate
            image: Image as numpy array (for context in LLM translators)
            extra_context: Additional context information for translation
            
        Returns:
            List of updated TextBlock objects with translations
        """
        if self.is_llm_engine:
            # LLM translators need image and extra context
            self.engine.series_setting = self._series_setting()
            result = self.engine.translate(blk_list, image, extra_context)
            self._enforce_glossary(result if result is not None else blk_list, image, extra_context)
        else:
            # Text-based translators only need the text blocks
            result = self.engine.translate(blk_list)
        # Every engine, every run mode: a translation reaches the renderer as
        # running text, which it wraps to the bubble itself.
        join_translation_line_breaks(result if result is not None else blk_list)
        return result

    def _enforce_glossary(self, blk_list: list[TextBlock], image, extra_context: str) -> int:
        """Ask once more for blocks whose translation left out a glossary term.

        A name translated its own way on one page and the glossary's way on
        the next is what readers notice ("the name keeps changing"), and the
        check after translation only warned. The failing blocks are sent
        again alone, each with the terms it must contain spelled out; a new
        translation is kept only where it now has them. Returns how many
        blocks were fixed. Never fatal: the first translation stands.
        """
        try:
            manager = self.settings.ui.glossary_page.manager
        except AttributeError:
            return 0
        if manager is None or not hasattr(self.engine, "retranslate_with_terms"):
            return 0
        try:
            issues = manager.check_translation(blk_list)
        except Exception:  # noqa: BLE001 - a check must never stop a translation
            logger.exception("Glossary check failed")
            return 0
        if not issues:
            return 0
        required: dict[int, list[tuple[str, str]]] = {}
        for issue in issues:
            pair = (issue.seen_as or issue.source_term, issue.expected)
            if pair not in required.setdefault(issue.block_index, []):
                required[issue.block_index].append(pair)
        indexes = sorted(required)
        subset = [blk_list[i] for i in indexes]
        before = [(b.translation, getattr(b, "speaker", ""), getattr(b, "speaker_gender", "")) for b in subset]
        logger.info("Asking again for %d block(s) that left out glossary terms", len(subset))
        try:
            self.engine.retranslate_with_terms(subset, [required[i] for i in indexes], image, extra_context)
        except Exception as e:  # noqa: BLE001
            logger.warning("Asking again for glossary terms failed: %s", e)
            for blk, (t, sp, g) in zip(subset, before):
                blk.translation, blk.speaker, blk.speaker_gender = t, sp, g
            return 0
        still = {issue.block_index for issue in manager.check_translation(subset)}
        fixed = 0
        for i, (blk, (t, sp, g)) in enumerate(zip(subset, before)):
            if i in still or not (blk.translation or "").strip():
                blk.translation, blk.speaker, blk.speaker_gender = t, sp, g
            else:
                fixed += 1
        if fixed:
            logger.info("Glossary terms put back in %d block(s)", fixed)
        return fixed

    def _series_setting(self) -> str:
        """The glossary profile's setting, "auto" when there is none."""
        try:
            return self.settings.ui.glossary_page.manager.setting or "auto"
        except AttributeError:
            return "auto"

    def check_glossary(self, blk_list: list[TextBlock]) -> list:
        """What is wrong with the translation of blk_list, as warnings.

        GlossaryIssues for terms the translation left out — only for LLM
        engines, which are the ones handed the glossary; checking a DeepL
        result against terms it never saw would only produce noise. Into Thai,
        also SpeechIssues for blocks whose ครับ/ค่ะ contradict each other or
        the speaker's self-pronoun, whatever engine wrote them: that is wrong
        whoever said the line.
        Run it on the blocks as they finally stand, after any cache hit, so a
        page served from cache is checked the same as one just translated.
        """
        issues: list = []
        if self.is_llm_engine:
            try:
                manager = self.settings.ui.glossary_page.manager
            except AttributeError:
                manager = None
            if manager is not None:
                issues = manager.check_translation(blk_list)
            for issue in issues:
                logger.warning(
                    "Translation ignored glossary: %r (seen as %r) should be %r",
                    issue.source_term, issue.seen_as, issue.expected,
                )
        if targets_thai(getattr(self, "target_lang_en", "")):
            # Through the class: check_glossary is also borrowed unbound.
            speech = check_speech(blk_list, Translator._series_setting(self))
            for issue in speech:
                logger.warning("Mismatched Thai speech markers (%s): %r", issue.reason, issue.seen_as)
            issues = issues + speech
        return issues
