"""The one Kumbh vocabulary and classifier. Every scraper imports from here.

WHY THIS EXISTS
---------------
`classify()` and its keyword lists were defined independently in three scrapers
(`scrapers/toi_kumbh_scraper_v2.py`, `scrapers/probe_sources.py`,
`scrapers/wp_deep.py`). The lists were not subsets of each other, so the
corpus column `is_kumbh_related` was three different variables sharing one name
and a cross-source comparison measured which script ran, not editorial
difference. Verified divergence before consolidation:

    "आजचे राशीभविष्य: कुंभ रास"                     toi keep/1  multi keep/1  wp VETO
    "नाशिक महापालिका घाट गर्दी अतिक्रमण आराखडा कोटी"  toi DROP    multi keep/2  wp keep/2
    "Nashik airport cabinet crowd management dam"    toi keep/2  multi keep/2  wp DROP

CONTRACT
--------
    classify(text) -> (keep: bool, tier: int, matched: list[str])

        tier -1   vetoed      a word-sense trap fired and nothing names the event
        tier  1   core        an event/core term is present
        tier  2   impact      geo term AND impact evidence, no core term
        tier  0   not relevant

WHICH ROWS TO ANALYSE -- read before filtering
----------------------------------------------
**`relevance != "junk"` is not the recipe.** It keeps `weak`, which is the
marginal bucket by construction: Nashik-anchored stories that name neither the
mela nor an infrastructure term. Most of it is ordinary regional news that
happens to mention Nashik, and it is roughly a third of the corpus.

    analysis set   relevance in ("core", "impact")
    + background   add "precedent" when rival-host coverage is wanted
    never default  "weak", "junk"

`weak` is retained so a recall check can be run against it -- it is where a
missed story would hide -- not because it is usable as-is.

A NOTE ON SOURCE ASYMMETRY -- read before comparing sources
-----------------------------------------------------------
The tier-2 rule fires on "a Nashik word + a civic word", which English regional
desks satisfy constantly. Measured on the 7,717-row corpus, rows carrying no
event term at all: Times of India 1,131/1,567 (72%) but MahaENews 76/296 (26%).
That gap is mostly the discovery seam, not editorial difference -- TOI was
collected by sweeping /city/nashik, while the Marathi outlets were collected by
enumerating kumbh-specific WordPress tags. Do not compare `is_kumbh_related`
across sources without controlling for it; filter to tier 1 first.
"""

import re

# --------------------------------------------------------------------------- #
# POSITIVE VOCABULARY -- union of all three scrapers' lists, deduped
# --------------------------------------------------------------------------- #

# Names the event. Union of the three CORE_KW lists (15 were common to all;
# 'royal bath', 'sadhu gram', 'sadhus' came only from the TOI scraper).
# Bare "कुंभ"/"kumbh" is deliberately here AND in the veto machinery below:
# it is a real event word but also Aquarius, so it needs the trap check.
CORE_KW = [
    "kumbh", "kumbha", "simhastha", "sinhastha", "singhastha",
    "shahi snan", "royal bath", "amrit snan", "akhara", "akhada",
    "sadhugram", "sadhu gram", "peshwai", "dhwajarohan", "sadhus",
    "कुंभ", "सिंहस्थ", "साधुग्राम", "शाहीस्नान", "आखाडा",
]
# "पर्वणी" is deliberately absent from CORE_KW and EVENT_KW. It does mean a
# bathing day at the mela, but in everyday Marathi it is the idiom "a treat"
# ("चाहत्यांसाठी पर्वणी", "नाशिकला आज पर्वणी! मोदींचा रोड शो"). On 2026-12-19 it
# was the ONLY event hit on 2,780 corpus rows, and none of the sampled ones was
# Kumbh coverage (Loksatta 1,639, Dainik Prabhat 485, eSakal 213). Real
# bathing-day stories also name शाहीस्नान, सिंहस्थ or कुंभमेळ, so nothing real
# depends on it.

