"""ครับ/ค่ะ and ผม/ดิฉัน made to agree with a speaker's gender, or taken off.

Ported from NovelTrans's fixQuoteGender. Used by the editor's "swap ครับ/ค่ะ"
action; nothing here talks to a model or imports Qt. (This was the second half
of the speaker map, which asked a model who spoke each bubble before
translating; the owner removed that request in 3.5.3.)
"""

from __future__ import annotations

import re

MALE, FEMALE, UNKNOWN = "male", "female", "unknown"


# After translation: swap a particle or self-pronoun of the wrong gender for
# the right one. Only swaps — whether a line takes a particle at all is the
# translator's call (Korean 반말 takes none).

_P_END = r"(?=$|[\s!?.…,~ๆ\-—)”\"’」』])"
_ROYAL_M = "\u0001"
_HAIR = re.compile(
    "เส้นผม|ทรงผม|สระผม|หวีผม|ผมเผ้า|ผมยาว|ผมสั้น|ผมสี|ปอยผม|มัดผม|ผมหงอก|ผมดำ|"
    "ผมทอง|ผมขาว|ผมแดง|ผมเงิน|ไรผม|โคนผม|ปลายผม|เกล้าผม|ถักผม|ตัดผม|ทำผม"
)


# "ครับ/ค่ะ": a model hedging when it cannot tell who speaks. Never final text.
_HEDGE = re.compile(r"(ครับ|ค่ะ|คะ)\s*/\s*(ครับ|ค่ะ|คะ)")


def _resolve_hedge(text: str, gender: str) -> str:
    def pick(m):
        a, b = m.group(1), m.group(2)
        if gender == MALE:
            return "ครับ"
        if gender == FEMALE:
            return a if a != "ครับ" else b
        return ""
    return _HEDGE.sub(pick, text)


def fix_particles(text: str, gender: str, setting: str = "auto") -> str:
    """text with its ครับ/ค่ะ and ผม/ดิฉัน made to agree with gender.

    Ported from NovelTrans's fixQuoteGender. พ่ะย่ะค่ะ is a man's word and
    ends in ค่ะ; ผม is also hair; คะแนน is not คะ. A wrong-gender word is
    replaced by the setting's form: ขอรับ/เจ้าค่ะ and ข้า in a historical
    series, ครับ/ค่ะ and ผม/ดิฉัน in a modern one. Only gender is fixed —
    a right-gender word in the wrong register stays for a person to judge.
    """
    if not text:
        return text
    text = _resolve_hedge(text, gender)
    if gender not in (MALE, FEMALE):
        return text
    historical = setting == "historical"
    modern = setting == "modern"
    t = re.sub("พ่ะย่ะค่ะ|พะยะค่ะ", _ROYAL_M, text)
    if gender == FEMALE:
        polite, question = ("เจ้าค่ะ", "เจ้าคะ") if historical else ("ค่ะ", "คะ")
        t = t.replace("ครับผม", polite)
        t = re.sub("ขอรับ" + _P_END, "ค่ะ" if modern else "เจ้าค่ะ", t)
        t = t.replace("นะครับ", "นะ" + question)
        t = re.sub(r"ครับ(?=\s*[?？])", question, t)
        t = t.replace("ครับ", polite)
        t = t.replace(_ROYAL_M, "เพคะ")
        hair: list[str] = []

        def keep(m):
            hair.append(m.group(0))
            return f"\u0002{len(hair) - 1}\u0002"

        t = _HAIR.sub(keep, t)
        t = t.replace("กระผม", "ข้า" if historical else "ดิฉัน")
        t = re.sub(r"(^|[\s“\"「…,])ผม", r"\1" + ("ข้า" if historical else "ฉัน"), t)
        t = re.sub("\u0002(\\d+)\u0002", lambda m: hair[int(m.group(1))], t)
    else:
        polite = "ขอรับ" if historical else "ครับ"
        t = re.sub("(?:เจ้าค่ะ|เจ้าคะ)" + _P_END, "ครับ" if modern else "ขอรับ", t)
        t = re.sub("เพคะ" + _P_END, _ROYAL_M, t)
        t = t.replace("นะคะ", "นะ" + polite)
        t = t.replace("ค่ะ", polite)
        t = re.sub("คะ" + _P_END, polite, t)
        t = t.replace(_ROYAL_M, "พ่ะย่ะค่ะ")
        t = re.sub("ดิฉัน|อิฉัน", "ข้า" if historical else "ผม", t)
    return t


def strip_polite(text: str, setting: str = "auto") -> str:
    """A thought as Thai writes one: no polite particle, no polite self-pronoun.

    ครับ/ค่ะ and ผม/ดิฉัน are how a speaker addresses someone; a character
    thinking or talking to themself addresses no one, and Thai comics write
    those lines with ฉัน/เรา and no particle. Since the speaker map (3.1.0)
    told the translation "male → ครับ, self ผม" for every block a character
    was credited with, monologue boxes came back ending in ครับ — 11 of 50 on
    the test pages, against 0 of 50 in 3.0.3. คะแนน is not คะ; hair stays ผม.
    """
    if not text:
        return text
    t = _resolve_hedge(text, UNKNOWN)
    t = t.replace("ครับผม", "")
    t = re.sub("นะ(?:ครับ|คะ|ค่ะ)", "นะ", t)
    t = re.sub("(?:ขอรับ|เจ้าค่ะ|ครับ|ค่ะ)" + _P_END, "", t)
    t = re.sub("คะ" + _P_END, "", t)
    hair: list[str] = []

    def keep(m):
        hair.append(m.group(0))
        return f"\u0002{len(hair) - 1}\u0002"

    t = _HAIR.sub(keep, t)
    # A historical series thinks in ข้า, as it speaks.
    self_word = "ข้า" if setting == "historical" else "ฉัน"
    t = re.sub("กระผม|ดิฉัน|อิฉัน|ข้าน้อย" if setting == "historical" else "กระผม|ดิฉัน|อิฉัน", self_word, t)
    t = re.sub(r"(^|[\s“\"「…,])ผม", r"\1" + self_word, t)
    t = re.sub("\u0002(\\d+)\u0002", lambda m: hair[int(m.group(1))], t)
    t = re.sub(r"[ \t]+([!?.…,~])", r"\1", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def speech_gender(text: str) -> str:
    """Which gender a line's polite words speak for: male, female or "".

    "" when it has none, or as many of each.
    """
    from .thai_speech import _FEMALE_SELF, _HAIR_WORDS, _MALE_SELF, particle_counts

    male, female = particle_counts(text or "")
    unhaired = _HAIR_WORDS.sub(" ", text or "")
    male += len(_MALE_SELF.findall(unhaired))
    female += len(_FEMALE_SELF.findall(text or ""))
    if male > female:
        return MALE
    if female > male:
        return FEMALE
    return ""


def swap_gender(text: str, setting: str = "auto") -> str:
    """The line said by the other gender: ครับ↔ค่ะ, นะครับ↔นะคะ, ผม↔ฉัน/ดิฉัน.

    The editor's one-click fix for a line given to the wrong speaker. A line
    with no gendered words, or a tie, comes back as it was.
    """
    current = speech_gender(text)
    if current == MALE:
        return fix_particles(text, FEMALE, setting)
    if current == FEMALE:
        return fix_particles(text, MALE, setting)
    return text
