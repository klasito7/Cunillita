"""Robot lector de Cunillita ("Mi diario").

Lee las fuentes de lectura.json y arma lectura/items.json con las notas de los
últimos DIAS días. Para cada fuente prueba, en orden:
  1. "google": búsqueda en Google News (RSS)
  2. "feeds": feeds RSS/Atom dados a mano
  3. el feed que la página anuncia (<link rel="alternate">) o rutas comunes (/feed, /rss…)
  4. si no hay feed: lee la portada, junta los links de notas y saca título, bajada,
     foto y fecha de cada nota (og:title, og:description, og:image…)
"""
import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request

import feedparser

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "lectura" / "items.json"
DIAS = 7
MAX_FUENTE = 40
UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36")
AHORA = dt.datetime.now(dt.timezone.utc)
COMUNES = ["feed/", "rss/", "rss", "rss.xml", "feed.xml", "atom.xml", "index.xml", "feed"]


def bajar(url, limite=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es-AR,es;q=0.9"})
    with urllib.request.urlopen(req, timeout=25) as r:
        crudo = r.read(limite)
        tipo = r.headers.get_content_charset() or "utf-8"
        return crudo.decode(tipo, "ignore"), r.geturl()


def limpiar(texto, largo=320):
    t = re.sub(r"<[^>]+>", " ", texto or "")
    t = html.unescape(re.sub(r"\s+", " ", t)).strip()
    return (t[: largo - 1].rsplit(" ", 1)[0] + "…") if len(t) > largo else t


def nid(link):
    return hashlib.sha1(link.encode()).hexdigest()[:12]


def fecha_iso(st):
    try:
        return dt.datetime(*st[:6], tzinfo=dt.timezone.utc).isoformat()
    except Exception:
        return None


def imagen_de(e):
    for k in ("media_content", "media_thumbnail"):
        for m in e.get(k, []) or []:
            if m.get("url"):
                return m["url"]
    for l in e.get("links", []) or []:
        if l.get("rel") == "enclosure" and "image" in (l.get("type") or ""):
            return l.get("href")
    bloque = (e.get("content") or [{}])[0].get("value", "") + e.get("summary", "")
    m = re.search(r'<img[^>]+src="([^"]+)"', bloque)
    return m.group(1) if m else None


def desde_feed(url, f, google=False):
    d = feedparser.parse(bajar(url)[0])
    if not d.entries:
        return []
    out = []
    for e in d.entries[:MAX_FUENTE]:
        link = e.get("link")
        if not link:
            continue
        titulo = limpiar(e.get("title"), 200)
        medio = None
        if google:  # "Título - Medio"
            if " - " in titulo:
                titulo, medio = titulo.rsplit(" - ", 1)
            medio = (e.get("source") or {}).get("title") or medio
        resumen = "" if google else limpiar((e.get("content") or [{}])[0].get("value") or e.get("summary"))
        out.append({"titulo": titulo, "resumen": resumen, "link": link, "img": None if google else imagen_de(e),
                    "fecha": fecha_iso(e.get("published_parsed") or e.get("updated_parsed")), "medio": medio,
                    "autor": e.get("author")})
    return out


def meta(html_txt, *nombres):
    for n in nombres:
        m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(n)}["\'][^>]*content=["\']([^"\']*)', html_txt, re.I) or \
            re.search(rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{re.escape(n)}["\']', html_txt, re.I)
        if m and m.group(1).strip():
            return html.unescape(m.group(1).strip())
    return None


def buscar_feed(url, portada):
    for m in re.finditer(r"<link[^>]+>", portada, re.I):
        tag = m.group(0)
        if re.search(r"application/(rss|atom)\+xml", tag, re.I):
            h = re.search(r'href=["\']([^"\']+)', tag)
            if h and "comments" not in h.group(1):
                yield urllib.parse.urljoin(url, html.unescape(h.group(1)))
    for c in COMUNES:
        yield urllib.parse.urljoin(url, c)


def desde_portada(url, portada, previos):
    base = urllib.parse.urlparse(url)
    vistos, links = set(), []
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', portada, re.I | re.S):
        href = urllib.parse.urljoin(url, html.unescape(m.group(1)))
        p = urllib.parse.urlparse(href)
        texto = limpiar(m.group(2), 300)
        if p.netloc.replace("www.", "") != base.netloc.replace("www.", "") or href in vistos:
            continue
        ruta = p.path.strip("/")
        nota = len(ruta) > 25 and (ruta.count("/") >= 1 or re.search(r"\d{4,}|-.+-.+-", ruta))
        if not nota or re.search(r"/(tag|tags|categoria|category|seccion|autor|author|page|buscar|search)/", "/" + ruta + "/"):
            continue
        vistos.add(href)
        links.append((href, texto))
    out = []
    for href, texto in links[:18]:
        if href in previos:  # ya la tenemos de otra pasada: no la volvemos a bajar
            out.append(previos[href])
            continue
        try:
            pag, _ = bajar(href, 600_000)
        except Exception:
            continue
        titulo = meta(pag, "og:title", "twitter:title") or texto
        if not titulo or len(titulo) < 15:
            continue
        fecha = meta(pag, "article:published_time", "og:article:published_time", "date", "pubdate")
        if not fecha:
            t = re.search(r'<time[^>]+datetime=["\']([^"\']+)', pag)
            fecha = t.group(1) if t else None
        if not fecha and (meta(pag, "og:type") or "").lower() != "article":
            continue  # menús y secciones, no notas
        out.append({"titulo": limpiar(titulo, 200), "resumen": limpiar(meta(pag, "og:description", "description", "twitter:description")),
                    "link": href, "img": meta(pag, "og:image", "twitter:image"), "fecha": fecha, "medio": None, "autor": meta(pag, "author")})
        time.sleep(0.4)
    return out


def completar(n, previo):
    """Si la nota no trae foto o bajada, las saca de la página (una sola vez)."""
    if n.get("img") and n.get("resumen"):
        return
    if previo.get("completada"):
        n["img"] = n.get("img") or previo.get("img")
        n["resumen"] = n.get("resumen") or previo.get("resumen")
        return
    try:
        pag, _ = bajar(n["link"], 600_000)
        n["img"] = n.get("img") or meta(pag, "og:image", "twitter:image")
        n["resumen"] = n.get("resumen") or limpiar(meta(pag, "og:description", "description", "twitter:description"))
    except Exception:
        pass
    n["completada"] = True


def norm_fecha(f, primera_vez):
    if f:
        try:
            x = dt.datetime.fromisoformat(f.replace("Z", "+00:00"))
            if x.tzinfo is None:
                x = x.replace(tzinfo=dt.timezone(dt.timedelta(hours=-3)))
            return x.astimezone(dt.timezone.utc).isoformat()
        except Exception:
            pass
    return primera_vez


def leer_fuente(f, previos):
    if f.get("google"):
        q = urllib.parse.quote(f["google"] + " when:3d")
        return desde_feed(f"https://news.google.com/rss/search?q={q}&hl=es-419&gl=AR&ceid=AR:es-419", f, google=True), "google news"
    for u in f.get("feeds", []):
        try:
            r = desde_feed(u, f)
            if r:
                return r, "rss " + u
        except Exception:
            pass
    portada, final = bajar(f["url"])
    for u in buscar_feed(final, portada):
        try:
            r = desde_feed(u, f)
            if r:
                return r, "rss " + u
        except Exception:
            pass
    return desde_portada(final, portada, previos), "portada"


def main():
    conf = json.loads((RAIZ / "lectura.json").read_text(encoding="utf-8"))
    viejo = {}
    try:
        viejo = json.loads(SALIDA.read_text(encoding="utf-8"))
    except Exception:
        pass
    previos = {it["link"]: it for it in viejo.get("items", [])}
    limite = AHORA - dt.timedelta(days=DIAS)
    items, estado, titulos = {}, {}, set()
    for f in conf["fuentes"]:
        try:
            notas, modo = leer_fuente(f, previos)
            estado[f["id"]] = {"ok": bool(notas), "modo": modo, "cuantas": len(notas)}
        except Exception as e:
            notas = [x for x in previos.values() if x.get("fuente") == f["id"]]
            estado[f["id"]] = {"ok": False, "modo": "error", "error": str(e)[:160], "cuantas": 0}
        for n in notas:
            vieja = previos.get(n["link"], {})
            visto = vieja.get("visto") or AHORA.isoformat()
            fecha = norm_fecha(n.get("fecha"), visto)
            if dt.datetime.fromisoformat(fecha) < limite:
                continue
            clave = re.sub(r"\W+", "", n["titulo"].lower())[:70]
            if clave in titulos:
                continue
            titulos.add(clave)
            if not f.get("google"):
                completar(n, vieja)
            items[n["link"]] = {"id": nid(n["link"]), "fuente": f["id"], "s": f["s"], "titulo": n["titulo"],
                                "resumen": n.get("resumen") or "", "link": n["link"], "img": n.get("img"),
                                "fecha": fecha, "visto": visto, "medio": n.get("medio"), "autor": n.get("autor"),
                                "completada": n.get("completada") or vieja.get("completada")}
        print(f["id"], estado[f["id"]])
    # conserva notas recientes de fuentes que hoy fallaron
    for link, it in previos.items():
        if link not in items and it.get("fuente") in estado and not estado[it["fuente"]]["ok"] \
                and dt.datetime.fromisoformat(it["fecha"]) >= limite:
            items[link] = it
    lista = sorted(items.values(), key=lambda x: x["fecha"], reverse=True)
    SALIDA.parent.mkdir(exist_ok=True)
    SALIDA.write_text(json.dumps({"generado": AHORA.isoformat(), "secciones": conf["secciones"],
                                  "fuentes": {f["id"]: {"n": f["n"], "s": f["s"], "url": f.get("url"), **estado[f["id"]]}
                                              for f in conf["fuentes"]},
                                  "items": lista}, ensure_ascii=False, indent=0), encoding="utf-8")
    print("total", len(lista))


if __name__ == "__main__":
    main()