# Unambiguous: these never mean the zodiac sign, the expo, or the surname.
# This list is what lets a veto be overridden -- see classify().
EVENT_KW = [
    "कुंभमेळ", "सिंहस्थ", "महाकुंभ", "कुंभ मेळ", "साधुग्राम",
    "शाहीस्नान", "अमृत स्नान", "आखाड्या",
    "kumbh mela", "kumbhmela", "mahakumbh", "maha kumbh",
    "simhastha", "sinhastha",
    "sadhugram", "shahi snan", "amrit snan",
]
# "maha kumbh" spaced, alongside the closed-up "mahakumbh": English desks write
# it spaced far more often. Without it a Prayagraj story scored tier 1 off bare
# "kumbh" in CORE_KW but found no EVENT_KW hit, so relevance() fell through its
# no-geo branch to "junk" -- 1,726 rows were is_kumbh_related=1 and junk at once,
# and export_datasets.py drops junk. Adding it moved 794 rows to precedent and
# 114 to core, and moved nothing in the wrong direction.
# The "maha" qualifier is what makes this safe where bare "kumbh" is not: it
# never means the zodiac sign.

# Nashik-area anchors. Union; 'saptashrungi' was TOI-only, 'तपोवन' wp-only.
# These decide the core/junk boundary, so gaps here silently dump real Nashik
# coverage into junk. त्र्यंबक is the stem, so it also catches त्र्यंबकेश्वर and
# त्र्यंबकेश्वरला; the district towns are included because a Kumbh story often
# datelines from Malegaon or Sinnar rather than Nashik city.
GEO_KW = [
    # city, river, tirtha sites
    "nashik", "nasik", "trimbak", "tryambak", "godavari",
    "ramkund", "panchavati", "tapovan", "saptashrungi",
    "नाशिक", "त्र्यंबक", "गोदावरी", "रामकुंड", "पंचवटी", "तपोवन",
    # Nashik district talukas and towns. Text evidence, never publisher
    # inference: Deshdoot covers all of North Maharashtra, so a Deshdoot
    # dateline is only Nashik when the story itself says so.
    "igatpuri", "malegaon", "sinnar", "niphad", "yeola", "dindori",
    "kalwan", "satana", "baglan", "chandwad", "nandgaon", "surgana",
    "deola", "deolali", "ozar", "manmad", "lasalgaon",
    "इगतपुरी", "मालेगाव", "सिन्नर", "निफाड", "येवला", "दिंडोरी",
    "कळवण", "सटाणा", "बागलाण", "चांदवड", "नांदगाव", "सुरगाणा",
    "देवळा", "देवळाली", "ओझर", "मनमाड", "लासलगाव",
    # Qualified, NOT bare "पेठ": it is a substring of बाजारपेठ ("marketplace").
    # Measured on the corpus, bare पेठ matched 355 rows of which 107 named no
    # Nashik place at all -- a 31% false-match rate.
    "पेठ तालुक", "peth taluka",
]

# Districts that neighbour Nashik, share the Godavari, and share its papers.
# Kopargaon, Shirdi, Puntamba and Rahata are Ahmednagar/Ahilyanagar.
NON_NASHIK_KW = [
    "कोपरगाव", "शिर्डी", "राहाता", "पुणतांबा", "श्रीरामपूर", "संगमनेर",
    "अहिल्यानगर", "अहमदनगर",
    "kopargaon", "shirdi", "rahata", "puntamba", "shrirampur", "srirampur",
    "sangamner", "ahilyanagar", "ahmednagar",
]

# The Godavari crosses the state, so on its own it does not place a story in
# Nashik -- Parbhani and Gadchiroli flood coverage names it constantly.
AMBIGUOUS_GEO = {"गोदावरी", "godavari"}

