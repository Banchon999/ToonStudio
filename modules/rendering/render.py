import logging

import numpy as np
from typing import Tuple, List

from PIL import Image, ImageFont, ImageDraw

from core.enums import Alignment, LayoutDirection
from core.text_measure import TextStyle, get_measurer

from .hyphen_textwrap import wrap as hyphen_wrap
from modules.utils.textblock import TextBlock
from modules.utils.textblock import adjust_blks_size
from modules.detection.utils.geometry import shrink_bbox
from modules.utils.language_utils import get_language_code, is_no_space_lang

from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

@dataclass
class TextRenderingSettings:
    alignment_id: int
    font_family: str
    min_font_size: int
    max_font_size: int
    color: str
    upper_case: bool
    outline: bool
    outline_color: str
    outline_width: str
    bold: bool
    italic: bool
    underline: bool
    line_spacing: str
    direction: LayoutDirection
    # Optional per-text-type fonts; empty string falls back to font_family
    bubble_font_family: str = ""
    free_font_family: str = ""
    # Default text preset per text_class ("text_bubble" / "text_free"), a
    # modules.utils.text_presets.TextPreset or absent. Only its look is applied
    # to new text (text_presets.LOOK_FIELDS): the fit already happened.
    default_presets: dict = field(default_factory=dict)
    # Font size range taken from the original lettering instead of the fixed
    # min/max above (font_size_range); the fixed range is the fallback.
    auto_font_size: bool = True


def default_preset_for(render_settings: TextRenderingSettings, blk):
    """The default preset for a block's text class, or None."""
    presets = getattr(render_settings, "default_presets", None) or {}
    return presets.get(getattr(blk, "text_class", "") or "text_free") if presets else None


def font_family_for_block(render_settings: TextRenderingSettings, blk) -> str:
    """Pick the font for a block: speech bubbles and free text (SFX,
    narration) can use different fonts, falling back to the main font."""
    if getattr(blk, "text_class", "") == "text_bubble":
        return render_settings.bubble_font_family or render_settings.font_family
    return render_settings.free_font_family or render_settings.font_family

def array_to_pil(rgb_image: np.ndarray):
    # Image is already in RGB format, just convert to PIL
    pil_image = Image.fromarray(rgb_image)
    return pil_image

def pil_to_array(pil_image: Image):
    # Convert the PIL image to a numpy array (already in RGB)
    numpy_image = np.array(pil_image)
    return numpy_image

def is_vertical_language_code(lang_code: str | None) -> bool:
    """Return True if the language code should use vertical layout.

    Currently treats Japanese and simplified/traditional Chinese as
    vertical-capable languages.
    """
    if not lang_code:
        return False
    code = lang_code.lower()
    return code in {"zh-cn", "zh-tw", "ja"}

def is_vertical_block(blk, lang_code: str | None) -> bool:
    """Return True if this block should be rendered vertically.

    A block is considered vertical when its direction flag is "vertical"
    and the target language code is one of the vertical-capable ones.
    """
    return getattr(blk, "direction", "") == "vertical" and is_vertical_language_code(lang_code)

def _split_at_fitting_hyphen(
    current_line: str,
    word: str,
    measure_side,
    max_side: float,
) -> Tuple[str, str] | None:
    """Return the longest hyphen-preserving split that fits, if any."""

    best_split = None
    for idx, char in enumerate(word):
        if char != "-" or idx <= 0 or idx >= len(word) - 1:
            continue
        prefix = word[: idx + 1]
        candidate = prefix if not current_line else f"{current_line} {prefix}"
        if measure_side(candidate) <= max_side:
            best_split = (prefix, word[idx + 1 :])
    return best_split

def _wrap_text_greedily(text: str, measure_side, max_side: float) -> str:
    """Greedy wrapping that only splits inside words at existing hyphens."""

    words = text.split()
    lines: List[str] = []

    while words:
        line = ""
        while words:
            next_word = words[0]
            candidate = next_word if not line else f"{line} {next_word}"
            if measure_side(candidate) <= max_side:
                line = candidate
                words.pop(0)
                continue

            hyphen_split = _split_at_fitting_hyphen(line, next_word, measure_side, max_side)
            if hyphen_split is not None:
                prefix, suffix = hyphen_split
                line = prefix if not line else f"{line} {prefix}"
                words[0] = suffix
                break

            if line:
                break

            line = words.pop(0)
            break

        lines.append(line)

    return "\n".join(lines)

