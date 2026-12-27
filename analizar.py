"""Calcula precio por m², bajas de precio y oportunidades, y escribe
web/data.json para el mapa.

Se puede correr solo (python analizar.py) para regenerar el mapa sin
consultar la API.
"""
import json
import math
import os
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timezone
from statistics import median

import config
import detalles


def _norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def tipo_simple(tipo):
    t = _norm(tipo)
    for clave, nombre in (("depart", "Departamento"), ("ph", "PH"), ("casa", "Casa"),
                          ("terreno", "Terreno"), ("lote", "Terreno"), ("quinta", "Quinta"),
                          ("campo", "Campo"), ("local", "Local"), ("oficina", "Oficina"),
                          ("galpon", "Galpón"), ("deposito", "Galpón"), ("cochera", "Cochera")):
        if clave in t:
            return nombre
    return "Otro"


def m2_para_comparar(tipo, cubiertos, totales):
    """Terrenos se comparan por superficie total; casas y deptos solo por
    cubiertos. Si una casa dice más de MAX_M2_CUBIERTOS, casi seguro es el
    terreno cargado como cubierto, y no se usa para comparar."""
    if tipo in ("Terreno", "Campo", "Quinta"):
        return totales or cubiertos
    m2 = cubiertos
    if m2 and m2 > config.MAX_M2_CUBIERTOS:
        return None
    return m2


# Barrios cerrados, clubes de campo y chacras: se comparan entre ellos,
# nunca contra las casas del casco urbano.
CERRADOS = ("chacras del parana", "aduar", "smithfield", "puerto panal", "el casco",
            "altos del casco", "solares del carmen", "talavera", "carona", "campina",
            "septiembre", "country", "barrio cerrado", "nautico", "puerto del sol")
PUEBLOS = ("lima", "escalada", "atucha", "el amparo")


def zona_de(barrio):
    b = _norm(barrio)
    if any(z in b for z in CERRADOS):
        return "barrios cerrados y chacras"
    if any(z in b for z in PUEBLOS):
        return "Lima y Escalada"
    return "Zárate urbano"


def historial(db, pid, moneda):
    """Lista de (fecha, precio) solo cuando el precio cambió."""
    filas = db.execute("SELECT fecha, precio FROM precios WHERE id=? AND moneda=? "
                       "AND precio IS NOT NULL ORDER BY fecha", (pid, moneda)).fetchall()
    cambios = []
    for fecha, precio in filas:
        if not cambios or precio != cambios[-1][1]:
            cambios.append((fecha, precio))
    return cambios


# Prioridad al elegir qué aviso queda como principal de un grupo repetido
PRIORIDAD = {"Zonaprop": 0, "Argenprop": 1, "MercadoLibre": 2}


def clave_direccion(direccion):
    """'Suipacha 627' y 'Suipacha 600' -> ('suipacha', 6). None si no hay altura."""
    m = re.search(r"([a-z][a-z .]+?)\s+(?:al\s+)?(\d{2,5})\b", _norm(direccion))
    if not m:
        return None
    # Se usa la última palabra de la calle, así "R. Noya 878" y
    # "Rómulo Noya al 800" dan lo mismo
    palabras = re.findall(r"[a-z]{3,}", m.group(1))
    if not palabras:
        return None
    return palabras[-1], int(m.group(2)) // 100


def mismo_precio(a, b):
    if a["moneda"] != b["moneda"] or not a["precio"] or not b["precio"]:
        return a["precio"] is None or b["precio"] is None
    return abs(a["precio"] - b["precio"]) <= b["precio"] * config.PORC_PRECIO_DUPLICADO / 100


def parecidos_sin_direccion(q, p):
    """Para avisos sin calle: mismo tipo, precio casi igual, m² casi iguales,
    y misma inmobiliaria o mismo barrio."""
    if q["tipo"] != p["tipo"] or q["moneda"] != p["moneda"] or not q["precio"] or not p["precio"]:
        return False
    if abs(q["precio"] - p["precio"]) > q["precio"] * 0.01:
        return False
    if not q["m2"] or not p["m2"] or abs(q["m2"] - p["m2"]) > q["m2"] * 0.03:
        return False
    misma_inmo = (q["inmobiliaria"] and p["inmobiliaria"]
                  and _norm(q["inmobiliaria"])[:6] == _norm(p["inmobiliaria"])[:6])
    return bool(misma_inmo or _norm(q["barrio"]) == _norm(p["barrio"]))


