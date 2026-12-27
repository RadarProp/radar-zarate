"""Carga en la base las propiedades de data/importados.json: el relevamiento de
Zonaprop, Argenprop y MercadoLibre que hace la rutina diaria de Claude (GitHub
no puede leer esos portales). Se puede correr muchas veces: no duplica nada.

Si una propiedad ya estaba, se actualiza su precio (guardando el historial),
se marca como vista ese día y se completan los datos que falten (foto,
descripción, ambientes, dormitorios, baños, m², ubicación).

Campos de cada propiedad en el archivo (los marcados con * son obligatorios):
  id*, fuente*, titulo*, tipo*, barrio*, moneda*, ultima_vez* (AAAA-MM-DD),
  operacion ("Venta" o "Alquiler"; si falta es Venta; el precio de un
  alquiler es por mes),
  precio, link, inmobiliaria, direccion, lat, lng, m2 (cubiertos), m2_totales,
  ambientes, dormitorios, banos, foto (link a la imagen principal), fotos
  (lista de links a todas las fotos), descripcion (texto corto del aviso),
  historial ([[fecha, precio], ...]), expensas (pesos por mes), cochera
  (cantidad; 0 si dice sin cochera), mascotas (true si acepta, false si no)

Uso: python importar.py
"""
import json
import os

ARCHIVO = "data/importados.json"


def importar(db):
    if not os.path.exists(ARCHIVO):
        return 0
    with open(ARCHIVO, encoding="utf-8") as f:
        props = json.load(f)["propiedades"]
    nuevas = 0
    for p in props:
        hist = [h for h in p.get("historial") or [] if h and h[0]]
        if p.get("precio") is not None and not any(h[0] == p["ultima_vez"] for h in hist):
            hist.append([p["ultima_vez"], p["precio"]])
        primera = hist[0][0] if hist else p["ultima_vez"]
        inicial = hist[0][1] if hist else p.get("precio")
        fotos = json.dumps(p["fotos"][:15]) if p.get("fotos") else None
        mascotas = None if p.get("mascotas") is None else int(bool(p["mascotas"]))
        extra = (p.get("foto"), p.get("descripcion"), p.get("ambientes"), p.get("dormitorios"),
                 p.get("banos"), p.get("m2_totales"), p.get("lat"), p.get("lng"), p.get("m2"),
                 p.get("expensas"), p.get("cochera"), mascotas)
        fila = db.execute("SELECT ultima_vez, activa FROM propiedades WHERE id=?",
                          (p["id"],)).fetchone()
        if fila is None:
            db.execute("""INSERT INTO propiedades
                (id, titulo, link, tipo, operacion, barrio, direccion, lat, lng,
                 m2_cubiertos, m2_totales, ambientes, dormitorios, moneda,
                 precio_actual, precio_inicial, primera_vez, ultima_vez, activa,
                 fuente, inmobiliaria, foto, banos, descripcion, fotos, expensas, cochera, mascotas)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)""",
                (p["id"], p["titulo"], p.get("link"), p["tipo"], p.get("operacion") or "Venta", p["barrio"],
                 p.get("direccion"), p.get("lat"), p.get("lng"), p.get("m2"), p.get("m2_totales"),
                 p.get("ambientes"), p.get("dormitorios"), p["moneda"], p.get("precio"),
                 inicial, primera, p["ultima_vez"], p["fuente"], p.get("inmobiliaria"),
                 p.get("foto"), p.get("banos"), p.get("descripcion"), fotos,
                 p.get("expensas"), p.get("cochera"), mascotas))
            nuevas += 1
        else:
            ultima, activa = fila
            # Solo un relevamiento más nuevo mueve el precio y la fecha;
            # una propiedad dada de baja por el radar no se revive con datos viejos
            if p["ultima_vez"] > (ultima or "") and (activa or p["ultima_vez"] > (ultima or "")):
                db.execute("""UPDATE propiedades SET precio_actual=COALESCE(?, precio_actual),
                    ultima_vez=?, activa=1, titulo=?, link=COALESCE(?, link) WHERE id=?""",
                    (p.get("precio"), p["ultima_vez"], p["titulo"], p.get("link"), p["id"]))
            db.execute("""UPDATE propiedades SET
                foto=COALESCE(foto, ?), descripcion=COALESCE(?, descripcion),
                ambientes=COALESCE(ambientes, ?), dormitorios=COALESCE(dormitorios, ?),
                banos=COALESCE(banos, ?), m2_totales=COALESCE(m2_totales, ?),
                lat=COALESCE(lat, ?), lng=COALESCE(lng, ?), m2_cubiertos=COALESCE(m2_cubiertos, ?),
                expensas=COALESCE(?, expensas), cochera=COALESCE(?, cochera),
                mascotas=COALESCE(?, mascotas), fotos=COALESCE(?, fotos)
                WHERE id=?""", (*extra, fotos, p["id"]))
        for fecha, precio in hist:
            db.execute("INSERT OR IGNORE INTO precios VALUES (?,?,?,?)",
                       (p["id"], fecha, precio, p["moneda"]))
    db.commit()
    return nuevas


if __name__ == "__main__":
    from recolectar import abrir_db
    print(f"Importadas: {importar(abrir_db())} propiedades nuevas")