# Thai marks that must stay attached to the preceding character when breaking
# lines: above/below vowels, tone marks, thanthakhat, nikhahit, and sara am.
_THAI_ATTACHED_MARKS = frozenset(
    "ัำิีึืฺุู"
    "็่้๊๋์ํ๎"
)
# Leading vowels (เ แ โ ใ ไ) must never be separated from the character after them.
_THAI_LEADING_VOWELS = frozenset("เแโใไ")


def _contains_thai(text: str) -> bool:
    return any("฀" <= char <= "๿" for char in text)


def _thai_safe_clusters(text: str) -> List[str]:
    """Split text into the smallest chunks that are safe to break between:
    combining marks stay with their base and leading vowels stay with the
    next character."""
    clusters: List[str] = []
    for char in text:
        if clusters and (
            char in _THAI_ATTACHED_MARKS
            or clusters[-1][-1] in _THAI_LEADING_VOWELS
        ):
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


#: How Thai is cut into words for wrapping: pythainlp's dictionary (the
#: default) or ICU's word breaker — the one JavaScript's Intl.Segmenter and
#: browsers use. They disagree on about half of all lines (measured on 84 from
#: this repository: ICU splits เหรอ, ประเทศ, ปกติ that pythainlp keeps whole,
#: and keeps some phrases whole that pythainlp splits), and the owner found
#: ICU's wrapping better on their pages, so it is a choice in Settings.
PYTHAINLP = "pythainlp"
ICU = "icu"
THAI_SEGMENTERS = (PYTHAINLP, ICU)
_thai_segmenter = PYTHAINLP


def icu_available() -> bool:
    """Whether ICU word breaking can be used here (icu4py importable)."""
    import importlib.util

    return importlib.util.find_spec("icu4py") is not None


def set_thai_segmenter(name: str) -> None:
    """Choose how Thai is cut into words; an unknown name means the default."""
    global _thai_segmenter
    _thai_segmenter = name if name in THAI_SEGMENTERS else PYTHAINLP


def thai_segmenter() -> str:
    return _thai_segmenter


def icu_words(text: str) -> List[str]:
    """``text`` cut at ICU's Thai word boundaries, spaces kept as tokens."""
    from icu4py.breakers import WordBreaker
    from icu4py.locale import Locale

    return [text[a:b] for a, b in WordBreaker(text, Locale("th")).segments() if b > a]


def _thai_words(paragraph: str) -> List[str]:
    if _thai_segmenter == ICU:
        try:
            return icu_words(paragraph)
        except Exception:
            # Missing or broken: pythainlp below, as if never chosen.
            logger.warning("ICU word breaking unavailable; using pythainlp", exc_info=True)
    from pythainlp import word_tokenize  # optional dependency
    return [token for token in word_tokenize(paragraph, keep_whitespace=True) if token]


def _segment_no_space_paragraph(paragraph: str) -> List[str]:
    """Split a paragraph into wrap tokens for languages without word spaces.

    Thai keeps its spaces (they separate phrases/sentences) and prefers
    dictionary word boundaries — pythainlp's, or ICU's when chosen
    (``set_thai_segmenter``) — falling back to break-safe character clusters.
    Chinese/Japanese keep the previous behavior: one character per token with
    spaces dropped.
    """
    if _contains_thai(paragraph):
        try:
            tokens = _thai_words(paragraph)
        except Exception:
            tokens = _thai_safe_clusters(paragraph)
        return _attach_punctuation(tokens)
    return [char for char in paragraph if char != " "]


#: Marks that open what follows them and so never end a line.
_OPENING_PUNCTUATION = set("([{“‘«「『（")
#: Marks that end what comes before them and so never start a line.
_CLOSING_PUNCTUATION = set(".,!?…:;)]}\"'”’»」』）、。！？～~-")


