"""Recolector diario: consulta la API de MercadoLibre y las webs propias de
inmobiliarias de Zárate (webs.py), guarda precios y detecta bajas. Después
genera web/data.json para el mapa.

Cada fuente se maneja por separado: si una falla ese día, sus propiedades
no se marcan como retiradas.

Uso:
    python recolectar.py
"""
import os
import sqlite3
import unicodedata
from datetime import datetime, timezone

import config
from analizar import generar_datos_web
from ml_api import Cliente, MLError, obtener_access_token

LIMITE = 50          # máximo por página que acepta la búsqueda
OFFSET_MAX = 1000    # la búsqueda no deja paginar más allá de esto


def normalizar(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


# --- Base de datos ----------------------------------------------------------
ESQUEMA = """
CREATE TABLE IF NOT EXISTS propiedades (
    id TEXT PRIMARY KEY,
    titulo TEXT, link TEXT, tipo TEXT, operacion TEXT,
    barrio TEXT, direccion TEXT, lat REAL, lng REAL,
    m2_cubiertos REAL, m2_totales REAL, ambientes INTEGER, dormitorios INTEGER,
    moneda TEXT, precio_actual REAL, precio_inicial REAL,
    primera_vez TEXT, ultima_vez TEXT, activa INTEGER DEFAULT 1,
    fuente TEXT, inmobiliaria TEXT, foto TEXT, banos INTEGER, descripcion TEXT, fotos TEXT
);
CREATE TABLE IF NOT EXISTS precios (
    id TEXT, fecha TEXT, precio REAL, moneda TEXT,
    PRIMARY KEY (id, fecha)
);
CREATE TABLE IF NOT EXISTS corridas (
    fecha TEXT PRIMARY KEY, encontradas INTEGER, nuevas INTEGER,
    bajas INTEGER, subas INTEGER, dadas_de_baja INTEGER
);
"""


def abrir_db():
    os.makedirs(os.path.dirname(config.BASE_DE_DATOS), exist_ok=True)
    db = sqlite3.connect(config.BASE_DE_DATOS)
    db.executescript(ESQUEMA)
    # Bases creadas antes de sumar las webs de inmobiliarias
    columnas = {r[1] for r in db.execute("PRAGMA table_info(propiedades)")}
    for col, tipo in (("fuente", "TEXT"), ("inmobiliaria", "TEXT"), ("foto", "TEXT"),
                      ("banos", "INTEGER"), ("descripcion", "TEXT"),
                      ("fotos", "TEXT"), ("expensas", "REAL"), ("cochera", "INTEGER"),
                      ("mascotas", "INTEGER")):
        if col not in columnas:
            db.execute(f"ALTER TABLE propiedades ADD COLUMN {col} {tipo}")
    db.execute("UPDATE propiedades SET fuente='MercadoLibre' WHERE fuente IS NULL")
    # Íconos guardados como foto en las primeras corridas: se borran para que
    # entre la foto real del aviso
    for patron in ("%icon%", "%logo%", "%nodisponible%", "%.svg", "%.gif"):
        db.execute("UPDATE propiedades SET foto=NULL WHERE foto LIKE ?", (patron,))
    db.commit()
    return db


# --- Ubicación ------------------------------------------------------------------
def buscar_filtro(resp, filtro_id, nombre):
    """Busca en los filtros de la respuesta el valor cuyo nombre coincide."""
    for grupo in ("filters", "available_filters"):
        for f in resp.get(grupo, []):
            if f.get("id") != filtro_id:
                continue
            for v in f.get("values", []):
                if normalizar(v.get("name")) == normalizar(nombre):
                    return v["id"]
    return None


def resolver_ubicacion(cli):
    base = dict(category=config.CATEGORIA_INMUEBLES, limit=1)
    r = cli.get(f"/sites/{config.SITE_ID}/search", **base)
    estado = buscar_filtro(r, "state", config.PROVINCIA)
    if not estado:
        disponibles = [v["name"] for f in r.get("available_filters", [])
                       if f.get("id") == "state" for v in f.get("values", [])]
        raise MLError(f"No encontré la provincia '{config.PROVINCIA}'. "
                      f"Opciones: {disponibles}")
    r = cli.get(f"/sites/{config.SITE_ID}/search", state=estado, **base)
    ciudad = buscar_filtro(r, "city", config.CIUDAD)
    if not ciudad:
        disponibles = [v["name"] for f in r.get("available_filters", [])
                       if f.get("id") == "city" for v in f.get("values", [])]
        raise MLError(f"No encontré la ciudad '{config.CIUDAD}'. "
                      f"Algunas opciones: {disponibles[:40]}")
    return estado, ciudad


# --- Lectura de publicaciones --------------------------------------------------
def atributo(item, attr_id):
    for a in item.get("attributes") or []:
        if a.get("id") == attr_id:
            vs = a.get("value_struct")
            if vs and vs.get("number") is not None:
                return vs["number"]
            return a.get("value_name")
    return None


def numero(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = "".join(c for c in str(v).replace(",", ".") if c.isdigit() or c == ".")
    try:
        return float(s) if s else None
    except ValueError:
        return None


def parsear(item):
    loc = item.get("location") or {}
    barrio = (loc.get("neighborhood") or {}).get("name")
    return {
        "id": item["id"],
        "fuente": "MercadoLibre", "inmobiliaria": None,
        "foto": item.get("thumbnail"), "banos": numero(atributo(item, "FULL_BATHROOMS")),
        "titulo": item.get("title"),
        "link": item.get("permalink"),
        "tipo": atributo(item, "PROPERTY_TYPE"),
        "operacion": atributo(item, "OPERATION"),
        "barrio": barrio,
        "direccion": loc.get("address_line"),
        "lat": numero(loc.get("latitude")),
        "lng": numero(loc.get("longitude")),
        "m2_cubiertos": numero(atributo(item, "COVERED_AREA")),
        "m2_totales": numero(atributo(item, "TOTAL_AREA")),
        "ambientes": numero(atributo(item, "ROOMS")),
        "dormitorios": numero(atributo(item, "BEDROOMS")),
        "moneda": item.get("currency_id"),
        "precio": numero(item.get("price")),
    }


def completar_ubicaciones(cli, props):
    """La búsqueda a veces no trae coordenadas; las pide en tandas de 20."""
    faltan = [p for p in props if p["lat"] is None or p["lng"] is None]
    for i in range(0, len(faltan), 20):
        tanda = faltan[i:i + 20]
        r = cli.get("/items", ids=",".join(p["id"] for p in tanda),
                    attributes="id,location")
        por_id = {x["body"]["id"]: x["body"] for x in r if x.get("code") == 200}
        for p in tanda:
            loc = (por_id.get(p["id"]) or {}).get("location") or {}
            p["lat"] = numero(loc.get("latitude"))
            p["lng"] = numero(loc.get("longitude"))
            p["direccion"] = p["direccion"] or loc.get("address_line")
            p["barrio"] = p["barrio"] or (loc.get("neighborhood") or {}).get("name")


def descargar(cli, estado, ciudad):
    props, offset, total = [], 0, None
    while True:
        r = cli.get(f"/sites/{config.SITE_ID}/search",
                    category=config.CATEGORIA_INMUEBLES, state=estado, city=ciudad,
                    limit=LIMITE, offset=offset)
        total = r.get("paging", {}).get("total", 0)
        resultados = r.get("results", [])
        props += [parsear(x) for x in resultados]
        offset += LIMITE
        if not resultados or offset >= min(total, OFFSET_MAX):
            break
    if total > OFFSET_MAX:
        print(f"Aviso: hay {total} publicaciones y la API deja leer {OFFSET_MAX}. "
              "Para cubrir todo, dividí por tipo de propiedad o rango de precio.")
    if config.SOLO_VENTA:
        props = [p for p in props if normalizar(p["operacion"]) in ("venta", "")]
    # Sin duplicados
    return list({p["id"]: p for p in props}.values())


# --- Guardado e historial -------------------------------------------------------
def guardar(db, props, hoy, fuente, operacion=None, retirar=True):
    nuevas = bajas = subas = 0
    vistos = set()
    for p in props:
        p.setdefault("descripcion", None)
        p.setdefault("banos", None)
        for campo in ("expensas", "cochera", "mascotas"):
            p.setdefault(campo, None)
        vistos.add(p["id"])
        fila = db.execute("SELECT precio_actual, moneda FROM propiedades WHERE id=?",
                          (p["id"],)).fetchone()
        if fila is None:
            nuevas += 1
            db.execute("""INSERT INTO propiedades
                (id, titulo, link, tipo, operacion, barrio, direccion, lat, lng,
                 m2_cubiertos, m2_totales, ambientes, dormitorios, moneda,
                 precio_actual, precio_inicial, primera_vez, ultima_vez, activa,
                 fuente, inmobiliaria, foto, banos, descripcion, expensas, cochera, mascotas)
                VALUES (:id,:titulo,:link,:tipo,:operacion,:barrio,:direccion,:lat,:lng,
                 :m2_cubiertos,:m2_totales,:ambientes,:dormitorios,:moneda,
                 :precio,:precio,:hoy,:hoy,1,:fuente,:inmobiliaria,:foto,:banos,:descripcion,
                 :expensas,:cochera,:mascotas)""",
                       {**p, "hoy": hoy})
        else:
            anterior, moneda_ant = fila
            if p["precio"] is not None and anterior is not None and p["moneda"] == moneda_ant:
                if p["precio"] < anterior:
                    bajas += 1
                elif p["precio"] > anterior:
                    subas += 1
            db.execute("""UPDATE propiedades SET titulo=:titulo, link=:link, tipo=:tipo,
                barrio=COALESCE(:barrio, barrio), direccion=COALESCE(:direccion, direccion),
                lat=COALESCE(:lat, lat), lng=COALESCE(:lng, lng),
                m2_cubiertos=COALESCE(:m2_cubiertos, m2_cubiertos),
                m2_totales=COALESCE(:m2_totales, m2_totales),
                expensas=COALESCE(:expensas, expensas), cochera=COALESCE(:cochera, cochera),
                mascotas=COALESCE(:mascotas, mascotas),
                ambientes=COALESCE(:ambientes, ambientes),
                dormitorios=COALESCE(:dormitorios, dormitorios), banos=COALESCE(:banos, banos),
                moneda=:moneda, precio_actual=COALESCE(:precio, precio_actual),
                ultima_vez=:hoy, activa=1, fuente=:fuente,
                inmobiliaria=COALESCE(:inmobiliaria, inmobiliaria), foto=COALESCE(:foto, foto),
                descripcion=COALESCE(:descripcion, descripcion)
                WHERE id=:id""", {**p, "hoy": hoy})
        # Un registro de precio por día; si cambia en el día, queda el último
        db.execute("INSERT OR REPLACE INTO precios VALUES (?,?,?,?)",
                   (p["id"], hoy, p["precio"], p["moneda"]))

    # Las de esta fuente que ya no aparecen se marcan como retiradas (vendidas o pausadas)
    # (venta y alquiler por separado, si la fuente los lee aparte)
    if operacion:
        activas = [r[0] for r in db.execute(
            "SELECT id FROM propiedades WHERE activa=1 AND fuente=? "
            "AND COALESCE(operacion, 'Venta')=?", (fuente, operacion))]
    else:
        activas = [r[0] for r in db.execute(
            "SELECT id FROM propiedades WHERE activa=1 AND fuente=?", (fuente,))]
    retiradas = [i for i in activas if i not in vistos] if retirar else []
    db.executemany("UPDATE propiedades SET activa=0 WHERE id=?", [(i,) for i in retiradas])

    db.commit()
    return nuevas, bajas, subas, len(retiradas)


def leer_mercadolibre():
    if not (os.environ.get("ML_CLIENT_ID") and os.environ.get("ML_CLIENT_SECRET")):
        print("MercadoLibre: todavía sin conectar, se saltea.")
        return None
    try:
        cli = Cliente(obtener_access_token())
        estado, ciudad = resolver_ubicacion(cli)
        print(f"{config.CIUDAD}: estado={estado} ciudad={ciudad}")
        props = descargar(cli, estado, ciudad)
        completar_ubicaciones(cli, props)
        return props or None
    except MLError as e:
        print(f"MercadoLibre: ERROR {e}")
        return None


def leer_webs():
    try:
        import webs
        return webs.leer_todas()
    except Exception as e:
        print(f"Webs de inmobiliarias: no se pudieron leer ({type(e).__name__}: {e})")
        return {}


def main():
    hoy = datetime.now(timezone.utc).date().isoformat()
    db = abrir_db()
    from importar import importar
    n = importar(db)
    if n:
        print(f"Importadas {n} propiedades del relevamiento previo.")

    fuentes = {"MercadoLibre": leer_mercadolibre(), **leer_webs()}
    total = [0, 0, 0, 0, 0]
    for clave, props in fuentes.items():
        fuente, operacion = clave if isinstance(clave, tuple) else (clave, None)
        nombre = f"{fuente} ({operacion.lower()})" if operacion else fuente
        if not props:
            # No pisar el historial si una fuente respondió vacío por un problema puntual
            print(f"{nombre}: sin datos hoy; no se marca nada como retirado.")
            continue
        # Si una web devuelve mucho menos que lo que venía mostrando, casi seguro
        # se leyó a medias (una página que no cargó): ese día no se retira nada
        activas = db.execute("SELECT COUNT(*) FROM propiedades WHERE activa=1 AND fuente=? "
                             "AND COALESCE(operacion, 'Venta')=COALESCE(?, COALESCE(operacion, 'Venta'))",
                             (fuente, operacion)).fetchone()[0]
        incompleta = activas >= 10 and len(props) < activas * config.MIN_PORC_LECTURA / 100
        if incompleta:
            print(f"{nombre}: llegaron {len(props)} de {activas} que había; "
                  "parece una lectura incompleta, hoy no se retira nada.")
        nuevas, bajas, subas, retiradas = guardar(db, props, hoy, fuente, operacion,
                                                  retirar=not incompleta)
        print(f"{nombre}: {len(props)} | nuevas: {nuevas} | bajaron: {bajas} | "
              f"subieron: {subas} | retiradas: {retiradas}")
        for i, v in enumerate((len(props), nuevas, bajas, subas, retiradas)):
            total[i] += v
    db.execute("INSERT OR REPLACE INTO corridas VALUES (?,?,?,?,?,?)", (hoy, *total))
    db.commit()

    # Revisar el link de cada aviso activo y sacar los que ya no están
    try:
        from verificar import verificar
        cuenta = verificar(db)
        total[4] += cuenta["baja"]
        db.execute("INSERT OR REPLACE INTO corridas VALUES (?,?,?,?,?,?)", (hoy, *total))
        db.commit()
    except Exception as e:
        print(f"Revisión de links: no se pudo hacer ({type(e).__name__}: {e})")

    # Ubicar en el mapa lo que vino sin coordenadas (calle o barrio)
    try:
        from geocodificar import geocodificar
        geocodificar(db)
    except Exception as e:
        print(f"Ubicaciones: no se pudo buscar ({type(e).__name__}: {e})")

    n = generar_datos_web(db)
    print(f"Mapa actualizado: {n} propiedades en {config.SALIDA_WEB}")


if __name__ == "__main__":
    main()
