"""Tests for the unified Kumbh classifier.

    python -m pytest test_kumbh_terms.py -q

There was no test infrastructure in this repo before this file. Cases are drawn
from real corpus rows and from the word-sense traps that produced the junk, so a
failure here means the corpus is about to get worse.
"""

import csv
import re
from pathlib import Path

import pytest

from kumbh_terms import EVENT_KW, classify, hits, relevance

HERE = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- #
# The traps. Each one makes a CORE_KW term mean something other than the mela.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    "आजचे राशीभविष्य: कुंभ रास",
    "कुंभ राशीसह या पाच राशींसाठी भाग्यवान ठरेल ऑक्टोबरचा शेवटचा आठवडा",
    "Aquarius horoscope today: zodiac predictions",
])
def test_genre_traps_are_vetoed_anywhere(text):
    """Horoscope markers indicate the page genre, so they need no headline."""
    keep, tier, _ = classify(text)
    assert (keep, tier) == (False, -1)
    assert relevance(text) == "junk"


@pytest.mark.parametrize("headline", [
    "कुंभे जलविद्युत प्रकल्पाचे काम",
    "कुंभार समाजाचा मेळावा संपन्न",
])
def test_surname_and_place_traps_veto_from_the_headline(headline):
    keep, tier, _ = classify(headline, headline=headline)
    assert (keep, tier) == (False, -1)
    assert relevance(headline, headline=headline) == "junk"


def test_agri_expo_alone_is_vetoed():
    keep, tier, _ = classify("कृषी कुंभ प्रदर्शन नाशिक")
    assert (keep, tier) == (False, -1)


def test_food_column_sense_of_akhada_is_vetoed():
    text = "'आखाडा'तील रविवारी सामिष खवय्यांचा हिरमोड"
    keep, tier, _ = classify(text)
    assert (keep, tier) == (False, -1)


# --------------------------------------------------------------------------- #
# The override: a trap must never beat an unambiguous event term. A hard veto
# would have destroyed 16 verified-genuine rows in the 7,717-row corpus.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("text", [
    # agri expo staged ahead of the mela -- genuinely relevant
    "नाशिकमध्ये कुंभमेळ्याआधी 'कृषीकुंभ २०२६' एआय आणि ड्रोनचे प्रात्यक्षिक",
    # a source named Kumbhar quoted in real Kumbh coverage
    "कुंभमेळा वर्क ऑर्डर प्रकरण पेटले; कुंभार यांचा आरोप",
    # the mela's actual akharas, not the food column
    "१३ प्रमुख आखाड्यांना पायाभूत सुविधांसाठी निधी",
])
def test_event_term_overrides_the_veto(text):
    keep, tier, _ = classify(text)
    assert keep is True
    assert tier == 1


# --------------------------------------------------------------------------- #
# Surnames in the body are not evidence of topic. Kumbhar/Kumbhare is a common
# Marathi surname and turns up in the official lists inside real coverage --
# 509 of 662 vetoed rows matched it in the body only.
# --------------------------------------------------------------------------- #

def test_surname_in_body_does_not_veto():
    headline = "कुंभमेळा वर्क ऑर्डर प्रकरण पेटले"
    body = ("जळगावात गिरीश महाजनांच्या राजीनाम्याची मागणी. बैठकीस "
            "निवासी उपजिल्हाधिकारी दगडू कुंभार आणि सहपोलीस आयुक्त अनिल कुंभारे "
            "उपस्थित होते.")
    keep, tier, _ = classify(f"{headline} {body}", headline=headline)
    assert (keep, tier) == (True, 1)


def test_surname_in_body_of_a_non_event_story_is_not_vetoed_either():
    # No event term at all: it should fall through to ordinary tiering,
    # not be thrown out as a word-sense trap.
    headline = "नाशिक महापालिका रस्ता निधी कोटी मंजुरी"
    body = "बैठकीस उपायुक्त दगडू कुंभार उपस्थित होते."
    keep, tier, _ = classify(f"{headline} {body}", headline=headline)
    assert tier == 2


def test_surname_in_headline_still_vetoes():
    headline = "कुंभार समाजाचा मेळावा संपन्न"
    keep, tier, _ = classify(headline, headline=headline)
    assert (keep, tier) == (False, -1)


def test_horoscope_terms_still_match_anywhere():
    # Genre markers are not headline-restricted: a body full of राशीभविष्य is
    # a horoscope page whatever the headline says.
    headline = "आजचा दिवस कसा असेल"
    body = "कुंभ रास: आजचे राशीभविष्य सांगते की पंचांगानुसार शुभ योग आहे."
    keep, tier, _ = classify(f"{headline} {body}", headline=headline)
    assert (keep, tier) == (False, -1)


# --------------------------------------------------------------------------- #
# Tiers
# --------------------------------------------------------------------------- #