def unir_duplicados(props):
    """Junta el mismo inmueble publicado en varias fuentes en un solo aviso.

    Regla: misma calle, misma centena de altura, mismo tipo y precio a menos
    de PORC_PRECIO_DUPLICADO % (si ambos tienen precio). Si los dos dicen
    inmobiliaria, tiene que ser la misma. Queda como principal el aviso de
    portal con mapa; los datos que le falten se completan con los otros.
    """
    grupos = []
    for p in sorted(props, key=lambda p: (PRIORIDAD.get(p["fuente"], 9), p["lat"] is None)):
        k = clave_direccion(p["direccion"])
        destino = None
        if not k:
            for g in grupos:
                if (g[0]["_clave"] is None and g[0]["operacion"] == p["operacion"]
                        and g[0]["fuente"] != p["fuente"]
                        and parecidos_sin_direccion(g[0], p)):
                    destino = g
                    break
        if k:
            for g in grupos:
                q = g[0]
                if (q["_clave"] == k and q["tipo"] == p["tipo"] and mismo_precio(q, p)
                        and q["fuente"] != p["fuente"]
                        and q["operacion"] == p["operacion"]
                        and (not q["inmobiliaria"] or not p["inmobiliaria"]
                             or _norm(q["inmobiliaria"])[:6] == _norm(p["inmobiliaria"])[:6])):
                    destino = g
                    break
        p["_clave"] = k
        (destino.append(p) if destino else grupos.append([p]))

    unidos = []
    for g in grupos:
        base = dict(g[0])
        for otro in g[1:]:
            for campo in ("precio", "moneda", "m2", "lat", "lng", "direccion", "barrio",
                          "foto", "inmobiliaria", "ambientes", "dormitorios", "banos",
                          "descripcion", "expensas", "cochera", "mascotas"):
                if campo == "foto" and base.get("foto") is None and otro.get("fotos"):
                    base["fotos"] = otro["fotos"]
                if base.get(campo) in (None, "Sin barrio") and otro.get(campo) is not None:
                    base[campo] = otro[campo]
            if len(otro["historial"]) > len(base["historial"]):
                base["historial"] = otro["historial"]
        base["links"] = [{"fuente": x["fuente"], "link": x["link"]} for x in g if x["link"]]
        base.pop("_clave", None)
        unidos.append(base)
    return unidos


def moneda_de(p):
    """Ventas se comparan en dólares y alquileres en pesos por mes, nunca mezclados."""
    return config.MONEDA_ALQUILER if p["operacion"] == "Alquiler" else config.MONEDA_ANALISIS


def lista_fotos(foto, fotos_json, link):
    """Fotos para la galería de la tarjeta: la principal primero, sin repetir."""
    try:
        fotos = json.loads(fotos_json) if fotos_json else []
    except ValueError:
        fotos = []
    num = re.search(r"(\d{6,}|lp\d+|codigo=(\d+))", link or "")
    num = (num.group(2) or num.group(1)) if num else None
    vistas, salida = set(), []
    for f in [foto, *fotos]:
        if not f:
            continue
        clave = f.split("?")[0]          # la misma foto con otro "?v=..." es la misma
        otra = re.search(r"/pictures/(\d+)_", f)
        if num and otra and otra.group(1) != num:
            continue                     # foto de un aviso "similar" de la misma página
        if clave not in vistas:
            vistas.add(clave)
            salida.append(f)
    return salida[:15]


def datos_del_link(link):
    """Zonaprop y Argenprop ponen ambientes, dormitorios y baños en el link
    ('casa-en-venta-en-zarate-4-ambientes--20855741'). Se usan solo si el aviso
    no los trae de otra forma."""
    u = _norm(link)
    datos = {}
    for campo, patron in (("ambientes", r"(\d{1,2})-amb"), ("dormitorios", r"(\d{1,2})-dorm"),
                          ("banos", r"(\d{1,2})-ban(?:o|os)\b")):
        m = re.search(patron, u)
        if m and 0 < int(m.group(1)) < 20:
            datos[campo] = int(m.group(1))
    if "ambientes" not in datos and "monoambiente" in u:
        datos["ambientes"] = 1
    return datos


UBICACIONES = "data/ubicaciones.json"


