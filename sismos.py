#!/usr/bin/env python3
"""Revisa sismosgeociencias.up.ac.pa, avisa sismos nuevos (ntfy + Alexa) y regenera el mapa.

Variables de entorno:
  NTFY_TOPIC   tema de ntfy.sh (notificación al celular). Vacío = no envía.
  VM_TOKEN     token de Voice Monkey (Alexa). Vacío = no habla.
  VM_DEVICE    id del speaker en Voice Monkey.
  SISMOS_DIR   carpeta de estado y salida (por defecto, la del script).
"""
import json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

URL = "https://sismosgeociencias.up.ac.pa/"
DIR = Path(os.environ.get("SISMOS_DIR") or Path(__file__).parent)
TZ = ZoneInfo("America/Panama")
MIN_MAG = 5.0  # solo se avisa (celular y Alexa) desde esta magnitud
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def parse(html):
    out, seen = [], set()
    for qs in re.findall(r'href="ultimosismo\.html\?([^"]+)"', html):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(qs).items()}
        try:
            e = dict(lat=float(q["lt"]), lon=float(q["ln"]), m=float(q["m"]), d=q["p"], e=q["e"], h=q["h"], f=q["f"],
                     r=q.get("r", "").strip().replace("Localizado en ", ""))
        except (KeyError, ValueError):
            continue  # enlace raro: se ignora
        k = key(e)
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


def key(e):
    return e["f"] + " " + e["h"]


def seg(k):
    return datetime.strptime(k, "%Y-%m-%d %I:%M:%S%p").timestamp()


# ponytail: al revisar un sismo la fuente puede mover la hora unos segundos; ±90 s se trata como el mismo.
# Dos sismos reales a menos de 90 s se fusionan (raro); comparar también lat/lon si pasa.
def buscar(e, vistos):
    t = seg(key(e))
    return next((v for v in vistos if abs(t - seg(v)) <= 90), None)


def es_nuevo(e, vistos):
    return buscar(e, vistos) is None


def texto(e, antes=None):
    hora = re.sub(r":\d\d(AM|PM)$", r" \1", e["h"]).replace("AM", "a. m.").replace("PM", "p. m.")
    prof = e["d"].replace("km", " kilómetros")
    lugar = e["r"].replace("km", " kilómetros")
    if antes is None:
        inicio = f"Nuevo sismo de magnitud {e['m']:.1f}"
    elif antes == e["m"]:
        inicio = f"Sismo revisado, magnitud {e['m']:.1f} confirmada"
    else:
        inicio = f"Sismo revisado, magnitud {e['m']:.1f}, antes {antes:.1f}"
    return f"{inicio}, {lugar}. Profundidad {prof}. Hora {hora} Estado {e['e'].lower()}."


def get(url, data=None, headers={}):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "sismos-panama/1", **headers})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


# Una revisión también avisa si antes llegaba al mínimo (p. ej. 5.1 → 4.8), para corregir el aviso anterior.
def importa(e, antes=None):
    return e["m"] >= MIN_MAG or (antes or 0) >= MIN_MAG


def avisar(e, antes=None):
    msg = texto(e, antes)
    print(msg)
    if t := os.environ.get("NTFY_TOPIC"):
        mapa = f"https://www.google.com/maps?q={e['lat']},{e['lon']}"
        try:
            get(f"https://ntfy.sh/{t}", msg.encode(), {
                "Title": f"Sismo M{e['m']:.1f} - {e['e']}" if antes is None else f"Sismo revisado M{e['m']:.1f} (antes M{antes:.1f})",
                "Priority": "urgent" if e["m"] >= 5 else "high" if e["m"] >= 4 else "default",
                "Tags": "rotating_light" if e["m"] >= 5 else "warning",
                "Click": mapa})
        except Exception as x:
            print("ntfy falló:", x, file=sys.stderr)
    if (tok := os.environ.get("VM_TOKEN")) and (dev := os.environ.get("VM_DEVICE")):
        q = urllib.parse.urlencode({"token": tok, "device": dev, "speech": msg, "language": "es-US"})
        try:
            get("https://api-v3.voicemonkey.io/announce?" + q)
        except Exception as x:
            print("Voice Monkey falló:", x, file=sys.stderr)


# La página pesa ~500 KB; con ETag solo se descarga si cambió (si no, el servidor responde 304, casi 0 bytes).
def pagina():
    cache, etag = DIR / "pagina.html", DIR / "etag.txt"
    h = {"User-Agent": "sismos-panama/1"}
    if cache.exists() and etag.exists():
        h["If-None-Match"] = etag.read_text()
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers=h), timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
            cache.write_text(html, encoding="utf-8")
            etag.write_text(r.headers.get("ETag", ""))
            return html
    except urllib.error.HTTPError as x:
        if x.code == 304:
            return cache.read_text(encoding="utf-8")
        raise


def mapa(eventos, ahora):
    hoy = ahora.strftime("%Y-%m-%d")
    q = [{k: v for k, v in e.items() if k != "f"} for e in eventos if e["f"] == hoy]
    t = (DIR / "plantilla.html").read_text(encoding="utf-8")
    t = t.replace("/*Q*/", json.dumps(q, ensure_ascii=False).replace("</", "<\\/"), 1)
    t = t.replace("/*FECHA*/", f"{ahora.day} de {MESES[ahora.month - 1]} de {ahora.year}")
    t = t.replace("/*HORA*/", ahora.strftime("%d/%m/%Y %I:%M %p"))
    out = DIR / "web" / "index.html"
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(t, encoding="utf-8")
    tmp.replace(out)  # atómico: el servidor nunca sirve un archivo a medias