def test_core_tier():
    keep, tier, _ = classify("सिंहस्थ कुंभमेळ्याच्या तयारीला गती")
    assert (keep, tier) == (True, 1)
    assert relevance("सिंहस्थ कुंभमेळ्याच्या तयारीला गती") == "core"


def test_impact_tier_needs_geo_plus_evidence():
    text = "नाशिक महापालिका रस्ता निधी कोटी मंजुरी"
    keep, tier, _ = classify(text)
    assert (keep, tier) == (True, 2)


def test_one_generic_impact_word_is_not_enough():
    # A single weak term plus a place name is every regional story ever written.
    keep, tier, _ = classify("नाशिक येथे पोलीस बदली")
    assert tier == 0


def test_strong_impact_term_fires_alone():
    keep, tier, _ = classify("नाशिक रिंगरोड भूसंपादन")
    assert (keep, tier) == (True, 2)
    assert relevance("नाशिक रिंगरोड भूसंपादन") == "impact"


def test_irrelevant():
    keep, tier, _ = classify("Vegan diet for cancer patients")
    assert (keep, tier) == (False, 0)


def test_precedent_is_kept_not_dropped():
    text = "Prayagraj Mahakumbh draws record crowds at Triveni Sangam"
    keep, tier, _ = classify(text)
    assert keep is True
    assert relevance(text) == "precedent"


# --------------------------------------------------------------------------- #
# The weak/junk boundary. junk = "not about this subject"; weak = "Nashik-
# anchored but marginal". Letting junk collapse onto "vetoed only" pushed 1,146
# unrelated rows into weak.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("headline", [
    "पुरंदरला विमानतळ होणार",                                    # Pune district
    "Thane Water: ठाणेकरांनो, दोन दिवसांचे पाणी साठवून ठेवा",      # Thane
    "बारामतीच्या राजकारणात जय पवार सक्रिय",                       # Baramati
    "भाईंदरमध्ये महापालिकेमार्फत कुस्ती आखाडा",                   # a wrestling pit
])
def test_no_geo_anchor_and_no_event_term_is_junk(headline):
    assert relevance(headline, headline=headline) == "junk"


def test_weak_means_nashik_anchored_but_marginal():
    # Anchored, but names neither the mela nor an impact term.
    headline = "नाशिकमध्ये सांस्कृतिक कार्यक्रमास गर्दी"
    assert relevance(headline, headline=headline) == "weak"


def test_nashik_plus_impact_is_impact_not_weak():
    headline = "नाशिक महापालिका रस्ता निधी कोटी मंजुरी"
    assert relevance(headline, headline=headline) == "impact"


def test_event_named_without_any_place_is_core_not_precedent():
    # सिंहस्थ is the Nashik mela; absent a rival host city it is not precedent.
    text = "सिंहस्थ कुंभमेळ्याच्या तयारीला गती"
    assert relevance(text) == "core"


# --------------------------------------------------------------------------- #
# Neighbouring districts. Deshdoot publishes across North Maharashtra, so
# Kopargaon/Shirdi/Puntamba/Rahata coverage arrives through the same seam as
# Nashik coverage. It shares the Godavari, so the river alone must not anchor it.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("headline", [
    "कोपरगावात दुचाकी चोरट्यास अटक",
    "शिर्डी साई संस्थानच्या देणगीत वाढ",
    "पुणतांबा येथे शेतकऱ्यांचे आंदोलन",
    "राहाता तालुक्यात अवकाळी पावसाचा तडाखा",
    "Shirdi temple trust announces new darshan queue system",
])
def test_neighbouring_district_never_reaches_core_or_impact(headline):
    assert relevance(headline, headline=headline) not in ("core", "impact")


def test_godavari_alone_does_not_anchor_a_neighbouring_district_story():
    # Every ingredient for tier 2 except actually being in Nashik.
    text = ("कोपरगाव तालुक्यात गोदावरी नदीच्या पुरामुळे रस्ता वाहून गेला; "
            "महापालिका निधी कोटी मंजुरी")
    assert relevance(text) not in ("core", "impact")


def test_godavari_alone_still_anchors_when_no_other_district_is_named():
    text = "गोदावरी घाट सुधारणा प्रकल्पासाठी निधी मंजूर; रस्ता कामे सुरू"
    assert relevance(text) in ("impact", "weak")


def test_nashik_named_alongside_a_neighbour_still_anchors():
    # A Nashik-Shirdi corridor story is Nashik coverage.
    text = "नाशिक-शिर्डी रस्ता रुंदीकरणासाठी भूसंपादन सुरू"
    assert relevance(text, headline=text) == "impact"