def ubicar_aproximado(props):
    """A las propiedades sin coordenadas les pone el centro de su barrio
    (de data/ubicaciones.json), corrido unos metros para que no se tapen,
    y las marca como ubicación aproximada."""
    if not os.path.exists(UBICACIONES):
        return
    with open(UBICACIONES, encoding="utf-8") as f:
        lugares = {_norm(k): v for k, v in json.load(f).get("lugares", {}).items()}
    # Para el barrio vale el nombre más largo contenido en él:
    # "Estancia El Aduar (Atucha)" usa "Estancia El Aduar" o "El Aduar".
    por_largo = sorted(lugares, key=len, reverse=True)
    usados = {}
    for p in props:
        if p["lat"] is not None:
            continue
        lugar, cual = lugares.get(_norm((p["direccion"] or "").strip())), "calle"
        if not lugar:
            b = _norm(p["barrio"])
            clave = next((k for k in por_largo if k and k in b), None)
            lugar, cual = (lugares[clave], "barrio") if clave else (None, None)
        if not lugar:
            continue
        n = usados.get(id(lugar), 0)
        usados[id(lugar)] = n + 1
        # espiral chica: unos 60 m entre puntos del mismo barrio
        ang, r = n * 2.4, 0.0006 * (n ** 0.5)
        p["lat"] = lugar["lat"] + r * math.sin(ang)
        p["lng"] = lugar["lng"] + r * math.cos(ang)
        p["ubicacion_aprox"] = cual


import webs  # noqa: E402  (reglas para leer tarjetas de las webs)

WEBS_PROPIAS = set(webs.WEBS)
MAL_LEIDA = re.compile(r"(?i)terreno|cubiert|\bnaves?\b|\blotes?\b|garage|cochera|superficie")
CENTRO = re.compile(r"zarate centro|centro \(zarate\)|centro, zarate|en centro\b")


def direccion_limpia(fuente, titulo, direccion):
    """La calle de un aviso de web de inmobiliaria, leída otra vez del título
    con las reglas de hoy (la guardada puede ser 'Con garage Laprida 649')."""
    if fuente not in WEBS_PROPIAS:
        return direccion
    return webs.direccion_de(titulo or "") or (None if MAL_LEIDA.search(direccion or "") else direccion)


def barrios_del_mapa():
    """Polígonos de barrios de OpenStreetMap que usa el mapa (web/zarate-mapa.js)."""
    try:
        with open("web/zarate-mapa.js", encoding="utf-8") as f:
            for linea in f:
                if linea.startswith("window.ZARATE_BARRIOS"):
                    geo = json.loads(linea.split("=", 1)[1].strip().rstrip(";"))
                    break
            else:
                return []
    except (OSError, ValueError):
        return []
    salida = []
    for f in geo.get("features", []):
        if (f.get("geometry") or {}).get("type") != "Polygon":
            continue
        nombre = re.sub(r"^Barrio (Privado )?", "", f["properties"].get("nombre") or "").strip()
        if nombre:
            salida.append((nombre, f["geometry"]["coordinates"][0]))
    return salida


def barrio_por_punto(poligonos, lat, lng):
    for nombre, anillo in poligonos:
        dentro = False
        for (x1, y1), (x2, y2) in zip(anillo, anillo[1:]):
            if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                dentro = not dentro
        if dentro:
            return nombre
    return None


def titulo_corto(p):
    """'Casa en alquiler · Laprida 649' en vez del texto copiado de la web."""
    t = f"{p['tipo'] if p['tipo'] != 'Otro' else 'Propiedad'} en {'alquiler' if p['operacion'] == 'Alquiler' else 'venta'}"
    lugar = p["direccion"] or (p["barrio"] if p["barrio"] != "Sin barrio" else None)
    return f"{t} · {lugar}" if lugar else t