def _attach_punctuation(tokens: List[str]) -> List[str]:
    """Glue punctuation-only tokens to the word they belong to.

    The tokenizer returns "...", "!" and "?" as words of their own, so the
    greedy wrap could start a line with them — a bubble ending in a line that
    says only "...". Closing marks join the word before them, opening marks
    the word after.
    """
    out: List[str] = []
    pending = ""          # opening marks waiting for the word they open
    for token in tokens:
        if token and all(c in _OPENING_PUNCTUATION for c in token):
            pending += token
            continue
        if pending and not token.isspace():
            token, pending = pending + token, ""
        if out and not out[-1].isspace() and token and all(c in _CLOSING_PUNCTUATION for c in token):
            out[-1] += token
        else:
            if pending:            # an opening mark followed by a space keeps its place
                out.append(pending)
                pending = ""
            out.append(token)
    if pending:
        out.append(pending)
    return out


def _segment_no_space_text(text: str) -> List[List[str]]:
    """Pre-segment every paragraph of text once.

    pyside_word_wrap tries multiple font sizes via binary search, and line
    fitting doesn't change how text tokenizes (only how much fits per line).
    Segmenting once and reusing it across that search avoids re-running
    dictionary-based tokenization (pythainlp for Thai) on every candidate
    font size.
    """
    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return [_segment_no_space_paragraph(paragraph) for paragraph in paragraphs]


def _wrap_no_space_text_greedily(segmented_paragraphs: List[List[str]], measure_side, max_side: float) -> str:
    """Greedy wrapping for languages that do not rely on spaces between words.

    Takes paragraphs pre-tokenized by _segment_no_space_text.
    """
    wrapped_paragraphs: List[str] = []

    for tokens in segmented_paragraphs:
        if not tokens:
            wrapped_paragraphs.append("")
            continue

        lines: List[str] = []
        line = ""

        def break_line():
            nonlocal line
            stripped = line.rstrip()
            if stripped:
                lines.append(stripped)
            line = ""

        for token in tokens:
            candidate = f"{line}{token}"
            # Note: unlike the inner piece-placement loop below, an empty
            # `line` does NOT unconditionally accept the token here — a
            # dictionary-tokenized word (e.g. from pythainlp) can itself be
            # longer than max_side and must go through cluster-splitting
            # rather than overflow the line.
            if measure_side(candidate) <= max_side:
                line = candidate
                continue

            # A whole token (e.g. a segmented Thai word) doesn't fit on a
            # fresh line either: fall back to break-safe clusters within it.
            pieces = (
                _thai_safe_clusters(token)
                if len(token) > 1 and measure_side(token) > max_side
                else [token]
            )
            break_line()
            for piece in pieces:
                candidate = f"{line}{piece}"
                if not line or measure_side(candidate) <= max_side:
                    line = candidate
                else:
                    break_line()
                    line = piece
            line = line.lstrip()

        break_line()
        wrapped_paragraphs.append("\n".join(lines))

    return "\n".join(wrapped_paragraphs)

# --- Balanced wrapping -------------------------------------------------------
#
# The greedy wraps above fill each line as far as it goes, which in a speech
# bubble leaves the last line holding one word ("…เข้าไปไม่ได้ / แน่") and,
# for Thai, breaks wherever the tokenizer happened to cut — inside a name it
# does not know ("ไค / รทอน"), between a word and its particle
# ("อรุณสวัสดิ์ / ค่ะ"), or past a space a reader would have broken at. Seen on
# real webtoon pages rendered by the app. The balanced wrap chooses all the
# breaks of a paragraph together (least squared slack, so lines come out even)
# and prices each break: a space is free, a word boundary costs a little, and
# boundaries that should not be broken are glued before it starts.

#: Thai sentence-final particles: they end what precedes them and never begin a line.
_THAI_PARTICLES = frozenset(
    ("ค่ะ", "คะ", "ครับ", "คับ", "ขา", "นะ", "น่ะ", "นะคะ", "นะครับ", "จ้ะ", "จ้า", "จ๊ะ",
     "ล่ะ", "สิ", "ซิ", "เถอะ", "หรอก", "ฮะ", "เหรอ", "หรือเปล่า", "ๆ")
)
#: Words that open the clause after them, so a line may start with them but never end on one.
_THAI_LEADERS = frozenset(("ก็", "และ", "แต่", "ซึ่ง", "หรือ"))
#: A token this short and this rare is a piece of a word pythainlp did not
#: know (a name: "ไครทอน" comes back as ไค|รท|อน), not a word of its own.
_THAI_FRAGMENT_MAX_LEN = 2
_THAI_FRAGMENT_MAX_FREQ = 3000
#: Costs, in units of (slack / line width)². A space break is free.
_BREAK_IN_WORDS = 0.1       # between two Thai words with no space
_BREAK_IN_WORD = 1.0        # inside a word too long for any line
_LINE_COST = 0.05           # each line, so a fit never uses more lines than it needs

