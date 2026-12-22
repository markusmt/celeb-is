#!/usr/bin/env python3
"""Sækir furðufréttir úr RSS, endursegir á íslensku með Gemini og býr til static vef í site/."""
import base64
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser

ROOT = Path(__file__).parent
DATA = ROOT / "data" / "items.json"
SITE = ROOT / "site"
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", "28"))
MAX_TRIES = int(os.environ.get("MAX_TRIES", "60"))
SEEN = ROOT / "data" / "seen.json"
MAX_NEW_PER_RUN = int(os.environ.get("MAX_NEW_PER_RUN", "15"))
MODELS = [os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite"), "gemini-flash-lite-latest", "gemini-flash-latest"]
API_KEY = os.environ.get("GEMINI_API_KEY", "")
UA = "Mozilla/5.0 (compatible; celeb.is-bot/1.0)"

SOURCES = [
    ("Atlas Obscura", "https://www.atlasobscura.com/feeds/latest"),
    ("Bored Panda", "https://www.boredpanda.com/feed/"),
    ("VICE", "https://www.vice.com/en/rss"),
    ("New York Post", "https://nypost.com/news/feed/"),
    ("Newsweek", "https://www.newsweek.com/rss"),
    ("The Guardian", "https://www.theguardian.com/world/rss"),
    ("The Guardian Politics", "https://www.theguardian.com/politics/rss"),
    ("Vísir", "https://www.visir.is/rss/allt"),
    ("RÚV", "https://www.ruv.is/rss/frettir"),
    ("mbl.is", "https://www.mbl.is/feeds/fp/"),
    ("E! Online", "https://www.eonline.com/syndication/feeds/rssfeeds/topstories.xml"),
]

# Bannlisti fyrir viðkvæm efni: hafnað áður en nokkuð fer til gervigreindar
BLOCKED = re.compile(
    r"(dá(inn|in|nir|ið)\b|látin|látið|andlát|bana|morð|myrt|manndráp|slys|banaslys|drukkn|sjálfsvíg|"
    r"lögregl|handtek|fangels|ákær|dóm(ur|i|ar|ur)\b|árás|nauðg|kynferð|ofbeld|barn(a)?(ní|vernd)|"
    r"mansal|fangabúð|mislinga|smit|sóttkv|hræ\b|sjúkdóm|felld|ísbirn|hundaæði|bólusetn|innbrot|þjófn|fíkni|eitur|hótun|kæra\b|"
    r"leit(ar)? að|saknað|eldsvoð|bruni|slasa|sjúkrahús|krabba|covid|stríð|árásir|hryðju|"
    r"\b(dead|dies|died|death|killed|murder|suicide|rape|abuse|shooting|stabbed|corpse|"
    r"fatal|victim|war|terror|massacre|assault|obituary)\b)",
    re.I,
)

AVOID_RULE = "- Fjölbreytni: þessi orð og frasar eru orðin þreytt vegna endurtekninga: {avoid}. Þú mátt nota í mesta lagi eitt þeirra í fréttinni og helst ekkert; leitaðu að ferskara orðalagi, en ekki fórna húmornum eða kaldhæðninni. Ekki láta alla texta enda á sömu tegund af lokasetningu."

PROOF = """Þú ert prófarkalesari og málfarsráðunautur á íslenskum vef. Hér er stutt frétt með kaldhæðnum tón. Farðu yfir hana:
- Lagaðu málfar, beygingar og orðalag svo textinn sé eðlilegur og góð íslenska.
- Hver setning þarf að meika fullkomlega sens og hafa skýra merkingu. Skrifaðu óskýrar, þvingaðar eða þýðingarlegar setningar upp á nýtt, eða fjarlægðu þær.
- Haltu kaldhæðninni þurri og snjallri, en sleppa orðaleikjum sem ganga ekki upp á íslensku.
- Bættu engum nýjum staðreyndum við og breyttu ekki staðreyndum. Fjarlægðu öll ártöl sem standa ekki í upprunalega textanum (frumtexti: {orig}).
{avoid_rule}
- 4-6 setningar. Ef ekki er hægt að gera textann skýran og góðan: skilaðu {{"ok": false}}.

Skilaðu JSON: {{"title": "...", "text": "...", "ok": true}}

Titill: {title}
Texti: {text}
"""

PROMPT = """Þú ert ritstjóri á íslenskri vefsíðu sem birtir furðufréttir í þurrum, kaldhæðnum og svörtum húmor, í anda Tyler Durden.
Endursegðu fréttina hér að neðan á íslensku.

Reglur:
- Í dag er {today}. Nefndu ALDREI ártal, dagsetningu eða tímasetningu nema hún standi orðrétt í textanum hér að neðan; ekki giska á ár. Notaðu frekar „í ár“, „nýlega“ eða slepptu því.
- Notaðu AÐEINS staðreyndir sem koma fram í textanum. Bættu engu við og skáldaðu ekkert.
- Kaldhæðnin er í tóninum, ekki í staðreyndunum. Skrifaðu mjög kaldhæðið: þurr háðsleg útúrdúr, ýkt hógværð, og athugasemdir eins og þreyttur ritstjóri sem hefur séð allt.
- Ekkert níð um einstaklinga, engin niðurlæging á þolendum, ekkert grafískt ofbeldi.
- Ef fréttin er hvorki furðuleg, absúrd, fyndin né óvænt (t.d. hefðbundnar efnahagsfréttir eða venjuleg stefnumál): skilaðu {{"skip": true}}.
- Íslenskar fréttir: skilaðu {{"skip": true}} nema fréttin sé létt, skemmtileg eða skrýtin (dýr, veður, menning, tækni, skemmtanalíf, mannlegt og meinlaust). Slepptu öllu um glæpi, lögreglu, dómsmál, slys, veikindi, nafngreindar einkapersónur. Stjórnmálamenn eru undantekning, sjá næstu reglu.
- Stjórnmálamenn og opinberar persónur: birtu AÐEINS ef fréttin snýst um raunverulegt klúður, mismæli, furðuleg eða þversagnakennd ummæli, vandræðalega uppákomu eða sjálfsmark stjórnmálamanns. Þá MÁ gera grín af fullum krafti, en bara að opinberri hegðun og orðum sem koma fram í textanum; aldrei að útliti, heilsu, fjölskyldu eða einkalífi, og ekkert skáldað. Allar aðrar pólitískar fréttir (stefna, tölur, verðbólga, fjárlög, fundir, yfirlýsingar, almennar fréttir um stjórnmál): skilaðu {{"skip": true}}.
- Ef fréttin fjallar um dauðsfall, kynferðisofbeldi, börn í hættu eða alvarlegt ofbeldi: skilaðu {{"skip": true}}.
{avoid_rule}
- Titill: hámark 90 stafir. Texti: 4-6 setningar, í lengri og lifandi stíl.

Skilaðu JSON: {{"title": "...", "text": "...", "skip": false}}

Titill á frummáli: {title}
Útdráttur: {summary}
"""


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def entry_image(e):
    for key in ("media_content", "media_thumbnail"):
        for m in e.get(key, []) or []:
            u = m.get("url", "")
            if u.startswith("https://") and m.get("type", "image/").startswith("image"):
                return u
    for en in e.get("enclosures", []) or []:
        if en.get("type", "").startswith("image") and en.get("href", "").startswith("https://"):
            return en["href"]
    raw = e.get("summary", "") + " ".join(c.get("value", "") for c in e.get("content", []) or [])
    m = re.search(r'<img[^>]+src=["\'](https://[^"\']+)', raw)
    return m.group(1) if m else ""


def fetch_source(name, url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            feed = feedparser.parse(r.read())
    except Exception as e:
        print(f"[viðvörun] {name}: {e}", file=sys.stderr)
        return
    for e in feed.entries[:25]:
        link = e.get("link")
        title = clean(e.get("title", ""))
        if link and not BLOCKED.search(title + " " + clean(e.get("summary", ""))):
            yield {
                "source": name,
                "url": link,
                "orig_title": clean(e.get("title", "")),
                "summary": clean(e.get("summary", ""))[:1200],
                "image": entry_image(e),
            }


def fetch_candidates():
    # sækja til skiptis úr öllum heimildum svo íslenskar fréttir drukkni ekki
    queues = [list(fetch_source(n, u)) for n, u in SOURCES]
    while any(queues):
        for q in queues:
            if q:
                yield q.pop(0)


def gemini(prompt: str, image: tuple = None):
    parts = [{"text": prompt}]
    if image:
        parts.append({"inline_data": {"mime_type": image[0], "data": image[1]}})
    body = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8},
    }).encode()
    last = None
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json", "x-goog-api-key": API_KEY}
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                resp = json.load(r)
            return json.loads(resp["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as e:
            last = e
    raise last


FOCUS_PROMPT = """Myndin fylgir frétt. Finndu hvað á helst að vera sýnilegt ef myndin er skorin í breiða, lága ræmu:
andlit fólks (ef einhver sjást, miðjan á öllum andlitunum), annars aðalviðfangsefnið.
Skilaðu JSON: {"x": 0-100, "y": 0-100} þar sem x er lárétt miðja (0 vinstri, 100 hægri) og y lóðrétt miðja (0 efst, 100 neðst) á þessu svæði."""
DEFAULT_FOCUS = "50% 25%"


def focus_point(url: str) -> str:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 celeb.is"})
        with urllib.request.urlopen(req, timeout=20) as r:
            mime = r.headers.get_content_type()
            data = r.read(4_000_000)
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            return DEFAULT_FOCUS
        out = gemini(FOCUS_PROMPT, (mime, base64.b64encode(data).decode()))
        x = max(0, min(100, int(float(out["x"]))))
        y = max(0, min(100, int(float(out["y"]))))
        return f"{x}% {y}%"
    except Exception as e:
        print(f"[viðvörun] myndgreining: {str(e)[:80]}", file=sys.stderr)
        return ""


WORD = re.compile(r"[\wáéíóúýþæöðÁÉÍÓÚÝÞÆÖÐ]+")
BASE_AVOID = ["við getum öll andað léttar", "við bíðum spennt"]


COMMON = {"í stað þess að", "til þess að", "fyrir þá sem", "það er ekki", "þrátt fyrir að", "ekki síst vegna"}


def overused(items, n_recent=60):
    # frasar sem koma fyrir í mörgum nýlegum fréttum
    recent = sorted(items, key=lambda x: x["date"], reverse=True)[:n_recent]
    words, grams = {}, {}
    for i in recent:
        t = [w.lower() for w in WORD.findall(i["text"])]
        for w in {w for w in t if len(w) >= 9}:
            words[w] = words.get(w, 0) + 1
        for n in (3, 4):
            for g in {" ".join(t[k:k + n]) for k in range(len(t) - n + 1)}:
                if g not in COMMON:
                    grams[g] = grams.get(g, 0) + 1
    found = [w for w, c in words.items() if c >= 15] + [g for g, c in grams.items() if c >= 6]
    found.sort(key=lambda s: -len(s))
    kept = []
    for f in found:
        if not any(f in k for k in kept):
            kept.append(f)
    return list(dict.fromkeys(BASE_AVOID + kept))[:12]


def avoid_rule(avoid):
    return AVOID_RULE.format(avoid=", ".join(f"„{a}“" for a in avoid))


def is_small(u: str) -> bool:
    return "width=140" in u or "rs:fill:300" in u or "arvakur.is/frimg" in u


def full_image(page_url: str, current: str) -> str:
    # RSS gefur oft smámynd; Guardian birtir fulla stærð í JSON-LD á fréttasíðunni
    if "arvakur.is/frimg" in current:
        try:
            req = urllib.request.Request(page_url, headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
            with urllib.request.urlopen(req, timeout=20) as r:
                h = r.read(700000).decode("utf8", "ignore")
            m = re.search(r'og:image"[^>]*content="([^"]+)', h) or re.search(r'content="([^"]+)"[^>]*property="og:image', h)
            return html.unescape(m.group(1)) if m else current
        except Exception as e:
            print(f"[viðvörun] stór mynd: {str(e)[:60]}", file=sys.stderr)
            return current
    if "width=140" not in current:
        return current
    try:
        req = urllib.request.Request(page_url, headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
        with urllib.request.urlopen(req, timeout=20) as r:
            h = r.read(700000).decode("utf8", "ignore")
        m = re.search(r'"image":\s*\[([^\]]*)\]', h)
        urls = [u for u in re.findall(r'"(https[^"]+)"', m.group(1)) if "overlay" not in u and "height=" not in u] if m else []
        return urls[-1].replace("\\u0026", "&") if urls else current
    except Exception as e:
        print(f"[viðvörun] stór mynd: {str(e)[:60]}", file=sys.stderr)
        return current


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:12]


def img(i):
    if not i.get("image"):
        return ""
    pos = html.escape(i.get("focus") or DEFAULT_FOCUS)
    cls = ' class="small"' if is_small(i["image"]) else ""
    return f'<img{cls} src="{html.escape(i["image"])}" alt="" loading="lazy" referrerpolicy="no-referrer" style="object-position:{pos}">\n'


DAYS = ["mánudagur", "þriðjudagur", "miðvikudagur", "fimmtudagur", "föstudagur", "laugardagur", "sunnudagur"]
MONTHS = ["janúar", "febrúar", "mars", "apríl", "maí", "júní", "júlí", "ágúst", "september", "október", "nóvember", "desember"]


ON = ' class="on"'


def grp(d, today):
    return "0" if d == today else "1" if d == today - timedelta(days=1) else "2"


def day_label(d, today):
    if d == today:
        return "Í dag"
    if d == today - timedelta(days=1):
        return "Í gær"
    return f"{DAYS[d.weekday()].capitalize()} {d.day}. {MONTHS[d.month - 1]}"


BASE = "https://celeb.is"
SHARE_JS = """<script>
document.querySelectorAll(".native").forEach(function(b){if(navigator.share)b.hidden=false});
document.addEventListener("click",function(e){var b=e.target.closest("[data-share],[data-copy]");if(!b)return;e.preventDefault();
if(b.dataset.share){navigator.share({title:b.dataset.title,url:b.dataset.share}).catch(function(){})}
else{var u=b.dataset.copy,o=b.textContent,done=function(){b.textContent="Afritað ✓";setTimeout(function(){b.textContent=o},2000)};
if(navigator.clipboard){navigator.clipboard.writeText(u).then(done)}else{prompt("Afritaðu hlekkinn",u)}}});
</script>"""
STYLE = """body{background:#111;color:#ddd;font:17px/1.55 Georgia,serif;max-width:720px;margin:0 auto;padding:1rem}
header{border-bottom:2px solid #c00;margin-bottom:1.5rem}
h1{font:bold 2rem monospace;margin:.5rem 0 0} h1 a{color:#fff}
a{color:#ff5a4d;text-decoration:none} a:hover{text-decoration:underline}
img.hero{width:100%;max-height:420px;object-fit:cover;border-radius:4px;margin-bottom:.5rem}
small{color:#777} .share{background:none;border:1px solid #555;color:#ccc;border-radius:99px;padding:.2rem .8rem;font:.8rem monospace;cursor:pointer;margin:.4rem .4rem 0 0;display:inline-block}
.share:hover{border-color:#ff5a4d;color:#ff5a4d} footer{color:#666;font-size:.8rem;border-top:1px solid #333;padding:1rem 0;margin-top:2rem}"""


def share_html(i):
    u = f"{BASE}/frett/{i['id']}/"
    q = urllib.parse.quote(u, safe="")
    t = html.escape(i["title"])
    return (
        f'<span class="shr"><button class="share native" data-share="{u}" data-title="{t}" hidden>Deila</button>'
        f'<a class="share" href="https://www.facebook.com/sharer/sharer.php?u={q}" target="_blank" rel="noopener">Facebook</a>'
        f'<a class="share" href="https://twitter.com/intent/tweet?url={q}&amp;text={urllib.parse.quote(i["title"])}" target="_blank" rel="noopener">X</a>'
        f'<button class="share" data-copy="{u}">Afrita hlekk</button></span>'
    )


def render_post(i):
    url = f"{BASE}/frett/{i['id']}/"
    t, tx = html.escape(i["title"]), html.escape(i["text"])
    og_img = f'<meta property="og:image" content="{html.escape(i.get("image") or BASE + "/og.png")}">'

    hero = f'<img class="hero{" small" if is_small(i["image"]) else ""}" src="{html.escape(i["image"])}" alt="" referrerpolicy="no-referrer" style="object-position:{html.escape(i.get("focus") or DEFAULT_FOCUS)}">' if i.get("image") else ""
    desc = html.escape(i["text"][:200])
    page = f"""<!doctype html>
<html lang="is"><head><meta charset="utf-8">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/favicon.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t} – celeb.is</title>
<link rel="canonical" href="{url}">
<meta name="description" content="{desc}">
<meta property="og:type" content="article"><meta property="og:site_name" content="celeb.is">
<meta property="og:title" content="{t}"><meta property="og:description" content="{desc}"><meta property="og:url" content="{url}">
{og_img}
<meta name="twitter:card" content="summary_large_image">
<style>{STYLE}</style></head><body>
<header><h1><a href="/">celeb.is</a></h1></header>
<article>{hero}<h2>{t}</h2><p>{tx}</p>
<small>{html.escape(i['date'][:10])} · Heimild: {html.escape(i['source'])} · <a href="{html.escape(i['url'])}" rel="noopener nofollow" target="_blank">frumfrétt</a></small>
<p>{share_html(i)}</p></article>
<p><a class="share" href="/">← Sjá allar fréttir á celeb.is</a></p>
<footer>Endursögn af fréttum heimsins. Hver frétt vísar í heimild sína.</footer>
{SHARE_JS}
</body></html>"""
    d = SITE / "frett" / i["id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(page, encoding="utf-8")


def render(items):
    SITE.mkdir(exist_ok=True)
    shutil.copy(ROOT / "static" / "og.png", SITE / "og.png")
    for f in ("favicon.ico", "favicon.png", "apple-touch-icon.png"):
        shutil.copy(ROOT / "static" / f, SITE / f)
    for i in items:
        render_post(i)
    urls = "".join(f"<url><loc>{BASE}/</loc></url>" + "".join(f"<url><loc>{BASE}/frett/{i['id']}/</loc><lastmod>{i['date'][:10]}</lastmod></url>" for i in items) for _ in [0])
    SITE.mkdir(exist_ok=True)
    (SITE / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    (SITE / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n")
    today = datetime.now(timezone.utc).date()
    parts, cur = [], None
    for i in sorted(items, key=lambda x: x["date"], reverse=True):
        d = datetime.fromisoformat(i["date"]).date()
        if d != cur:
            cur = d
            parts.append(f'<h3 class="day" data-g="{grp(d, today)}">{html.escape(day_label(d, today))}</h3>')
        parts.append(
            f"""<article data-t="{html.escape(i['date'])}" data-g="{grp(d, today)}">
{img(i)}<h2><a href="/frett/{i['id']}/">{html.escape(i['title'])}</a></h2>
<p>{html.escape(i['text'])}</p>
<small>{html.escape(i['date'][:10])} · Heimild: {html.escape(i['source'])} · <a href="{html.escape(i['url'])}" rel="noopener nofollow" target="_blank">frumfrétt</a></small>
<div>{share_html(i)}</div>
</article>"""
        )
    cards = "\n".join(parts)
    cnt = {"0": 0, "1": 0, "2": 0}
    for i in items:
        cnt[grp(datetime.fromisoformat(i["date"]).date(), today)] += 1
    tabs = [("", "Allt", len(items)), ("0", "Í dag", cnt["0"]), ("1", "Í gær", cnt["1"]), ("2", "Eldri", cnt["2"])]
    nav = '<nav class="filt"><span class="lbl">Fréttir:</span>' + "".join(
        f'<button data-g="{g}"{ON if not g else ""}>{n} ({c})</button>' for g, n, c in tabs if c or not g
    ) + "</nav>"
    newest = max((i["date"] for i in items), default="")
    page = f"""<!doctype html>
<html lang="is"><head><meta charset="utf-8">
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" href="/favicon.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>celeb.is – besta fréttaveita heims</title>
<link rel="canonical" href="{BASE}/">
<meta property="og:type" content="website"><meta property="og:site_name" content="celeb.is"><meta property="og:title" content="celeb.is – besta fréttaveita heims"><meta property="og:description" content="Besta fréttaveita heims. Fréttirnar eins og þær eiga að vera sagðar."><meta property="og:url" content="{BASE}/"><meta property="og:image" content="{BASE}/og.png"><meta name="twitter:card" content="summary_large_image">
<meta name="description" content="Besta fréttaveita heims. Fréttirnar eins og þær eiga að vera sagðar.">
<style>
body{{background:#111;color:#ddd;font:17px/1.55 Georgia,serif;max-width:720px;margin:0 auto;padding:1rem}}
header{{border-bottom:2px solid #c00;margin-bottom:1.5rem}}
h1{{font:bold 2rem monospace;margin:.5rem 0 0;color:#fff}} header p{{margin:.2rem 0 1rem;color:#888}}
article{{margin:0 0 1.8rem}} h2{{font-size:1.25rem;margin:0 0 .3rem}}
a{{color:#ff5a4d;text-decoration:none}} a:hover{{text-decoration:underline}}
.day{{font:bold 1.1rem monospace;color:#fff;background:#222;border-left:4px solid #c00;padding:.4rem .7rem;margin:2.2rem 0 1rem;text-transform:uppercase;letter-spacing:.05em}}
.seen{{text-align:center;color:#fff;font:bold 1.05rem monospace;border-top:2px dashed #c00;border-bottom:2px dashed #c00;padding:.6rem 0;margin:1.5rem 0;letter-spacing:.04em}}
.filt{{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem;margin:0 0 1rem;position:sticky;top:0;background:#111;padding:.5rem 0;z-index:5}}
.filt .lbl{{color:#888;font:.85rem monospace;margin-right:.2rem}}
.filt button{{background:#1d1d1d;color:#ccc;border:1px solid #333;border-radius:99px;padding:.3rem .8rem;font:.85rem monospace;cursor:pointer}}
.filt button.on{{background:#c00;color:#fff;border-color:#c00}}
article.new h2::before{{content:"NÝTT ";color:#fff;background:#c00;font:.65rem monospace;padding:.1rem .35rem;border-radius:3px;vertical-align:middle;margin-right:.4rem}}
.share{{background:none;border:1px solid #555;color:#ccc;border-radius:99px;padding:.2rem .8rem;font:.8rem monospace;cursor:pointer;margin:.4rem .4rem 0 0;display:inline-block}} .share:hover{{border-color:#ff5a4d;color:#ff5a4d}}
article img.small{{width:300px;max-width:100%;height:auto;max-height:none}}
article p{{margin:.2rem 0}} article img{{width:100%;max-height:360px;object-fit:cover;border-radius:4px;margin-bottom:.5rem}} small{{color:#777}} footer{{color:#666;font-size:.8rem;border-top:1px solid #333;padding:1rem 0}}
</style></head><body>
<header><h1>celeb.is</h1><p>Besta fréttaveita heims. Fréttirnar eins og þær eiga að vera sagðar.</p></header>
{nav}
<main>{cards}</main>
<footer>Endursögn af fréttum heimsins. Hver frétt vísar í heimild sína. Uppfært {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC.</footer>
{SHARE_JS}
<script>
(function(){{var k="celeb_seen",n="{newest}",prev=sessionStorage.getItem(k)||localStorage.getItem(k);
sessionStorage.setItem(k,prev||"");localStorage.setItem(k,n);
if(!prev)return;var as=document.querySelectorAll("main article"),first=null,fresh=0;
as.forEach(function(a){{if(a.dataset.t>prev){{a.classList.add("new");fresh++}}else if(!first)first=a}});
if(fresh&&first){{var d=document.createElement("div");d.className="seen";d.textContent="Eldri fréttir hér fyrir neðan";
var h=first.previousElementSibling;var at=(h&&h.className==="day")?h:first;at.parentNode.insertBefore(d,at);}}}})();
(function(){{var bs=document.querySelectorAll(".filt button"),els=document.querySelectorAll("main article,main .day");
bs.forEach(function(b){{b.onclick=function(){{var g=b.dataset.g;bs.forEach(function(x){{x.classList.toggle("on",x===b)}});
els.forEach(function(e){{e.hidden=!!g&&e.dataset.g!==g}});var s=document.querySelector(".seen");if(s)s.hidden=!!g;}}}});
}})();
</script>
</body></html>"""
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(page, encoding="utf-8")
    (SITE / "CNAME").write_text("celeb.is\n")


def main():
    items = json.loads(DATA.read_text()) if DATA.exists() else []
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    seen |= {i["id"] for i in items}
    avoid = overused(items)
    new, tries = [], 0
    if not API_KEY:
        print("GEMINI_API_KEY vantar, sleppi þýðingu.", file=sys.stderr)
    else:
        for c in fetch_candidates():
            if len(new) >= MAX_NEW_PER_RUN or tries >= MAX_TRIES:
                break
            cid = item_id(c["url"])
            if cid in seen:
                continue
            seen.add(cid)
            tries += 1
            try:
                out = gemini(PROMPT.format(avoid_rule=avoid_rule(avoid), today=datetime.now(timezone.utc).strftime("%Y-%m-%d"), title=c["orig_title"], summary=c["summary"] or "(enginn)"))
            except Exception as e:
                print(f"[viðvörun] gemini: {e}", file=sys.stderr)
                time.sleep(5)
                continue
            if out.get("skip") or not out.get("title") or not out.get("text"):
                continue
            try:
                fixed = gemini(PROOF.format(avoid_rule=avoid_rule(avoid), title=out["title"], text=out["text"], orig=(c["orig_title"] + " " + c["summary"])[:600]))
            except Exception as e:
                print(f"[viðvörun] yfirlestur: {e}", file=sys.stderr)
                fixed = None
            if isinstance(fixed, dict):
                if not fixed.get("ok", True):
                    continue
                if fixed.get("title") and fixed.get("text"):
                    out = fixed
            src = c["orig_title"] + " " + c["summary"]
            if set(re.findall(r"\b(?:19|20)\d\d\b", out["title"] + " " + out["text"])) - set(re.findall(r"\b(?:19|20)\d\d\b", src)):
                print(f"[viðvörun] ártal sem er ekki í heimild, sleppi: {out['title']}", file=sys.stderr)
                continue
            new.append({
                "id": cid, "url": c["url"], "source": c["source"],
                "image": full_image(c["url"], c.get("image", "")), "focus": "", "title": out["title"].strip(), "text": out["text"].strip(),
                "date": datetime.now(timezone.utc).isoformat(),
            })
            time.sleep(4)  # halda sig innan gjaldfrjálsra takmarkana
    for i in [x for x in items if x.get("image") and ("width=140" in x["image"] or "arvakur.is/frimg" in x["image"])][:25]:
        i["image"] = full_image(i["url"], i["image"])
        i["focus"] = ""
    if API_KEY:
        todo = [i for i in items if i.get("image") and not i.get("focus")][:20]
        fails = 0
        for i in todo:
            i["focus"] = focus_point(i["image"])
            fails = fails + 1 if not i["focus"] else 0
            if fails >= 3:
                break
            time.sleep(4)
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    items = [i for i in new + items if datetime.fromisoformat(i["date"]) >= cutoff]
    SEEN.write_text(json.dumps(sorted(seen)[-3000:]))
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    render(items)
    print(f"{len(new)} nýjar, {len(items)} samtals")


if __name__ == "__main__":
    main()