def generar_datos_web(db=None):
    if db is None:
        from recolectar import abrir_db  # agrega columnas nuevas si faltan
        db = abrir_db()
    hoy = datetime.now(timezone.utc).date()
    desde = date.fromordinal(hoy.toordinal() - config.DIAS_VIGENCIA).isoformat()
    filas = db.execute("""SELECT id, titulo, link, tipo, barrio, direccion, lat, lng,
        m2_cubiertos, m2_totales, ambientes, dormitorios, moneda, precio_actual,
        precio_inicial, primera_vez, ultima_vez, fuente, inmobiliaria, foto, banos, descripcion, fotos,
        operacion, expensas, cochera, mascotas FROM propiedades WHERE activa=1 AND ultima_vez >= ?""", (desde,)).fetchall()

    props = []
    for (pid, titulo, link, tipo, barrio, direccion, lat, lng, m2c, m2t, amb, dorm,
         moneda, precio, precio_ini, primera, ultima, fuente, inmobiliaria, foto, banos,
         descripcion, fotos, operacion, expensas, cochera, mascotas) in filas:
        if fuente in WEBS_PROPIAS:
            # Lo que se leyó de la tarjeta se vuelve a interpretar con las reglas
            # de hoy: así se corrigen tipos y calles mal leídos en días anteriores
            tipo = detalles.tipo_de(titulo) or tipo
            direccion = direccion_limpia(fuente, titulo, direccion)
            barrio = webs.barrio_de(f"{titulo} {link}") or barrio
        if not barrio and CENTRO.search(_norm(titulo)):
            barrio = "Centro"
        leido = detalles.extraer(f"{titulo or ''} {descripcion or ''}")
        expensas = expensas if expensas is not None else leido.get("expensas")
        cochera = cochera if cochera is not None else leido.get("cochera")
        mascotas = mascotas if mascotas is not None else leido.get("mascotas")
        t = tipo_simple(tipo)
        if t in ("Terreno", "Campo") and m2c and not m2t:
            m2c, m2t = None, m2c          # en un terreno, los m² del aviso son del terreno
        m2 = m2_para_comparar(t, m2c, m2t)
        hist = historial(db, pid, moneda)
        bajas = sum(1 for a, b in zip(hist, hist[1:]) if b[1] < a[1])
        baja_total = 0.0
        if hist and hist[0][1] and precio is not None and precio < hist[0][1]:
            baja_total = round(100 * (hist[0][1] - precio) / hist[0][1], 1)
        props.append({
            "id": pid, "titulo": titulo, "link": link, "tipo": t,
            "operacion": "Alquiler" if _norm(operacion).startswith("alquil") else "Venta",
            "barrio": barrio or "Sin barrio", "direccion": direccion,
            "lat": lat, "lng": lng, "m2": m2, "m2_cubiertos": m2c, "m2_totales": m2t,
            "ambientes": amb, "dormitorios": dorm, "banos": banos, "descripcion": descripcion,
            "expensas": expensas, "cochera": cochera,
            "mascotas": None if mascotas is None else bool(mascotas),
            "fotos": lista_fotos(foto, fotos, link),
            "zona": zona_de(barrio), "ubicacion_aprox": False,
            "moneda": moneda, "precio": precio,
            "precio_m2": round(precio / m2) if (precio and m2 and m2 > 0) else None,
            "historial": hist, "bajas": bajas, "baja_total_porc": baja_total,
            "seguida_desde": primera, "ultima_vez": ultima,
            "fuente": fuente or "MercadoLibre", "inmobiliaria": inmobiliaria, "foto": foto,
            "dias_seguida": (hoy - date.fromisoformat(primera)).days if primera else 0,
        })

    for p in props:
        for campo, valor in datos_del_link(p["link"]).items():
            if p.get(campo) is None:
                p[campo] = valor
    # La misma descripción en 3 o más avisos de una web es el texto general
    # de la inmobiliaria, no del aviso
    repetidas = {}
    for p in props:
        if p["descripcion"]:
            k = (p["fuente"], p["descripcion"][:120])
            repetidas[k] = repetidas.get(k, 0) + 1
    for p in props:
        if p["descripcion"] and repetidas[(p["fuente"], p["descripcion"][:120])] >= 3:
            p["descripcion"] = None
    # Si una web pone el mismo punto en 4 o más avisos, es el centro del mapa
    # de la web (o la oficina), no la propiedad: esos van como aproximados
    repetidos = {}
    for p in props:
        if p["lat"] is not None and p["fuente"] in WEBS_PROPIAS:
            k = (p["fuente"], round(p["lat"], 4), round(p["lng"], 4))
            repetidos[k] = repetidos.get(k, 0) + 1
    for p in props:
        if p["lat"] is not None and p["fuente"] in WEBS_PROPIAS and \
                repetidos[(p["fuente"], round(p["lat"], 4), round(p["lng"], 4))] >= 4:
            p["lat"] = p["lng"] = None
    props = unir_duplicados(props)
    ubicar_aproximado(props)
    poligonos = barrios_del_mapa()
    for p in props:
        if p["barrio"] == "Sin barrio" and p["lat"] is not None and p["ubicacion_aprox"] != "barrio":
            p["barrio"] = barrio_por_punto(poligonos, p["lat"], p["lng"]) or "Sin barrio"
        p["zona"] = zona_de(p["barrio"])
        p["titulo_corto"] = titulo_corto(p)
        t, m2 = p["tipo"], p["m2"]
        p["precio_m2"] = round(p["precio"] / m2) if (p["precio"] and m2 and m2 > 0) else None

    # Medianas de precio por m² (solo en la moneda de análisis).
    # Primero se compara con el mismo tipo en el mismo barrio; si hay pocas,
    # con el mismo tipo en la misma zona (casco urbano, Lima y Escalada, o
    # barrios cerrados y chacras). Nunca contra todo Zárate mezclado.
    grupos_barrio, grupos_zona = {}, {}
    for p in props:
        if p["moneda"] != moneda_de(p) or not p["precio_m2"]:
            continue
        grupos_barrio.setdefault((p["operacion"], p["tipo"], p["barrio"]), []).append(p["precio_m2"])
        grupos_zona.setdefault((p["operacion"], p["tipo"], p["zona"]), []).append(p["precio_m2"])

    for p in props:
        p["mediana_m2"] = None
        p["comparado_con"] = None
        p["porc_vs_mediana"] = None
        if p["moneda"] == moneda_de(p) and p["precio_m2"]:
            barrio = grupos_barrio.get((p["operacion"], p["tipo"], p["barrio"]), [])
            zona = grupos_zona.get((p["operacion"], p["tipo"], p["zona"]), [])
            if len(barrio) >= config.MIN_COMPARABLES_BARRIO and p["barrio"] != "Sin barrio":
                p["mediana_m2"] = round(median(barrio))
                p["comparado_con"] = f"{p['tipo']} en {p['barrio']} ({len(barrio)})"
            elif len(zona) >= config.MIN_COMPARABLES_BARRIO:
                p["mediana_m2"] = round(median(zona))
                p["comparado_con"] = f"{p['tipo']} en {p['zona']} ({len(zona)})"
            if p["mediana_m2"]:
                p["porc_vs_mediana"] = round(100 * (p["precio_m2"] - p["mediana_m2"])
                                             / p["mediana_m2"], 1)

        motivos = []
        p["dato_dudoso"] = (p["porc_vs_mediana"] is not None
                            and p["porc_vs_mediana"] < -config.MAX_PORC_DEBAJO_CREIBLE)
        if p["dato_dudoso"]:
            pass
        elif p["porc_vs_mediana"] is not None and p["porc_vs_mediana"] <= -config.PORC_DEBAJO_MEDIANA:
            motivos.append(f"{abs(p['porc_vs_mediana']):.0f}% debajo de la mediana")
        if p["bajas"] >= config.MIN_BAJAS and p["baja_total_porc"] >= config.MIN_BAJA_TOTAL_PORC:
            motivos.append(f"bajó {p['bajas']} veces ({p['baja_total_porc']:.0f}%)")
        p["oportunidad"] = bool(motivos)
        p["motivos"] = motivos
        # Puntaje para ordenar: cuánto más barata y cuánto más bajó
        p["puntaje"] = 0 if p["dato_dudoso"] else round(
            max(0, -(p["porc_vs_mediana"] or 0)) + p["baja_total_porc"] + 3 * p["bajas"], 1)

    ultima = db.execute("SELECT * FROM corridas ORDER BY fecha DESC LIMIT 1").fetchone()
    salida = {
        "ciudad": config.CIUDAD,
        "generado": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "moneda_analisis": config.MONEDA_ANALISIS,
        "moneda_alquiler": config.MONEDA_ALQUILER,
        "ultima_corrida": dict(zip(["fecha", "encontradas", "nuevas", "bajas", "subas",
                                     "retiradas"], ultima)) if ultima else None,
        "propiedades": sorted(props, key=lambda p: -p["puntaje"]),
    }
    os.makedirs(os.path.dirname(config.SALIDA_WEB), exist_ok=True)
    with open(config.SALIDA_WEB, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(",", ":"))
    return len(props)


if __name__ == "__main__":
    print(f"{generar_datos_web()} propiedades exportadas")
