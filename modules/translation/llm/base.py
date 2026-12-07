import logging
from typing import Any
import numpy as np
from abc import abstractmethod
import base64
import imkit as imk

from ..base import LLMTranslation
from ...utils.textblock import TextBlock
from ...utils.api_errors import APIError
from ...utils.translator_utils import ReplyParseError, get_raw_text, set_texts_from_json

logger = logging.getLogger(__name__)

def build_user_prompt(raw_text: str, extra_context: str = "") -> str:
    """The user message for an LLM translation.

    The context (which carries the glossary) comes after the request for
    natural wording, right before the text: the last instruction the model
    reads is the one it weighs most, and the glossary has to win when the two
    disagree. It used to come first, and a term's fixed translation lost to
    "sound natural" often enough to be the complaint.
    """
    parts = ["Make the translation sound as natural as possible."]
    if extra_context and extra_context.strip():
        parts.append(extra_context.strip())
    parts.append(f"Translate this:\n{raw_text}")
    return "\n\n".join(parts)


#: Sampling temperature for translation requests (the OpenAI scale; Claude's
#: engine halves it for Anthropic's 0–1 scale). It was 1.0, which gave the
#: same page a different wording on every run — a name, a particle or a line
#: changing between runs is exactly what a reader notices across pages.
#: NovelTrans measured cross-run agreement going from 57% to 84–90% at 0.3.
TRANSLATION_TEMPERATURE = 0.3


class BaseLLMTranslation(LLMTranslation):
    """Base class for LLM-based translation engines with shared functionality."""

    def get_system_prompt(self, source_lang: str, target_lang: str) -> str:
        # Use the user's active prompt preset (manga/manhwa/webtoon/custom).
        from ...utils.prompts import PromptManager
        return PromptManager.instance().build_system_prompt(source_lang, target_lang, getattr(self, "series_setting", "auto"))
    
    def __init__(self):
        self.source_lang = None
        self.target_lang = None
        self.api_key = None
        self.api_url = None
        self.model = None
        self.img_as_llm_input = False
        self.temperature = None
        self.top_p = None
        self.max_tokens = None
        self.timeout = 30  
        # The glossary profile's setting (thai_speech.SETTINGS), set by
        # Translator before each page: the Thai register the rules ask for.
        self.series_setting = "auto"
    
    def initialize(self, settings: Any, source_lang: str, target_lang: str, **kwargs) -> None:
        """
        Initialize the LLM translation engine.
        
        Args:
            settings: Settings object with credentials
            source_lang: Source language name
            target_lang: Target language name
            **kwargs: Engine-specific initialization parameters
        """
        llm_settings = settings.get_llm_settings()
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.img_as_llm_input = llm_settings.get('image_input_enabled', True)
        self.temperature = TRANSLATION_TEMPERATURE
        self.top_p = 0.95
        self.max_tokens = 5000
        
    def translate(self, blk_list: list[TextBlock], image: np.ndarray, extra_context: str) -> list[TextBlock]:
        """
        Translate text blocks using LLM.
        
        Args:
            blk_list: List of TextBlock objects to translate
            image: Image as numpy array
            extra_context: Additional context information for translation
            
        Returns:
            List of updated TextBlock objects with translations
        """
        entire_raw_text = get_raw_text(blk_list)
        system_prompt = self.get_system_prompt(self.source_lang, self.target_lang)
        user_prompt = build_user_prompt(entire_raw_text, extra_context)
        
        entire_translated_text = self._perform_translation(user_prompt, system_prompt, image)
        try:
            missed = set_texts_from_json(blk_list, entire_translated_text)
        except ReplyParseError as first:
            # A reply that cannot be read even after repair is asked for once
            # more; it was a traceback dialog before ("Expecting ',' delimiter").
            logger.warning("Translation reply could not be read (%s); asking again", first)
            entire_translated_text = self._perform_translation(user_prompt, system_prompt, image)
            try:
                missed = set_texts_from_json(blk_list, entire_translated_text)
            except ReplyParseError as second:
                raise APIError.bad_reply(
                    getattr(self, "PROVIDER", "") or type(self).__name__,
                    getattr(self, "model", "") or "",
                    str(second),
                ) from second
        if missed:
            self._translate_missed([blk_list[i] for i in missed], system_prompt, image, extra_context)
        return blk_list

    def _translate_missed(self, missed: list[TextBlock], system_prompt: str,
                          image: np.ndarray, extra_context: str) -> None:
        """Ask once more for the blocks a reply skipped or left empty.

        Only those blocks, with the same glossary and page; a block still
        empty afterwards stays empty, and a failure here never loses the
        blocks that were translated.
        """
        logger.warning("The reply left %d block(s) untranslated; asking for them again", len(missed))
        before = [blk.translation for blk in missed]
        for blk in missed:
            blk.translation = ""
        prompt = build_user_prompt(get_raw_text(missed), extra_context)
        try:
            still = set_texts_from_json(missed, self._perform_translation(prompt, system_prompt, image))
        except Exception as e:  # noqa: BLE001 - the rest of the page is already done
            logger.warning("Asking again for skipped blocks failed: %s", e)
            for blk, old in zip(missed, before):
                blk.translation = old
            return
        if still:
            logger.warning("%d block(s) are still untranslated after asking again", len(still))

    def retranslate_with_terms(self, blocks: list[TextBlock], required: list[list[tuple[str, str]]],
                               image: np.ndarray, extra_context: str) -> None:
        """Translate blocks again, telling each which terms it must write as given.

        `required[i]` holds (source as seen, expected translation) pairs for
        blocks[i]. Called by Translator for blocks whose first translation
        left a glossary term out; the caller decides what to keep.
        """
        system_prompt = self.get_system_prompt(self.source_lang, self.target_lang)
        lines = [
            "GLOSSARY CORRECTION: these blocks were translated without the glossary's fixed "
            "translations. Translate them again, and in each block write every term listed for it "
            "EXACTLY as given — the same name on every page is what keeps a reader with the story:",
        ]
        for i, pairs in enumerate(required):
            lines.append(f"block_{i}: " + "; ".join(f"«{src}» → «{dst}»" for src, dst in pairs))
        context = "\n\n".join(p for p in (extra_context, "\n".join(lines)) if p and p.strip())
        prompt = build_user_prompt(get_raw_text(blocks), context)
        set_texts_from_json(blocks, self._perform_translation(prompt, system_prompt, image))

    @abstractmethod
    def _perform_translation(self, user_prompt: str, system_prompt: str, image: np.ndarray) -> str:
        """
        Perform translation using specific LLM.
        
        Args:
            user_prompt: User prompt for LLM
            system_prompt: System prompt for LLM
            image: Image as numpy array
            
        Returns:
            Translated JSON text
        """
        pass

    def encode_image(self, image: np.ndarray, ext=".jpg"):
        """
        Encode CV2/numpy image directly to base64 string using cv2.imencode.
        
        Args:
            image: Numpy array representing the image
            ext: Extension/format to encode the image as (".png" by default for higher quality)
                
        Returns:
            Tuple of (Base64 encoded string, mime_type)
        """
        # Direct encoding from numpy/cv2 format to bytes
        buffer = imk.encode_image(image, ext.lstrip('.'))
        
        # Convert to base64
        img_str = base64.b64encode(buffer).decode('utf-8')
        
        # Map extension to mime type
        mime_types = {
            ".jpg": "image/jpeg", 
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp"
        }
        mime_type = mime_types.get(ext.lower(), f"image/{ext[1:].lower()}")
        
        return img_str, mime_type