_thai_freqs: dict | None = None


def _thai_word_freqs() -> dict:
    global _thai_freqs
    if _thai_freqs is None:
        try:
            from pythainlp.corpus import tnc
            _thai_freqs = dict(tnc.word_freqs())
        except Exception:
            _thai_freqs = {}
    return _thai_freqs


def _is_thai_word(token: str) -> bool:
    return bool(token) and all("฀" <= c <= "๿" for c in token)


def _is_fragment(token: str) -> bool:
    freqs = _thai_word_freqs()
    return (
        bool(freqs)
        and _is_thai_word(token)
        and len(token) <= _THAI_FRAGMENT_MAX_LEN
        and freqs.get(token, 0) < _THAI_FRAGMENT_MAX_FREQ
    )


def _wrap_units(tokens: List[str]) -> List[tuple]:
    """Tokens → (text, space_before) units no line may split.

    Spaces become the flag. A particle joins the word before it, a clause
    opener (ก็, และ…) the word after it, and a fragment the token after it —
    so a name pythainlp cut into fragments (ไค|ร|ทาน) stays whole without
    being glued to the real word in front of it.
    """
    units: List[list] = []
    space = False
    prev_token = ""
    for token in tokens:
        if token.isspace():
            space = True
            prev_token = token
            continue
        glue = (
            units
            and not space
            and (
                token.rstrip("".join(_CLOSING_PUNCTUATION)) in _THAI_PARTICLES
                or prev_token in _THAI_LEADERS
                or (_is_thai_word(token) and _is_fragment(prev_token))
            )
        )
        if glue:
            units[-1][0] += token
        else:
            units.append([token, space])
        space = False
        prev_token = token
    return [(text, space) for text, space in units]


def _balanced_lines(units: List[tuple], measure_side, max_side: float) -> List[str] | None:
    """The least-cost breaking of one paragraph's units, or None if a unit is
    wider than a line (the caller then falls back to its greedy wrap)."""
    if not units:
        return []
    if max_side <= 0:
        return None
    n = len(units)
    inf = float("inf")
    best = [inf] * (n + 1)
    back = [0] * (n + 1)
    best[0] = 0.0
    for i in range(n):
        if best[i] == inf:
            continue
        text = ""
        for j in range(i, n):
            unit, space = units[j]
            text = unit if j == i else (f"{text} {unit}" if space else text + unit)
            width = measure_side(text)
            if width > max_side:
                if j == i:
                    return None
                break
            slack = (max_side - width) / max_side
            cost = slack * slack + _LINE_COST
            if j + 1 < n and not units[j + 1][1]:
                cost += _BREAK_IN_WORDS
            if best[i] + cost < best[j + 1]:
                best[j + 1] = best[i] + cost
                back[j + 1] = i
    if best[n] == inf:
        return None
    lines: List[str] = []
    j = n
    while j > 0:
        i = back[j]
        text = ""
        for k in range(i, j):
            unit, space = units[k]
            text = unit if k == i else (f"{text} {unit}" if space else text + unit)
        lines.append(text)
        j = i
    return lines[::-1]


def _wrap_no_space_text_balanced(segmented_paragraphs: List[List[str]], measure_side, max_side: float,
                                 strict: bool = False) -> str | None:
    """Balanced wrap for Thai (and other no-space text). When one of a
    paragraph's units cannot fit a line, strict returns None — the size is
    too big — and otherwise that paragraph is wrapped greedily."""
    out: List[str] = []
    for tokens in segmented_paragraphs:
        units = _wrap_units(tokens)
        lines = _balanced_lines(units, measure_side, max_side)
        if lines is None:
            if strict:
                return None
            lines = [_wrap_no_space_text_greedily([tokens], measure_side, max_side)]
        out.append("\n".join(lines))
    return "\n".join(out)


