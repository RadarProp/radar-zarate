"""Carga en la base las propiedades de data/importados.json (relevamiento
previo hecho a mano/por Claude en Zonaprop, Argenprop, MercadoLibre y webs
de inmobiliarias). Se puede correr muchas veces: no duplica nada y no pisa
datos que el radar ya haya actualizado.

Uso: python importar.py
"""
import json
import os

import config

ARCHIVO = "data/importados.json"


def importar(db):
    if not os.path.exists(ARCHIVO):
        return 0
    with open(ARCHIVO, encoding="utf-8") as f:
        props = json.load(f)["propiedades"]
    nuevas = 0
    for p in props:
        hist = [h for h in p.get("historial") or [] if h[0]]
        primera = hist[0][0] if hist else p["ultima_vez"]
        inicial = hist[0][1] if hist else p["precio"]
        cur = db.execute("""INSERT OR IGNORE INTO propiedades
            (id, titulo, link, tipo, operacion, barrio, direccion, lat, lng,
             m2_cubiertos, m2_totales, ambientes, dormitorios, moneda,
             precio_actual, precio_inicial, primera_vez, ultima_vez, activa,
             fuente, inmobiliaria, foto, banos)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
            (p["id"], p["titulo"], p["link"], p["tipo"], "Venta", p["barrio"],
             p["direccion"], p["lat"], p["lng"], p["m2"], p.get("m2_totales"),
             p.get("ambientes"), p.get("dormitorios"),
             p["moneda"], p["precio"], inicial, primera, p["ultima_vez"],
             p["fuente"], p["inmobiliaria"], p.get("foto"), p.get("banos")))
        if not cur.rowcount:
            # Ya estaba: completar solo lo que falte (foto, ambientes, etc.)
            db.execute("""UPDATE propiedades SET
                foto=COALESCE(foto, ?), ambientes=COALESCE(ambientes, ?),
                dormitorios=COALESCE(dormitorios, ?), banos=COALESCE(banos, ?),
                m2_totales=COALESCE(m2_totales, ?), lat=COALESCE(lat, ?), lng=COALESCE(lng, ?)
                WHERE id=?""", (p.get("foto"), p.get("ambientes"), p.get("dormitorios"),
                                p.get("banos"), p.get("m2_totales"), p["lat"], p["lng"], p["id"]))
        else:
            nuevas += 1
            for fecha, precio in hist:
                db.execute("INSERT OR IGNORE INTO precios VALUES (?,?,?,?)",
                           (p["id"], fecha, precio, p["moneda"]))
    db.commit()
    return nuevas


if __name__ == "__main__":
    from recolectar import abrir_db
    print(f"Importadas: {importar(abrir_db())} propiedades nuevas")
