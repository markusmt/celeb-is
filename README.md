# celeb.is

Sjálfvirkur furðufréttavefur. `run.py` sækir RSS, endursegir á íslensku með Gemini og býr til static vef í `site/`. GitHub Actions keyrir þetta á 3 klst. fresti og birtir á GitHub Pages.

## Uppsetning

1. Sæktu ókeypis API-lykil á https://aistudio.google.com/apikey (Gemini API er sér frá Google Cloud/Gemini áskrift; gjaldfrjálsa þrepið dugar fyrir þetta magn).
2. Búðu til GitHub repo og push-aðu: `gh repo create celeb-is --public --source . --push`
3. `gh secret set GEMINI_API_KEY`
4. Settings → Pages → Source: **GitHub Actions**. Keyrðu workflow handvirkt: `gh workflow run update.yml`
5. Custom domain: settu `celeb.is` í Pages stillingar og bættu DNS færslum við hjá ISNIC/skráningaraðila (A: 185.199.108.153, .109.153, .110.153, .111.153).

## Keyra staðbundið

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
GEMINI_API_KEY=... .venv/bin/python run.py && open site/index.html
```

Heimildir eru í `SOURCES` í `run.py`; ritstjórnartónn og reglur í `PROMPT`.