def _wrap_text_balanced(text: str, measure_side, max_side: float, strict: bool = False) -> str | None:
    """Balanced wrap for spaced languages. A paragraph holding a word longer
    than a line makes strict return None; otherwise the greedy hyphen-aware
    wrap takes that paragraph."""
    out: List[str] = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        units = [(word, True) for word in paragraph.split()]
        lines = _balanced_lines(units, measure_side, max_side)
        if lines is None:
            if strict:
                return None
            out.append(_wrap_text_greedily(paragraph, measure_side, max_side))
        else:
            out.append("\n".join(lines))
    return "\n".join(out)


def pil_word_wrap(image: Image, tbbox_top_left: Tuple, font_pth: str, text: str, 
                  roi_width, roi_height, align: str, spacing, init_font_size: int, min_font_size: int = 10):
    """Break long text to multiple lines, and reduce point size
    until all text fits within a bounding box."""
    mutable_message = text
    font_size = init_font_size
    font = ImageFont.truetype(font_pth, font_size)

    def eval_metrics(txt, font):
        """Quick helper function to calculate width/height of text."""
        (left, top, right, bottom) = ImageDraw.Draw(image).multiline_textbbox(xy=tbbox_top_left, text=txt, font=font, align=align, spacing=spacing)
        return (right-left, bottom-top)

    while font_size > min_font_size:
        font = font.font_variant(size=font_size)
        width, height = eval_metrics(mutable_message, font)
        if height > roi_height:
            font_size -= 0.75  # Reduce pointsize
            mutable_message = text  # Restore original text
        elif width > roi_width:
            columns = len(mutable_message)
            while columns > 0:
                columns -= 1
                if columns == 0:
                    break
                mutable_message = '\n'.join(hyphen_wrap(text, columns, break_on_hyphens=False, break_long_words=False, hyphenate_broken_words=True)) 
                wrapped_width, _ = eval_metrics(mutable_message, font)
                if wrapped_width <= roi_width:
                    break
            if columns < 1:
                font_size -= 0.75  # Reduce pointsize
                mutable_message = text  # Restore original text
        else:
            break

    if font_size <= min_font_size:
        font_size = min_font_size
        mutable_message = text
        font = font.font_variant(size=font_size)

        # Wrap text to fit within as much as possible
        # Minimize cost function: (width - roi_width)^2 + (height - roi_height)^2
        # This is a brute force approach, but it works well enough
        min_cost = 1e9
        min_text = text
        for columns in range(1, len(text)):
            wrapped_text = '\n'.join(hyphen_wrap(text, columns, break_on_hyphens=False, break_long_words=False, hyphenate_broken_words=True))
            wrapped_width, wrapped_height = eval_metrics(wrapped_text, font)
            cost = (wrapped_width - roi_width)**2 + (wrapped_height - roi_height)**2
            if cost < min_cost:
                min_cost = cost
                min_text = wrapped_text

        mutable_message = min_text

    return mutable_message, font_size

def draw_text(image: np.ndarray, blk_list: List[TextBlock], font_pth: str, colour: str = "#000", init_font_size: int = 40, min_font_size=10, outline: bool = True):
    image = array_to_pil(image)
    draw = ImageDraw.Draw(image)

    font = ImageFont.truetype(font_pth, size=init_font_size)

    for blk in blk_list:
        x1, y1, width, height = blk.xywh
        tbbox_top_left = (x1, y1)

        translation = blk.translation
        if not translation or len(translation) == 1:
            continue

        if blk.min_font_size > 0:
            min_font_size = blk.min_font_size
        if blk.max_font_size > 0:
            init_font_size = blk.max_font_size
        if blk.font_color:
            colour = blk.font_color

        translation, font_size = pil_word_wrap(image, tbbox_top_left, font_pth, translation, width, height,
                                               align=blk.alignment, spacing=blk.line_spacing, init_font_size=init_font_size, min_font_size=min_font_size)
        font = font.font_variant(size=font_size)

        # Font Detection Workaround. Draws white color offset around text
        if outline:
            offsets = [(dx, dy) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2) if dx != 0 or dy != 0]
            for dx, dy in offsets:
                draw.multiline_text((tbbox_top_left[0] + dx, tbbox_top_left[1] + dy), translation, font=font, fill="#FFF", align=blk.alignment, spacing=1)
        draw.multiline_text(tbbox_top_left, translation, colour, font, align=blk.alignment, spacing=1)
        
    image = pil_to_array(image)  # Already in RGB format
    return image

