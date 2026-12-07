import json
from concurrent.futures import ThreadPoolExecutor
import logging

import numpy as np
import requests

from .base import OCREngine
from ..utils.textblock import TextBlock
from .crop_utils import llm_ocr_bounds
from ..utils.translator_utils import MODEL_MAP, ReplyParseError, parse_reply_json

logger = logging.getLogger(__name__)

#: Crops read in one request. One request per block was ~1.5 s each, ~22 s
#: for a 15-block page (docs/performance-notes.md); the Pure Chrome extension
#: sends six crops at a time, numbered, and asks for a JSON answer.
OCR_BATCH = 6
#: Batch requests in flight at once (a page of 32 blocks is 6 batches).
OCR_CONCURRENCY = 3

PROMPT_ONE = "Write out the text in this image. Do NOT Translate. Do not write anything else"


def batch_prompt(count: int) -> str:
    keys = ", ".join(f'"block_{i}": "..."' for i in range(min(count, 2)))
    return (
        f"You get {count} images, cut from a comic page and numbered block_0 to block_{count - 1}. "
        "For EACH image write out the text in it exactly as written. Do NOT translate, do not "
        "describe the picture, do not correct spelling; if an image has no text, give \"\". "
        "Each image is separate — never move words from one image to another. "
        f"Reply with JSON only, one key per image: {{{keys}{', ...' if count > 2 else ''}}}"
    )


class GPTOCR(OCREngine):
    """OCR engine using GPT vision capabilities via direct REST API calls."""

    #: OpenAI renamed this parameter; OpenAI-compatible services that are not
    #: OpenAI mostly did not, so subclasses override it.
    MAX_TOKENS_PARAM = "max_completion_tokens"

    def __init__(self):
        self.api_key = None
        self.expansion_percentage = 0
        self.model = None
        self.api_base_url = 'https://api.openai.com/v1/chat/completions'
        self.max_tokens = 5000
        
    def initialize(self, api_key: str, model: str = 'GPT-4.1-mini', 
                  expansion_percentage: int = 0) -> None:
        """
        Initialize the GPT OCR with API key and parameters.
        
        Args:
            api_key: OpenAI API key for authentication
            model: GPT model to use for OCR (defaults to gpt-4o)
            expansion_percentage: Percentage to expand text bounding boxes
        """
        self.api_key = api_key
        self.model = MODEL_MAP.get(model)
        self.expansion_percentage = expansion_percentage
        
    def process_image(self, img: np.ndarray, blk_list: list[TextBlock]) -> list[TextBlock]:
        """
        Process an image with GPT-based OCR by processing individual text regions.
        
        Args:
            img: Input image as numpy array
            blk_list: List of TextBlock objects to update with OCR text
            
        Returns:
            List of updated TextBlock objects with recognized text
        """
        crops: list[tuple[TextBlock, str]] = []
        for blk in blk_list:
            bounds = llm_ocr_bounds(
                img, blk, blk_list, self.expansion_percentage,
                getattr(self, "min_expansion_px", 0),
            )
            if bounds is None:
                continue
            x1, y1, x2, y2 = bounds
            if x1 < x2 and y1 < y2 and x1 >= 0 and y1 >= 0 and x2 <= img.shape[1] and y2 <= img.shape[0]:
                crops.append((blk, self.encode_image(img[y1:y2, x1:x2])))

        batch = max(1, int(getattr(self, "batch_size", OCR_BATCH) or 1))
        groups = [crops[start:start + batch] for start in range(0, len(crops), batch)]

        def read(group):
            texts = self._get_gpt_ocr_batch([b64 for _, b64 in group]) if len(group) > 1 else None
            for i, (blk, b64) in enumerate(group):
                text = texts.get(i) if texts is not None else None
                # A crop the batch answer left out is read on its own.
                blk.text = text if text is not None else self._get_gpt_ocr(b64)

        workers = max(1, min(int(getattr(self, "concurrency", OCR_CONCURRENCY) or 1), len(groups)))
        if workers == 1:
            for group in groups:
                read(group)
        else:
            # The requests wait on the network, not the CPU: several in flight
            # at once. Each group writes only its own blocks.
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for future in [pool.submit(read, group) for group in groups]:
                    future.result()
        return blk_list

    def _post(self, content: list, max_tokens: int) -> str | None:
        """The reply's text, or None after printing why there is none."""
        if not self.api_key:
            raise ValueError("API key not initialized. Call initialize() first.")
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            self.MAX_TOKENS_PARAM: max_tokens,
        }
        response = requests.post(
            self.api_base_url,
            headers=self.request_headers(),
            data=json.dumps(payload),
            timeout=max(20, getattr(self, "timeout", 20)),
        )
        if response.status_code == 200:
            return response.json()['choices'][0]['message']['content'] or ""
        print(f"API error: {response.status_code} {response.text}")
        return None

    def _get_gpt_ocr_batch(self, images: list[str]) -> dict[int, str] | None:
        """Several crops read in one request: {index: text}, or None.

        None (a refused request or an unreadable reply) sends every crop of
        the group to the one-at-a-time request instead; an index missing
        from the reply sends just that crop.
        """
        content: list = [{"type": "text", "text": batch_prompt(len(images))}]
        for i, b64 in enumerate(images):
            content.append({"type": "text", "text": f"block_{i}:"})
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        try:
            reply = self._post(content, self.max_tokens)
        except requests.RequestException as e:
            logger.warning("Batched OCR request failed (%s); reading the crops one at a time", e)
            return None
        if reply is None:
            return None
        try:
            parsed = parse_reply_json(reply)
        except ReplyParseError as e:
            logger.warning("Batched OCR reply could not be read (%s); reading the crops one at a time", e)
            return None
        out: dict[int, str] = {}
        for i in range(len(images)):
            value = parsed.get(f"block_{i}", parsed.get(str(i)))
            if isinstance(value, dict):
                value = value.get("text", "")
            if isinstance(value, str):
                out[i] = " ".join(value.split("\n")).strip() if "\n" in value else value.strip()
        return out

    def request_headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    def _get_gpt_ocr(self, base64_image: str) -> str:
        """
        Get OCR result from GPT model using direct REST API call.
        
        Args:
            base64_image: Base64 encoded image
            
        Returns:
            OCR result text
        """
        text = self._post([
            {"type": "text", "text": PROMPT_ONE},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}},
        ], self.max_tokens)
        if text is None:
            return ""
        # Replace newlines with spaces
        return text.replace('\n', ' ') if '\n' in text else text