# Rival host cities. Coverage of these is precedent for Nashik 2027, so it is
# labelled, never dropped -- how Prayagraj 2025 was run is real planning input.
OTHER_KUMBH_KW = [
    "prayagraj", "allahabad", "haridwar", "ujjain", "triveni sangam",
    "प्रयागराज", "हरिद्वार", "उज्जैन", "महाकुंभ",
]

# --- impact: split by strength, because a flat union of all 78 terms made the
# tier-2 flood worse. Precision is this corpus's measured problem, not recall:
# TOI's tier 2 was 985/985 rows that never mention the event.

# Specific enough that one hit alongside a geo term means a Kumbh-adjacent story.
IMPACT_STRONG = [
    "land acquisition", "ring road", "riverfront", "sadhugram", "tent city",
    "crowd management", "master plan", "development plan", "water reservation",
    "water release", "metro neo", "neo metro", "road widening", "river cleaning",
    "smart city", "rehabilitation", "eviction", "dpr", "stp",
    "भूसंपादन", "रिंगरोड", "आराखडा", "निविदा", "प्राधिकरण", "अतिक्रमण",
    "पुनर्वसन", "विकास आराखडा", "घाट",
]

# Ordinary civic vocabulary. One of these means nothing on its own -- every
# regional story has a road or a policeman in it -- so two are required.
IMPACT_WEAK = [
    "sewage", "dam", "gangapur", "darna", "pilgrim", "devotee", "footfall",
    "parking", "flyover", "bridge", "nmc", "nashik municipal", "nmrda",
    "district collector", "guardian minister", "sanitation", "toilet",
    "bandobast", "security plan", "traffic plan", "cctv", "airport", "railway",
    "bus", "msrtc", "st mahamandal", "cabinet", "sanctioned", "crore", "tender",
    "civic body", "pollution", "kund", "upgrade", "facelift", "police",
    "crowd", "metro",
    "रस्ता", "पूल", "महापालिका", "निधी", "कोटी", "गर्दी", "भाविक",
    "पार्किंग", "सुरक्षा", "पोलीस", "मंजुरी", "वाहतूक",
]

IMPACT_KW = IMPACT_STRONG + IMPACT_WEAK          # kept for callers that want the union

# --------------------------------------------------------------------------- #
# WORD-SENSE TRAPS
# --------------------------------------------------------------------------- #
# Each of these makes a CORE_KW term mean something else. They caused the bulk
# of the junk in the first corpus -- 57% of Loksatta's first pass was the daily
# राशिभविष्य column matching bare "कुंभ".
#
# A veto NEVER beats an unambiguous event term. Measured on the 7,717-row
# corpus, a hard veto would have destroyed 16 verified-genuine articles:
# कुंभार 5, कुंभे 9, कृषी कुंभ 2 -- including "नाशिकमध्ये कुंभमेळ्याआधी
# 'कृषीकुंभ २०२६'", an agri expo staged ahead of the mela.
# --- traps that indicate the PAGE GENRE, so they count wherever they appear.
# A body full of राशीभविष्य/पंचांग is a horoscope page no matter its headline.
VETO_ANYWHERE = [
    "राशीभविष्य", "राशिभविष्य", "राशी भविष्य", "कुंभ रास", "कुंभ राशी",
    "पंचांग", "कुंडली", "गोचर", "शनिदेव", "राहू-केतू",
    "horoscope", "zodiac", "astrolog", "numerolog", "aquarius", "rashifal",
    "rashi-bhavishya", "kundali",
    # An agri expo is a distinct event, and naming it is a topic signal.
    "कृषी कुंभ", "कृषीकुंभ", "krishi kumbh",
]