def get_best_render_area(blk_list: List[TextBlock], img, inpainted_img=None):
    # Using Speech Bubble detection to find best Text Render Area
    
    # if inpainted_img is None or inpainted_img.size == 0:
    #     return blk_list
    
    for blk in blk_list:
        if blk.text_class == 'text_bubble' and blk.bubble_xyxy is not None:
            
            if blk.source_lang_direction == 'vertical':
                text_draw_bounds = shrink_bbox(blk.bubble_xyxy, shrink_percent=0.3)
                bdx1, bdy1, bdx2, bdy2 = text_draw_bounds
                blk.xyxy[:] = [bdx1, bdy1, bdx2, bdy2]

    if blk_list and blk_list[0].source_lang not in ['ko', 'zh']:
        adjust_blks_size(blk_list, img, -5, -5)

    return blk_list


#: Inset per side of the largest rectangle inside an ellipse: (1 - 1/√2) / 2.
BUBBLE_TEXT_INSET = 0.146


def _bubble_is_shared(blk, blk_list) -> bool:
    """True when another block's text sits inside this block's bubble."""
    bx1, by1, bx2, by2 = blk.bubble_xyxy
    for other in blk_list or []:
        if other is blk:
            continue
        ox1, oy1, ox2, oy2 = other.xyxy
        cx, cy = (ox1 + ox2) / 2, (oy1 + oy2) / 2
        if bx1 <= cx <= bx2 and by1 <= cy <= by2:
            return True
    return False


def render_area(blk, blk_list=None) -> Tuple[float, float, float, float]:
    """Where a block's translation is fitted: x1, y1, x2, y2.

    The detected box is the source lettering's own outline, tight around text
    that is usually shorter than its translation — Thai fitted into the box of
    "안녕하세요, 공녀님!" came out at half the size, crammed into a corner of an
    empty bubble. A speech bubble the block has to itself lends it the
    rectangle inscribed in the bubble (or the box, where that is larger).
    Free text, and bubbles holding more than one block, keep the box.
    """
    x1, y1, x2, y2 = (float(v) for v in blk.xyxy)
    bubble = getattr(blk, "bubble_xyxy", None)
    if (
        getattr(blk, "text_class", "") != "text_bubble"
        or bubble is None
        or getattr(blk, "direction", "") == "vertical"
        or abs(float(getattr(blk, "angle", 0) or 0)) > 1
        or _bubble_is_shared(blk, blk_list)
    ):
        return x1, y1, x2, y2
    bx1, by1, bx2, by2 = (float(v) for v in bubble)
    dx, dy = (bx2 - bx1) * BUBBLE_TEXT_INSET, (by2 - by1) * BUBBLE_TEXT_INSET
    ix1, iy1, ix2, iy2 = bx1 + dx, by1 + dy, bx2 - dx, by2 - dy
    if ix2 <= ix1 or iy2 <= iy1:
        return x1, y1, x2, y2
    # The union, kept inside the bubble.
    return (max(bx1, min(x1, ix1)), max(by1, min(y1, iy1)),
            min(bx2, max(x2, ix2)), min(by2, max(y2, iy2)))


#: Auto font size range, as shares of the original lettering's line height.
#: Measured on the Korean test pages at half, normal and double size: a Thai
#: translation that fits its bubble lands at 0.75–1.4 times the source line
#: height, so the range leaves room on both sides of that.
AUTO_MIN_SHARE = 0.45
AUTO_MAX_SHARE = 1.4
#: Never smaller than this, whatever the lettering (points).
AUTO_FLOOR = 4

_line_height_per_point: dict = {}


