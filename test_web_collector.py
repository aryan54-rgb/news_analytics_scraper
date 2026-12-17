"""Fixture tests for web_collector and the gnews_slicer upgrade. No network.

    python -m pytest test_web_collector.py -q
"""

import json
import sqlite3
from collections import Counter

import pytest

from scrapers import gnews_slicer, web_collector as wc

BODY = ("नाशिक कुंभमेळा 2027 साठी साधुग्राम आणि गोदावरी घाटांची तयारी सुरू आहे. " * 6).strip()
EN = ("Nashik Kumbh Mela 2027: preparations for the Sadhugram and the Godavari ghats are underway. " * 5).strip()


def page(body, ld=None, extra=""):
    ld_tag = f'<script type="application/ld+json">{json.dumps(ld)}</script>' if ld else ""
    return (f'<html><head><title>T</title><meta property="og:title" content="Kumbh prep">'
            f'<meta property="article:published_time" content="2026-05-01T10:00:00+05:30">'
            f'{ld_tag}</head><body><nav>Home About</nav>{extra}{body}</body></html>')


def test_extract_wordpress_style_page():
    art = wc.extract_article(page(f'<article><div class="entry-content"><p>{EN}</p></div></article>'))
    assert art["title"] == "Kumbh prep"
    assert art["published_iso"].startswith("2026-05-01")
    assert "Sadhugram" in art["body"] and "Home About" not in art["body"]


def test_extract_blogger_style_page():
    art = wc.extract_article(page(f'<div class="post-body"><p>{EN}</p></div>'))
    assert "Godavari" in art["body"]


def test_jsonld_is_fallback_only():
    ld = {"@type": "NewsArticle", "headline": "H", "datePublished": "2026-01-02",
          "articleBody": EN + " Download our app now!", "author": {"name": "A"}}
    # DOM text wins over a promo-polluted articleBody (CLAUDE.md invariant 2)...
    art = wc.extract_article(page(f"<article><p>{EN}</p></article>", ld))
    assert "Download our app" not in art["body"] and art["author"] == "A"
    # ...but JSON-LD is used when the DOM has nothing.
    art = wc.extract_article(page("<div></div>", ld))
    assert "Sadhugram" in art["body"] and art["published_iso"] == "2026-01-02"


def test_devanagari_round_trips():
    art = wc.extract_article(page(f"<article><p>{BODY}</p></article>"))
    assert "कुंभमेळा" in art["body"] and "à¤" not in art["body"]


@pytest.mark.parametrize("url,expected", [
    ("https://www.pib.gov.in/PressReleasePage.aspx?PRID=1", "official"),
    ("https://nmc.nic.in/x", "official"),
    ("https://someone.blogspot.com/2026/a.html", "blog"),
    ("https://medium.com/@a/b", "blog"),
    ("https://www.swarajyamag.com/x", "magazine"),
    ("https://example.org/x", "web"),
])
def test_content_type_for(url, expected):
    assert wc.content_type_for(url) == expected


@pytest.mark.parametrize("url,skipped", [
    ("https://www.esakal.com/nashik/x", True),
    ("https://m.timesofindia.indiatimes.com/x", True),   # subdomains of a dedicated host are skipped too
    ("https://timesofindia.indiatimes.com/x", True),
    ("https://news.google.com/rss/articles/abc", True),
    ("https://travelblog.example/x", False),
    ("not a url", True),
])
def test_skip_domains(url, skipped):
    assert wc.is_skipped(url) is skipped


def make_db():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE seen (url TEXT PRIMARY KEY, status TEXT)")
    con.execute("CREATE TABLE articles (url TEXT PRIMARY KEY, payload TEXT)")
    return con


def stats():
    return Counter(kept=0, rejected=0, dupe=0, skipped=0, robots=0, error=0)


def test_store_keeps_nashik_page_and_tags_blog():
    con, st = make_db(), stats()
    html = page(f"<article><p>{EN}</p></article>")
    assert wc.store(con, {"url": "https://x.blogspot.com/2026/a.html", "html": html}, st)
    rec = json.loads(con.execute("SELECT payload FROM articles").fetchone()[0])
    assert rec["content_type"] == "blog" and rec["source"] == "web_x.blogspot.com"
    # A second pass is a dupe, not a second row.
    assert not wc.store(con, {"url": "https://x.blogspot.com/2026/a.html", "html": html}, st)
    assert st["dupe"] == 1


def test_store_rejects_prayagraj_and_zodiac():
    con, st = make_db(), stats()
    prayag = "Prayagraj Maha Kumbh Mela 2025 crowd management and the Sangam ghats. " * 8
    assert not wc.store(con, {"url": "https://a.example/p", "html": page(f"<article><p>{prayag}</p></article>")}, st)
    zodiac = "Kumbh rashi horoscope today: Aquarius zodiac predictions for the week. " * 8
    assert not wc.store(con, {"url": "https://a.example/kumbha-rashi", "html": page(f"<article><p>{zodiac}</p></article>")}, st)
    assert st["rejected"] == 2 and st["kept"] == 0


def test_store_skips_dedicated_hosts_without_fetching():
    con, st = make_db(), stats()
    assert not wc.store(con, {"url": "https://www.esakal.com/x"}, st)   # no html, would fetch if not skipped
    assert st["skipped"] == 1


def test_month_windows_cover_range_exactly():
    from datetime import date
    w = list(wc._month_windows(date(2026, 1, 15), date(2026, 3, 10)))
    assert w[0] == (date(2026, 1, 15), date(2026, 1, 31))
    assert w[-1] == (date(2026, 3, 1), date(2026, 3, 10)) and len(w) == 3


def test_gnews_decode_returns_empty_on_failure(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(gnews_slicer.SESSION, "get", boom)
    assert gnews_slicer.decode_gnews_url("https://news.google.com/rss/articles/abc?oc=5") == ""


def test_gnews_content_type_never_labels_a_newspaper_web():
    assert gnews_slicer._gnews_content_type("https://www.freepressjournal.in/x") == "news"
    assert gnews_slicer._gnews_content_type("https://pib.gov.in/x") == "official"