# --- traps that are only evidence of TOPIC when they head the article.
#
# कुंभार / कुंभारे is a common Marathi surname and कुंभे names both a village
# and a hydro project. Both turn up constantly in the body of real Kumbh
# coverage -- inside lists of officials and attendees, e.g.
# "निवासी उपजिल्हाधिकारी दगडू कुंभार", "सहपोलीस आयुक्त अनिल कुंभारे".
# Measured on the 7,761-row corpus: 509 of 662 vetoed rows matched कुंभार in
# the body only. A name in a body is not what an article is about, so these are
# tested against the headline alone.
VETO_HEADLINE_ONLY = [
    "कुंभे",
    "कुंभार",
]

VETO_KW = VETO_ANYWHERE + VETO_HEADLINE_ONLY      # kept for callers wanting the union

# Traps where the trap word is legitimate on its own and only the *context*
# makes it wrong. आखाडा means the mela's akharas, but also a wrestling pit, a
# political arena, and the name of a Loksatta food column.
CONTEXTUAL_VETO = [
    ("आखाडा", ["मटण", "मासळी", "चिकन", "सामिष", "खवय्ये", "एकादशी", "रेसिपी"]),
]


# --------------------------------------------------------------------------- #
# CLASSIFIER
# --------------------------------------------------------------------------- #

# कुंभार / कुंभारे / कुंभे all contain the bare core term कुंभ, so simply
# dropping the veto would have flipped 509 rows the other way -- a surname in an
# attendee list would score tier 1 "core". These tokens are masked out before
# positive matching so they are evidence in neither direction; the headline
# veto above is the only place they still count.
# The Latin spellings too: English desks and Sarkarnama's bilingual headlines
# write "Kumbhar"/"Kumbhare", which "kumbh" in CORE_KW matched as tier 1.
_AMBIGUOUS_RE = re.compile(r"कुंभार[ेा]?|कुंभे|kumbhar[e]?", re.IGNORECASE)


def mask_ambiguous(text):
    return _AMBIGUOUS_RE.sub(" ", text or "")


_RAIL = re.compile(r"(?i)^\s*(?:also read|read also|also check)\s*[:\-–]\s*(.*)$")


def strip_read_rails(text):
    """Drop English "Also read:" link lines and the headline they point at.

    Pune Mirror ends articles with "Also read: <headline of another story>".
    When that other story is about the Kumbh, an article on crude oil or a
    Thai-visa deportation scored core off a link it merely carried.
    """
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        m = _RAIL.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        i += 1
        if not m.group(1).strip():  # the teaser sits on the next non-empty line
            while i < len(lines) and not lines[i].strip():
                i += 1
            i += 1
    return "\n".join(out)


def hits(text, terms):
    """Substring matches, case-folded. Marathi terms are stems on purpose:
    "कुंभमेळ" catches कुंभमेळा, कुंभमेळ्यात, कुंभमेळ्याच्या. Whole-word matching
    would miss most of a Marathi corpus."""
    low = text.lower()
    return [t for t in terms if t.lower() in low]


def nashik_anchor(text, headline=""):
    """Geo hits that actually place the story in Nashik district.

    Three things a plain GEO_KW lookup gets wrong:

    A headline naming another district outweighs the body. Deshdoot bodies
    carry long village and address lists -- election results by village, an
    accused person's full address -- and those collide with taluka names. One
    Ahilyanagar sarpanch story scored core off "ओझर" and two villages actually
    named आखाडा, buried in such a list.

    The Godavari is not a location. It runs the width of Maharashtra, so a
    Parbhani drowning or a Gadchiroli flood names it as readily as a Ramkund
    story does. It anchors only when nothing else contradicts it.

    Neighbouring districts share this river and these newspapers. Kopargaon,
    Shirdi, Puntamba and Rahata are Ahilyanagar; a Shirdi story that mentions
    the Godavari must not become Nashik coverage.
    """
    found = hits(text, GEO_KW)
    if not found:
        return []
    if headline:
        head_non = hits(headline, NON_NASHIK_KW)
        head_geo = [t for t in hits(headline, GEO_KW)
                    if t.lower() not in AMBIGUOUS_GEO]
        if head_non and not head_geo:
            return []
    specific = [t for t in found if t.lower() not in AMBIGUOUS_GEO]
    if specific:
        return found
    # River only: trust it unless another district is named.
    return [] if hits(text, NON_NASHIK_KW) else found