def source_line_height(blk) -> float | None:
    """Median height of a block's own detected lines (width for vertical text),
    in page pixels, or None when detection left no lines."""
    sizes = []
    vertical = getattr(blk, "direction", "") == "vertical"
    for line in getattr(blk, "lines", None) or []:
        try:
            pts = np.asarray(line, dtype=float).reshape(-1, 2)
        except (TypeError, ValueError):
            continue
        if len(pts) < 2:
            continue
        side = np.ptp(pts[:, 0]) if vertical else np.ptp(pts[:, 1])
        if side > 0:
            sizes.append(float(side))
    return float(np.median(sizes)) if sizes else None


def _height_per_point(font_family: str) -> float:
    """Pixel height of one line per point of font size, in this font."""
    key = font_family or ""
    if key not in _line_height_per_point:
        _, height = get_measurer().measure("Ag", TextStyle(font_family=font_family, font_size=100))
        _line_height_per_point[key] = max(0.1, float(height) / 100.0)
    return _line_height_per_point[key]


def font_size_range(blk, blk_list, font_family: str, min_size: int, max_size: int,
                    auto: bool = True) -> Tuple[int, int]:
    """(max, min) point sizes the fit may choose for `blk`.

    A fixed range suits one kind of page only: on a page half the usual width
    every bubble sat at the minimum and overflowed, at twice the width short
    lines stopped at the maximum. With `auto` the range follows the original
    lettering, which scales with the page: the block's own line height, else
    the median of the page's other blocks, else the fixed range.
    """
    if not auto:
        return max_size, min_size
    height = source_line_height(blk)
    if height is None:
        others = [h for h in (source_line_height(b) for b in blk_list or [] if b is not blk) if h]
        height = float(np.median(others)) if others else None
    if height is None:
        return max_size, min_size
    per_point = _height_per_point(font_family)
    # The minimum only matters when nothing larger fits, and a minimum above
    # the fixed one only turns a tight fit into an overflow (tall lettering in
    # a small bubble), so it may go lower than the fixed one, never higher.
    low = max(AUTO_FLOOR, min(min_size, int(round(height * AUTO_MIN_SHARE / per_point))))
    high = max(low + 1, int(round(height * AUTO_MAX_SHARE / per_point)))
    return high, low


def place_in_area(area, width: float, height: float, alignment) -> Tuple[float, float]:
    """Top-left of a width × height text box in `area`: centred vertically,
    and horizontally as the text is aligned.

    The box used to be pinned to the area's top-left corner, so every
    translation shorter than its source sat high and to the left of where the
    lettering had been.
    """
    x1, y1, x2, y2 = area
    y = y1 + max(0.0, (y2 - y1) - height) / 2
    if alignment == Alignment.Left:
        x = x1
    elif alignment == Alignment.Right:
        x = x2 - width
    else:
        x = x1 + max(0.0, (x2 - x1) - width) / 2
    return x, y


def text_position(blk, area, width: float, height: float, alignment, vertical: bool = False) -> Tuple[float, float]:
    """Where the rendered text box goes. Rotated and vertical text keep the
    box's corner, which their rotation origin and column layout assume."""
    if vertical or abs(float(getattr(blk, "angle", 0) or 0)) > 1:
        return float(blk.xyxy[0]), float(blk.xyxy[1])
    return place_in_area(area, width, height, alignment)