def main():
    eventos = parse(pagina())
    if not eventos:
        sys.exit("No se encontraron sismos en la página (¿cambió el formato?)")
    estado = DIR / "vistos.json"
    primera = not estado.exists()
    vistos = {} if primera else json.loads(estado.read_text())
    if isinstance(vistos, list):  # formato viejo: solo claves, sin estado
        vistos = dict.fromkeys(vistos)
    nuevos, revisados = cambios(eventos, vistos)
    nuevos = [e for e in nuevos if importa(e)]
    revisados = [(e, a) for e, a in revisados if importa(e, a)]
    if primera:
        print(f"Primera ejecución: {len(eventos)} sismos marcados como vistos, sin avisar.")
    else:
        # ponytail: tope de 5 avisos por tipo y ronda para no saturar a Alexa en un enjambre
        for e in sorted(nuevos, key=lambda e: e["m"], reverse=True)[:5]:
            avisar(e)
        for e, antes in sorted(revisados, key=lambda r: r[0]["m"], reverse=True)[:5]:
            avisar(e, antes)
        for n, lista in (("sismos nuevos", nuevos), ("revisiones", revisados)):
            if len(lista) > 5:
                print(f"+{len(lista) - 5} {n} más sin aviso")
    limite = datetime.now(TZ).timestamp() - 30 * 86400
    estado.write_text(json.dumps({k: v for k, v in sorted(vistos.items()) if seg(k) > limite}))
    mapa(eventos, datetime.now(TZ))


def cambios(eventos, vistos):
    """Devuelve (nuevos, [(revisado, magnitud_antes)]) y actualiza `vistos` en el sitio."""
    nuevos, revisados = [], []
    for e in eventos:
        k = buscar(e, vistos)
        if k is None:
            nuevos.append(e)
        else:
            v = vistos.pop(k)
            # También avisa si la magnitud cruza MIN_MAG sin cambiar de estado (p. ej. preliminar 4.8 → 5.0).
            if v and (v["e"] == "PRELIMINAR" and e["e"] == "REVISADO" or (v["m"] >= MIN_MAG) != (e["m"] >= MIN_MAG)):
                revisados.append((e, v["m"]))
        vistos[key(e)] = {"e": e["e"], "m": e["m"]}
    return nuevos, revisados


def test():
    html = ('<a href="ultimosismo.html?z=9&lt=7.73151&ln=-81.05431&p=5km&e=PRELIMINAR&h=11:31:42PM&f=2026-10-09&m=4.2'
            '&r=Localizado%20en%20Panam%C3%A1%20a%2041km%20al%20sur%20de%20Santiago%0A">x</a>') * 2
    ev = parse(html)
    assert len(ev) == 1 and ev[0]["m"] == 4.2 and ev[0]["lat"] == 7.73151 and ev[0]["r"] == "Panamá a 41km al sur de Santiago"
    assert texto(ev[0]) == ("Nuevo sismo de magnitud 4.2, Panamá a 41 kilómetros al sur de Santiago. Profundidad 5 kilómetros. "
                            "Hora 11:31 p. m. Estado preliminar."), texto(ev[0])
    assert not es_nuevo({**ev[0], "h": "11:31:41PM"}, {"2026-10-09 11:31:42PM"})
    assert es_nuevo({**ev[0], "h": "11:40:00PM"}, {"2026-10-09 11:31:42PM"})
    v = {"2026-10-09 11:31:42PM": {"e": "PRELIMINAR", "m": 4.2}}
    rev = {**ev[0], "h": "11:31:41PM", "e": "REVISADO", "m": 4.4}
    assert cambios([rev], v) == ([], [(rev, 4.2)]) and v == {"2026-10-09 11:31:41PM": {"e": "REVISADO", "m": 4.4}}
    assert cambios([rev], v) == ([], [])  # ya revisado: no avisa otra vez
    assert cambios([rev], {"2026-10-09 11:31:42PM": None}) == ([], [])  # formato viejo: no avisa
    assert texto(rev, 4.2).startswith("Sismo revisado, magnitud 4.4, antes 4.2, Panamá a 41")
    assert texto(rev, 4.4).startswith("Sismo revisado, magnitud 4.4 confirmada,")
    sube = {**ev[0], "m": 5.0}
    assert cambios([sube], {"2026-10-09 11:31:42PM": {"e": "PRELIMINAR", "m": 4.2}}) == ([], [(sube, 4.2)])
    assert cambios([sube], {"2026-10-09 11:31:42PM": {"e": "PRELIMINAR", "m": 5.1}}) == ([], [])  # 5.1 → 5.0: no repite
    assert importa({"m": 5.0}) and not importa({"m": 4.9}) and importa({"m": 4.8}, 5.1) and not importa({"m": 4.4}, 4.2)
    print("ok")


if __name__ == "__main__":
    test() if sys.argv[1:] == ["--test"] else main()
