#!/usr/bin/env python3
"""Sækir furðufréttir úr RSS, endursegir á íslensku með Gemini og býr til static vef í site/."""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import feedparser

ROOT = Path(__file__).parent
DATA = ROOT / "data" / "items.json"
SITE = ROOT / "site"
MAX_ITEMS = 300
MAX_NEW_PER_RUN = int(os.environ.get("MAX_NEW_PER_RUN", "15"))
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite")
API_KEY = os.environ.get("GEMINI_API_KEY", "")
UA = "Mozilla/5.0 (compatible; celeb.is-bot/1.0)"

SOURCES = [
    ("Atlas Obscura", "https://www.atlasobscura.com/feeds/latest"),
    ("Bored Panda", "https://www.boredpanda.com/feed/"),
    ("VICE", "https://www.vice.com/en/rss"),
    ("New York Post", "https://nypost.com/news/feed/"),
    ("Newsweek", "https://www.newsweek.com/rss"),
    ("The Guardian", "https://www.theguardian.com/world/rss"),
    ("E! Online", "https://www.eonline.com/syndication/feeds/rssfeeds/topstories.xml"),
]

PROMPT = """Þú ert ritstjóri á íslenskri vefsíðu sem birtir furðufréttir í þurrum, kaldhæðnum og svörtum húmor, í anda Tyler Durden.
Endursegðu fréttina hér að neðan á íslensku.

Reglur:
- Notaðu AÐEINS staðreyndir sem koma fram í textanum. Bættu engu við og skáldaðu ekkert.
- Kaldhæðnin er í tóninum, ekki í staðreyndunum.
- Ekkert níð um einstaklinga, engin niðurlæging á þolendum, ekkert grafískt ofbeldi.
- Ef fréttin er hvorki furðuleg, absúrd, fyndin né óvænt (t.d. hefðbundin stjórnmál eða efnahagsfréttir): skilaðu {{"skip": true}}.
- Ef fréttin fjallar um dauðsfall, kynferðisofbeldi, börn í hættu eða alvarlegt ofbeldi: skilaðu {{"skip": true}}.
- Titill: hámark 90 stafir. Texti: 2-3 setningar.

Skilaðu JSON: {{"title": "...", "text": "...", "skip": false}}

Titill á frummáli: {title}
Útdráttur: {summary}
"""


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def fetch_candidates():
    for name, url in SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                feed = feedparser.parse(r.read())
        except Exception as e:
            print(f"[viðvörun] {name}: {e}", file=sys.stderr)
            continue
        for e in feed.entries[:15]:
            link = e.get("link")
            if link:
                yield {
                    "source": name,
                    "url": link,
                    "orig_title": clean(e.get("title", "")),
                    "summary": clean(e.get("summary", ""))[:1200],
                }


def gemini(prompt: str):
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8},
    }).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json", "x-goog-api-key": API_KEY}
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.load(r)
    return json.loads(resp["candidates"][0]["content"]["parts"][0]["text"])


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:12]


def render(items):
    cards = "\n".join(
        f"""<article>
<h2><a href="{html.escape(i['url'])}" rel="noopener nofollow" target="_blank">{html.escape(i['title'])}</a></h2>
<p>{html.escape(i['text'])}</p>
<small>{html.escape(i['date'][:10])} · Heimild: {html.escape(i['source'])} · <a href="{html.escape(i['url'])}" rel="noopener nofollow" target="_blank">frumfrétt</a></small>
</article>"""
        for i in items
    )
    page = f"""<!doctype html>
<html lang="is"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>celeb.is – furðufréttir</title>
<meta name="description" content="Furðulegustu fréttir heims, endursagðar með þurrum húmor.">
<style>
body{{background:#111;color:#ddd;font:17px/1.55 Georgia,serif;max-width:720px;margin:0 auto;padding:1rem}}
header{{border-bottom:2px solid #c00;margin-bottom:1.5rem}}
h1{{font:bold 2rem monospace;margin:.5rem 0 0;color:#fff}} header p{{margin:.2rem 0 1rem;color:#888}}
article{{margin:0 0 1.8rem}} h2{{font-size:1.25rem;margin:0 0 .3rem}}
a{{color:#ff5a4d;text-decoration:none}} a:hover{{text-decoration:underline}}
article p{{margin:.2rem 0}} small{{color:#777}} footer{{color:#666;font-size:.8rem;border-top:1px solid #333;padding:1rem 0}}
</style></head><body>
<header><h1>celeb.is</h1><p>Furðufréttir heimsins, endursagðar af vél með engar tilfinningar.</p></header>
<main>{cards}</main>
<footer>Efni er sjálfvirkt endursagt með gervigreind úr opinberum fréttaveitum og getur innihaldið villur. Sjá alltaf frumheimild. Uppfært {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC.</footer>
</body></html>"""
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(page, encoding="utf-8")
    (SITE / "CNAME").write_text("celeb.is\n")


def main():
    items = json.loads(DATA.read_text()) if DATA.exists() else []
    seen = {i["id"] for i in items}
    new = []
    if not API_KEY:
        print("GEMINI_API_KEY vantar, sleppi þýðingu.", file=sys.stderr)
    else:
        for c in fetch_candidates():
            if len(new) >= MAX_NEW_PER_RUN:
                break
            cid = item_id(c["url"])
            if cid in seen:
                continue
            seen.add(cid)
            try:
                out = gemini(PROMPT.format(title=c["orig_title"], summary=c["summary"] or "(enginn)"))
            except Exception as e:
                print(f"[viðvörun] gemini: {e}", file=sys.stderr)
                time.sleep(5)
                continue
            if out.get("skip") or not out.get("title") or not out.get("text"):
                continue
            new.append({
                "id": cid, "url": c["url"], "source": c["source"],
                "title": out["title"].strip(), "text": out["text"].strip(),
                "date": datetime.now(timezone.utc).isoformat(),
            })
            time.sleep(4)  # halda sig innan gjaldfrjálsra takmarkana
    items = (new + items)[:MAX_ITEMS]
    # skráðar slóðir sem var sleppt eru ekki geymdar; þær gætu verið endurmetnar síðar, sem er í lagi
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    render(items)
    print(f"{len(new)} nýjar, {len(items)} samtals")


if __name__ == "__main__":
    main()
