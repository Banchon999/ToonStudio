"""ครับ/ค่ะ and ผม/ดิฉัน made to agree with a gender, or taken off a thought.

What the editor's swap action relies on: คะแนน is not คะ, hair stays ผม,
พ่ะย่ะค่ะ is a man's word, and a hedged "ครับ/ค่ะ" is never final text.
"""

import pytest

from modules.utils.thai_particles import fix_particles, strip_polite, swap_gender


class TestStripPolite:
    @pytest.mark.parametrize("text, want", [
        ("สุดท้ายแล้ว ผมก็พูดอะไรออกไปไม่ได้อีกตามเคยครับ", "สุดท้ายแล้ว ฉันก็พูดอะไรออกไปไม่ได้อีกตามเคย"),
        ("ฉันเหนื่อยที่จะต้องรอแล้วล่ะค่ะ", "ฉันเหนื่อยที่จะต้องรอแล้วล่ะ"),
        ("ไม่ได้การละ ผมจะยอมแพ้ที่นี่ไม่ได้ครับ!", "ไม่ได้การละ ฉันจะยอมแพ้ที่นี่ไม่ได้!"),
        ("ทำไมกันคะ?", "ทำไมกัน?"),
        ("ดิฉันคิดผิดไปเหรอ", "ฉันคิดผิดไปเหรอ"),
        ("ได้คะแนนดีนะคะ", "ได้คะแนนดีนะ"),       # คะแนน is not คะ
        ("ผมยาวจังครับ", "ผมยาวจัง"),            # hair stays hair
        ("ไปกันเถอะ", "ไปกันเถอะ"),               # nothing to take out
    ])
    def test_strip_polite(self, text, want):
        assert strip_polite(text) == want



class TestFixParticles:
    @pytest.mark.parametrize("text, gender, want", [
        ("ขอโทษครับแม่ จุนอยู่ที่ตลาดครับ", "female", "ขอโทษค่ะแม่ จุนอยู่ที่ตลาดค่ะ"),
        ("ไปไหนครับ?", "female", "ไปไหนคะ?"),
        ("ผมจะไปนะครับ", "female", "ฉันจะไปนะคะ"),
        ("ผมยาวมากครับ", "female", "ผมยาวมากค่ะ"),           # hair stays hair
        ("ดิฉันเข้าใจแล้วค่ะ", "male", "ผมเข้าใจแล้วครับ"),
        ("ได้คะแนนดีค่ะ", "male", "ได้คะแนนดีครับ"),          # คะแนน is not คะ
        ("กระหม่อมเข้าใจพ่ะย่ะค่ะ", "male", "กระหม่อมเข้าใจพ่ะย่ะค่ะ"),
        ("หิวจะแย่แล้ว", "female", "หิวจะแย่แล้ว"),            # no particle is left alone
        ("ขอบคุณครับ", "unknown", "ขอบคุณครับ"),
        ("ไปแล้วค่ะ/ครับ ขอบคุณค่ะ/ครับ", "unknown", "ไปแล้ว ขอบคุณ"),   # a hedge is never final text
        ("ไปแล้วครับ/ค่ะ", "female", "ไปแล้วค่ะ"),
        ("ไปไหนคะ / ครับ", "male", "ไปไหนครับ"),
    ])
    def test_swaps_only_what_contradicts_the_gender(self, text, gender, want):
        assert fix_particles(text, gender) == want


class TestSwap:
    @pytest.mark.parametrize("text, want", [
        ("ขอบคุณครับ", "ขอบคุณค่ะ"),
        ("ขอบคุณค่ะ", "ขอบคุณครับ"),
        ("ไปไหนคะ?", "ไปไหนครับ?"),
        ("ผมจะไปนะครับ", "ฉันจะไปนะคะ"),
        ("ดิฉันเข้าใจแล้วค่ะ", "ผมเข้าใจแล้วครับ"),
        ("ได้คะแนนดีครับ", "ได้คะแนนดีค่ะ"),      # คะแนน is not คะ (the extension's swap broke it)
        ("ผมยาวมาก", "ผมยาวมาก"),                # hair alone says nothing
        ("ไปกันเถอะ", "ไปกันเถอะ"),
    ])
    def test_swap(self, text, want):
        assert swap_gender(text) == want

    def test_swapping_twice_gives_the_line_back(self):
        assert swap_gender(swap_gender("ขอบคุณครับ")) == "ขอบคุณครับ"

    def test_a_historical_series_swaps_into_its_own_register(self):
        assert swap_gender("ข้าไปขอรับ", "historical") == "ข้าไปเจ้าค่ะ"
