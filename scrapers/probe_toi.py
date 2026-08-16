import os, re, sys, requests
from collections import Counter
from bs4 import BeautifulSoup
from datetime import date, datetime

BASE = "https://timesofindia.indiatimes.com"
EPOCH = date(1899, 12, 30)
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                   " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
     "Accept-Language": "en-IN,en;q=0.9"}
ART = re.compile(r"/articleshow/(\d+)\.cms")

def probe(label, url):
    print("\n" + "=" * 70)
    print(f"{label}\n  {url}")
    try:
        r = requests.get(url, headers=H, timeout=30)
    except Exception as e:
        print("  !! failed:", e); return
    print(f"  status {r.status_code} | final {r.url}")
    print(f"  bytes  {len(r.text)}")
    if r.status_code != 200:
        return
    soup = BeautifulSoup(r.text, "lxml")
    links = soup.find_all("a", href=True)
    arts = [a for a in links if ART.search(a["href"])]
    print(f"  links {len(links)} | articleshow {len(arts)}")
    if links and not arts:
        pats = Counter("/".join([s for s in a["href"].split("/") if s][:2])[:45]
                       for a in links[:400])
        print("  href patterns:")
        for p, c in pats.most_common(12):
            print(f"     {c:>4}  {p}")
    for a in arts[:5]:
        print(f"     {a.get_text(' ', strip=True)[:55]!r} -> {a['href'][:75]}")
    print("  title:", (soup.title.get_text(strip=True) if soup.title else "")[:85])
    os.makedirs("debug", exist_ok=True)
    p = "debug/" + re.sub(r"\W+", "_", label.lower())[:40] + ".html"
    open(p, "w", encoding="utf-8").write(r.text)
    print("  saved:", p)

d = datetime.strptime(sys.argv[1], "%Y-%m-%d").date() if len(sys.argv) > 1 else date.today()
s = (d - EPOCH).days
print(f"probing {d} (serial {s})")
probe("archive day", f"{BASE}/{d.year}/{d.month}/{d.day}/archivelist/year-{d.year},month-{d.month},starttime-{s}.cms")
probe("archive month", f"{BASE}/{d.year}/{d.month}/archivelist/year-{d.year},month-{d.month}.cms")
probe("nashik city", f"{BASE}/city/nashik")
probe("kumbh topic", f"{BASE}/topic/nashik-kumbh-mela")
probe("gnews rss", "https://news.google.com/rss/search?q=nashik+kumbh+site:timesofindia.indiatimes.com&hl=en-IN&gl=IN&ceid=IN:en")