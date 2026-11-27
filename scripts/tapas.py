"""Robot diario de Cunillita.

1. Verifica en kiosko.net qué código y qué fecha tiene cada tapa del catálogo
   y lo guarda en tapas/kiosko.json (la app lo usa para cargar rápido y bien).
2. Saca una "tapa" (captura de la parte de arriba, como en el celu) de cada
   página de fuentes.json y la guarda en tapas/web/<id>/<fecha>.jpg.
   Guarda los últimos DIAS_WEB días y el índice en tapas/web/index.json.
"""
import asyncio
import datetime as dt
import json
import pathlib
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

RAIZ = pathlib.Path(__file__).resolve().parent.parent
TAPAS = RAIZ / "tapas"
WEB = TAPAS / "web"
DIAS_WEB = 10
ATRAS = {"d": 3, "w": 9, "m": 35}
UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
HOY = dt.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()


def leer(p, defecto):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return defecto


def guardar(p, datos):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- kiosko.net ----------
def existe(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            tipo = r.headers.get("Content-Type", "")
            datos = r.read(200000)
            return r.status == 200 and "image" in tipo and len(datos) > 4000
    except Exception:
        return False


def buscar_tapa(t):
    for atras in range(ATRAS.get(t.get("t", "d"), 3) + 1):
        dia = HOY - dt.timedelta(days=atras)
        for code in t["k"]:
            url = f"https://img.kiosko.net/{dia:%Y/%m/%d}/{t['c']}/{code}.200.jpg"
            if existe(url):
                return t["id"], {"code": code, "date": dia.isoformat()}
    return t["id"], None


def kiosko():
    cat = leer(RAIZ / "catalogo.json", {"tapas": []})
    with ThreadPoolExecutor(12) as ex:
        res = dict(ex.map(buscar_tapa, cat["tapas"]))
    ok = {k: v for k, v in res.items() if v}
    guardar(TAPAS / "kiosko.json", {"fecha": HOY.isoformat(), "items": ok,
                                    "sin_tapa": sorted(k for k, v in res.items() if not v)})
    print(f"kiosko: {len(ok)} encontradas, sin tapa: {sorted(k for k, v in res.items() if not v)}")


# ---------- lista de todo lo que hay en kiosko.net ----------
PAISES = ["ar", "es", "it", "fr", "us", "uk", "br", "pt", "de", "mx", "uy", "cl"]
IMG = re.compile(r"img\.kiosko\.net/\d{4}/\d\d/\d\d/([a-z]{2})/([\w-]+)\.\d+\.jpg", re.I)
ALT = re.compile(r"<img[^>]*>", re.I)


def pagina(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception:
        return ""


def disponibles():
    res = {}
    for c in PAISES:
        vistos = {}
        html = pagina(f"https://es.kiosko.net/{c}/")
        extra = set(re.findall(rf'href="(?:https://es\.kiosko\.net)?(/{c}/[a-z_-]+\.html)"', html))
        for ruta in list(extra)[:15]:
            html += pagina("https://es.kiosko.net" + ruta)
        for tag in ALT.findall(html):
            m = IMG.search(tag)
            if not m or m.group(1).lower() != c:
                continue
            alt = re.search(r'alt="([^"]*)"', tag)
            nombre = (alt.group(1) if alt else m.group(2)).replace("Portada de", "").replace("Periódico", "").strip(" -,")
            vistos.setdefault(m.group(2), nombre or m.group(2))
        res[c] = [{"k": k, "n": n} for k, n in sorted(vistos.items(), key=lambda x: x[1].lower())]
        print(f"disponibles {c}: {len(res[c])}")
    guardar(TAPAS / "disponibles.json", {"fecha": HOY.isoformat(), "paises": res})


# ---------- páginas web ----------
BOTONES = re.compile(r"^(aceptar( todo| todas| y cerrar| y continuar)?|acepto|habilitar todas?|permitir todas?|"
                     r"estoy de acuerdo|de acuerdo|entendido|consentir|accept( all)?( cookies)?|allow all|agree|"
                     r"i agree|accetto|accetta( tutto)?|ok|got it|continuar)$", re.I)
OCULTAR = """
[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[id*=didomi i],[class*=didomi i],
[id*=onetrust i],[class*=onetrust i],[id^=sp_message i],[class*=sp_message i],[id*=cmp i],[class*=qc-cmp i],
[class*=gdpr i],[id*=gdpr i],[class*=newsletter-popup i],[class*=modal-backdrop i],[aria-modal=true]
{display:none!important}
html,body{overflow:auto!important}
"""
ERROR = re.compile(r"(403 forbidden|access denied|error 50\d|origin timeout|just a moment|attention required)", re.I)


async def captura(ctx, f):
    carpeta = WEB / f["id"]
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{HOY.isoformat()}.jpg"
    page = await ctx.new_page()
    try:
        resp = await page.goto(f["url"], wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(5000)
        texto = (await page.title()) + " " + (await page.inner_text("body", timeout=3000))[:400]
        if (resp and resp.status >= 400) or ERROR.search(texto):
            raise RuntimeError(f"la página respondió con error ({resp.status if resp else '?'}): se mantiene la tapa anterior")
        for marco in [page.main_frame] + page.frames[1:]:
            try:
                for b in await marco.get_by_role("button").all():
                    txt = (await b.inner_text(timeout=500)).strip()
                    if BOTONES.match(txt):
                        await b.click(timeout=1500)
                        await page.wait_for_timeout(1200)
                        break
            except Exception:
                pass
        for sel in ["[aria-label*=close i]", "[aria-label*=cerrar i]", "[title*=cerrar i]"]:
            try:
                b = page.locator(sel).first
                if await b.is_visible(timeout=500):
                    await b.click(timeout=1000)
            except Exception:
                pass
        await page.add_style_tag(content=OCULTAR)
        # esconde carteles flotantes (ediciones, publicidad, avisos) que tapan la página
        await page.evaluate("""() => { for (const e of document.querySelectorAll('body *')) {
            const cs = getComputedStyle(e); if (cs.position !== 'fixed' && cs.position !== 'sticky') continue;
            const r = e.getBoundingClientRect(); if (r.top > 70 || r.height > innerHeight * 0.5) e.style.setProperty('display','none','important'); } }""")
        await page.evaluate("window.scrollTo(0,0)")
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(destino), type="jpeg", quality=72)
        print("captura OK:", f["id"])
    except Exception as e:
        print("captura FALLÓ:", f["id"], e)
    finally:
        await page.close()
    # deja solo los últimos DIAS_WEB días
    for viejo in sorted(carpeta.glob("*.jpg"))[:-DIAS_WEB]:
        viejo.unlink()


async def web():
    from playwright.async_api import async_playwright
    fuentes = leer(RAIZ / "fuentes.json", [])
    async with async_playwright() as p:
        nav = await p.chromium.launch()
        ctx = await nav.new_context(viewport={"width": 412, "height": 900}, device_scale_factor=2,
                                    user_agent=UA, locale="es-AR", is_mobile=True, has_touch=True)
        for f in fuentes:
            await captura(ctx, f)
        await nav.close()
    indice = {}
    for f in fuentes:
        dias = sorted((x.stem for x in (WEB / f["id"]).glob("*.jpg")), reverse=True)
        if dias:
            indice[f["id"]] = {"n": f["n"], "s": f.get("s", "web"), "url": f["url"], "dias": dias}
    guardar(WEB / "index.json", indice)
    # borra carpetas de fuentes que ya no están en la lista
    ids = {f["id"] for f in fuentes}
    for d in WEB.iterdir():
        if d.is_dir() and d.name not in ids:
            for x in d.glob("*"):
                x.unlink()
            d.rmdir()


if __name__ == "__main__":
    kiosko()
    disponibles()
    asyncio.run(web())