# --------------------------------------------------------------------------- #
# The taluka additions must not reach into the Mumbai region. MyMahanagar is a
# Mumbai-region paper collected through the same WordPress seam.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("headline", [
    "मीरा-भाईंदरमध्ये ‘स्केटिंग पार्क’ची निर्मिती",
    "Thane Water: ठाणेकरांनो, दोन दिवसांचे पाणी साठवून ठेवा",
    "मानखुर्दमध्ये आढळले मृत नवजात अर्भक",
    "मुरुड नगर परिषद कर्मचार्‍यांचे आंदोलन",
    "मुंबई विद्यापीठाचे संकुल रविवारी सोडा! उच्च न्यायालयाचे आदेश",
    # बाजारपेठ must not match the Peth taluka entry
    "श्रावणात बाजारपेठ सजणार, सण-उत्सव गाजणार",
])
def test_mumbai_region_rows_do_not_become_core_or_impact(headline):
    assert relevance(headline, headline=headline) not in ("core", "impact")


def test_marathi_inflection_matches_on_stem():
    # कुंभमेळ्यात / कुंभमेळ्याच्या must match the stem कुंभमेळ
    for form in ("कुंभमेळ्यात", "कुंभमेळ्याच्या", "कुंभमेळा"):
        assert classify(f"नाशिक {form} गर्दी")[1] == 1


# --------------------------------------------------------------------------- #
# Recall regression. The task specified kumbh_labeled.csv as the baseline, but
# no such file exists in this repo; kumbh_corpus.csv's `names_event` column is
# the equivalent signal and is what build_corpus.py already produces.
# --------------------------------------------------------------------------- #

CORPUS = HERE / "data" / "corpus" / "kumbh_corpus.csv"


@pytest.mark.skipif(not CORPUS.exists(), reason="corpus not built yet")
def test_veto_never_destroys_genuine_coverage():
    """No row naming the event unambiguously may be vetoed or dropped.

    The baseline is EVENT_KW rather than the corpus's `names_event` column:
    that column was written by an earlier list containing bare आखाडा, which is
    precisely the ambiguous term this classifier now vetoes in its food-column
    sense. Scoring against it would demand reproducing the bug.

    This is the scaled version of test_event_term_overrides_the_veto -- a hard
    veto would fail it on 16 known rows.
    """
    rows = list(csv.DictReader(open(CORPUS, encoding="utf-8-sig")))
    baseline = [r for r in rows
                if hits(f"{r['headline']} {r['body'][:4000]}", EVENT_KW)]
    assert len(baseline) > 1000, f"baseline implausibly small: {len(baseline)}"

    lost = []
    for r in baseline:
        _, tier, _ = classify(f"{r['headline']} {r['body'][:4000]}")
        if tier not in (1, 2):
            lost.append((tier, r["headline"][:70]))

    assert not lost, (
        f"{len(lost)} of {len(baseline)} event-naming rows lost:\n"
        + "\n".join(f"  tier={t} {h}" for t, h in lost[:15])
    )


# --------------------------------------------------------------------------- #
# 2026-12-19: पर्वणी is "a treat" in everyday Marathi; it scored 2,780 rows core.
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("headline", [
    "चित्रपटप्रेमींसाठी पर्वणी ठरणारा आंतरराष्ट्रीय चित्रपट महोत्सव पुण्यात",
    "नाशिकला आज पर्वणी! मोदींचा रोड शो",
])
def test_parvani_idiom_alone_is_not_the_event(headline):
    assert relevance(headline, headline) in ("junk", "weak")
    assert classify(headline, headline)[1] != 1


def test_bathing_day_story_still_core_without_parvani():
    text = "नाशिक : सिंहस्थातील पहिली पर्वणी रामकुंडावर, शाहीस्नानासाठी साधूंची गर्दी"
    assert relevance(text, text) == "core"


# --------------------------------------------------------------------------- #
# 2026-12-19: Pune Mirror ends stories with "Also read: <other headline>".
# --------------------------------------------------------------------------- #

def test_strip_read_rails_removes_link_and_its_teaser():
    from kumbh_terms import strip_read_rails
    body = "Oil rose on Hormuz fears.\nAlso read:\nNashik Kumbh Mela 2027: 4,500 MSRTC Buses Planned\n"
    assert "Kumbh" not in strip_read_rails(body)
    assert strip_read_rails("Also read: Same-line teaser\nStory goes on.") == "Story goes on."


def test_story_that_only_carries_a_kumbh_rail_is_junk():
    head = "Crude Oil Prices Surge as Brent Nears $88"
    body = ("Oil rose in Pune and Nashik on Hormuz fears.\nAlso read:\n"
            "Nashik Kumbh Mela 2027: 4,500 MSRTC Buses Planned\n")
    from kumbh_terms import strip_read_rails
    assert relevance(f"{head} {strip_read_rails(body)}", head) in ("junk", "weak")
