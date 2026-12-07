"""Another spelling of a stored name is not a second entry with its own Thai.

Two entries for one character — an OCR misreading (한도운 for 한도윤) or the
name with a particle on it (한도윤이) — each carried their own translation,
and which one a page matched decided which name the reader saw.
"""

from modules.utils.glossary import GlossaryEntry, GlossaryManager


def _manager(tmp_path, *entries):
    m = GlossaryManager(str(tmp_path))
    m.entries = [GlossaryEntry(*e) for e in entries]
    return m


def test_a_misread_spelling_translated_alike_becomes_an_alias(tmp_path):
    m = _manager(tmp_path, ("한도윤", "ฮันโดยุน", "character", "male"))
    added, _ = m.merge_extracted([GlossaryEntry("한도운", "ฮันโดอุน", "character", "male")], save=False)
    assert added == 0 and len(m.entries) == 1
    assert m.entries[0].aliases == ["한도운"]
    # From then on the misreading is matched, and sent with the stored Thai.
    (match,) = m.find_matches("한도운이 왔다")
    assert match.entry.prompt_target == "ฮันโดยุน"


def test_a_name_with_a_particle_is_dropped(tmp_path):
    m = _manager(tmp_path, ("한도윤", "ฮันโดยุน", "character", "male"))
    added, _ = m.merge_extracted([GlossaryEntry("한도윤이", "ฮันโดยุนอี", "character", "male")], save=False)
    assert added == 0 and len(m.entries) == 1 and m.entries[0].aliases == []


def test_a_given_name_already_covered_is_dropped(tmp_path):
    m = _manager(tmp_path, ("한도윤", "ฮันโดยุน", "character", "male"))
    added, _ = m.merge_extracted([GlossaryEntry("도윤", "โดยุน", "character", "male")], save=False)
    assert added == 0 and len(m.entries) == 1


def test_two_people_one_letter_apart_stay_two_entries(tmp_path):
    m = _manager(tmp_path, ("김철수", "คิมชอลซู", "character", "male"))
    added, _ = m.merge_extracted([GlossaryEntry("박철수", "พัคชอลซู", "character", "male")], save=False)
    assert added == 1 and len(m.entries) == 2


def test_a_one_letter_variant_translated_differently_is_its_own_term(tmp_path):
    m = _manager(tmp_path, ("그림자", "เงา", "term"))
    added, _ = m.merge_extracted([GlossaryEntry("그림판", "กระดานวาด", "term")], save=False)
    assert added == 1


def test_merge_duplicates_folds_a_stored_variant_into_the_first(tmp_path):
    m = _manager(tmp_path,
                 ("한도윤", "ฮันโดยุน", "character", ""),
                 ("한도운", "ฮันโดยุน", "character", "male"),
                 ("박철수", "พัคชอลซู", "character", "male"))
    m.save = lambda: None
    assert m.deduplicate() == 1
    assert [e.source for e in m.entries] == ["한도윤", "박철수"]
    assert m.entries[0].aliases == ["한도운"] and m.entries[0].gender == "male"


def test_merge_duplicates_keeps_a_variant_the_user_translated_differently(tmp_path):
    m = _manager(tmp_path, ("한도윤", "ฮันโดยุน", "character", "male"),
                 ("한도운", "ฮันโดอุน คนละคน", "character", "male"))
    m.save = lambda: None
    assert m.deduplicate() == 0 and len(m.entries) == 2