def vetoed(text, headline=""):
    """Which traps fired, ignoring whether the event is also named.

    headline is matched separately: VETO_HEADLINE_ONLY terms are surnames and
    place names that appear harmlessly in the body of genuine coverage. Callers
    that cannot separate the two should pass the headline as both arguments
    rather than leaving it empty, which disables those traps entirely.
    """
    found = hits(text, VETO_ANYWHERE)
    if headline:
        found += hits(headline, VETO_HEADLINE_ONLY)
    for trap, context in CONTEXTUAL_VETO:
        if trap.lower() in text.lower() and hits(text, context):
            found.append(trap)
    return found


def classify(text, headline=""):
    """(keep, tier, matched). See the module docstring for the tier contract.

    headline, when given, is the only place VETO_HEADLINE_ONLY traps are looked
    for. It should also be included in `text` for the positive matching.
    """
    if not text:
        return False, 0, []

    trap = vetoed(text, headline)
    # Every positive test runs against the masked text, so a surname never
    # supplies a core hit via the कुंभ substring inside it.
    text = mask_ambiguous(text)
    event = hits(text, EVENT_KW)
    # The override: a trap only wins when nothing unambiguously names the event.
    if trap and not event:
        return False, -1, sorted(set(trap))

    # EVENT_KW counts as core in its own right. It is not merely the veto
    # override: "आखाड्यांना" is an inflected akhara reference that no CORE_KW
    # entry matches, because "आखाडा" is not a substring of it.
    core = hits(text, CORE_KW) + event
    if core:
        return True, 1, sorted(set(core))

    # nashik_anchor, not a bare GEO_KW lookup: otherwise a Kopargaon story that
    # mentions the Godavari and a road tender scores tier 2 "impact".
    geo = nashik_anchor(text, headline)
    if geo:
        strong = hits(text, IMPACT_STRONG)
        weak = hits(text, IMPACT_WEAK)
        # One specific infra term is evidence; two generic ones are the floor.
        if strong or len(weak) >= 2:
            return True, 2, sorted(set(geo + strong + weak))
    return False, 0, []


def relevance(text, headline=""):
    """Editorial label for the corpus `relevance` column.

    core      names the event, anchored to the Nashik area
    precedent names the event and a rival host city -- Prayagraj/Ujjain/
              Haridwar -- with no Nashik anchor. Kept deliberately: how
              Prayagraj 2025 was run is planning input for Nashik 2027.
    impact    no event term, but a Nashik anchor plus impact evidence
    weak      Nashik-anchored, but names neither the mela nor an impact term.
              Genuinely marginal -- NOT merely unrelated.
    junk      a word-sense trap fired, OR the text has no Nashik anchor and
              never names the event. Not about this subject at all.

    `weak` and `junk` are a real boundary and it is worth keeping sharp. An
    earlier revision let junk collapse onto "vetoed only", which pushed 1,146
    unrelated rows -- Purandar airport, Thane water cuts, Baramati politics --
    into weak and made that bucket 45% noise.
    """
    keep, tier, _ = classify(text, headline)
    if tier == -1:
        return "junk"

    # Every test below runs on the masked text, for the same reason classify()
    # does: a surname must not supply a geo or core hit.
    masked = mask_ambiguous(text)
    geo = nashik_anchor(masked, headline)
    event = hits(masked, EVENT_KW)

    if not geo:
        # Nothing ties it to the Nashik area.
        if not event:
            return "junk"
        return "precedent" if hits(masked, OTHER_KUMBH_KW) else "core"

    # Nashik-anchored from here.
    if tier == 1:
        return "core"
    if tier == 2:
        return "impact"
    return "weak"