def pyside_word_wrap(
    text: str, 
    font_input: str, 
    roi_width: int, 
    roi_height: int,
    line_spacing: float, 
    outline_width: float, 
    bold: bool, 
    italic: bool, 
    underline: bool, 
    alignment: Alignment,
    direction: LayoutDirection, 
    init_font_size: int, 
    min_font_size: int = 10, 
    vertical: bool = False,
    no_space_language: bool = False,
    return_metrics: bool = False
) -> tuple:
    
    """Break long text to multiple lines, and find the largest point size
        so that all wrapped text fits within the box.

    Measurement goes through `core.text_measure`, so this module imports
    without a text engine and Phase 1 can swap Qt for Skia underneath it. The
    name is kept because it is called from a dozen places; it is no longer
    PySide-specific.
    """

    measurer = get_measurer()
    base_style = TextStyle(
        font_family=font_input,
        font_size=init_font_size,
        bold=bold,
        italic=italic,
        underline=underline,
        line_spacing=line_spacing,
        alignment=alignment,
        direction=direction,
        vertical=vertical,
    )

    def eval_metrics(
        txt: str,
        font_sz: float,
        vertical: bool = False,
        include_outline: bool = True
    ) -> Tuple[float, float]:
        """Width/height of `txt`, with the outline padding the caller wants."""
        width, height = measurer.measure(txt, base_style.with_size(font_sz))

        # The outline pads the drawn result without moving a glyph, so the
        # engine does not know about it and it is added here. It is included
        # while searching for a fit — text has to fit its box *with* the
        # outline — and excluded from the metrics handed back for persistence,
        # which describe the text box itself.
        if include_outline and outline_width > 0:
            width += 2 * outline_width
            height += 2 * outline_width

        return width, height

    # Segmented once and reused across every font size the search below
    # tries, instead of re-tokenizing the same text on each attempt.
    segmented_paragraphs = _segment_no_space_text(text) if no_space_language else None

    def wrap_and_size(font_size, strict=False):
        def measure_side(candidate: str) -> float:
            w, h = eval_metrics(candidate, font_size, vertical)
            return h if vertical else w

        if no_space_language:
            wrapped = _wrap_no_space_text_balanced(
                segmented_paragraphs=segmented_paragraphs,
                measure_side=measure_side,
                max_side=roi_height if vertical else roi_width,
                strict=strict,
            )
        else:
            wrapped = _wrap_text_balanced(
                text=text,
                measure_side=measure_side,
                max_side=roi_height if vertical else roi_width,
                strict=strict,
            )
        if wrapped is None:
            return None, float("inf"), float("inf")
        # measure wrapped block
        w, h = eval_metrics(wrapped, font_size, vertical)
        return wrapped, w, h

    def search(strict):
        found = None
        lo, hi = min_font_size, init_font_size
        while lo <= hi:
            mid = (lo + hi) // 2
            wrapped, w, h = wrap_and_size(mid, strict)
            if w <= roi_width and h <= roi_height:
                found = (wrapped, mid)
                lo = mid + 1
            else:
                hi = mid - 1
        return found

    # A size at which some word or name would have to be cut to fit a line
    # does not fit: first look for the largest size where nothing is cut, and
    # only if there is none let the wrap cut words.
    found = search(strict=True) or search(strict=False)
    if found is not None:
        best_text, best_size = found
    else:
        # if nothing ever fit, force a wrap at the minimum size
        best_text, w, h = wrap_and_size(min_font_size)
        best_size = min_font_size

    if return_metrics:
        # Match persisted state to the text item's actual geometry.
        rendered_w, rendered_h = eval_metrics(best_text, best_size, vertical, include_outline=False)
        return best_text, best_size, rendered_w, rendered_h

    return best_text, best_size

def manual_wrap(
    main_page, 
    blk_list: List[TextBlock], 
    image_path: str,
    font_family: str, 
    line_spacing: float, 
    outline_width: float, 
    bold: bool, 
    italic: bool, 
    underline: bool, 
    alignment: Alignment, 
    direction: LayoutDirection, 
    init_font_size: int = 40, 
    min_font_size: int = 10
):
    
    target_lang = main_page.lang_mapping.get(main_page.t_combo.currentText(), None)
    trg_lng_cd = get_language_code(target_lang)
    render_settings = main_page.render_settings()

    for blk in blk_list:
        x1, y1, x2, y2 = render_area(blk, main_page.blk_list)
        width, height = x2 - x1, y2 - y1

        translation = blk.translation
        if not translation or len(translation) == 1:
            continue

        vertical = is_vertical_block(blk, trg_lng_cd)
        blk_font_family = font_family_for_block(render_settings, blk) or font_family
        top, bottom = font_size_range(blk, main_page.blk_list, blk_font_family, min_font_size,
                                      init_font_size, getattr(render_settings, "auto_font_size", True))

        translation, font_size = pyside_word_wrap(
            translation,
            blk_font_family,
            width,
            height,
            line_spacing, 
            outline_width, 
            bold, 
            italic, 
            underline,
            alignment, 
            direction, 
            top, 
            bottom,
            vertical,
            is_no_space_lang(trg_lng_cd)
        )
        
        main_page.blk_rendered.emit(translation, font_size, blk, image_path)



        
