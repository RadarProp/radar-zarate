"""Calcula precio por m², bajas de precio y oportunidades, y escribe
web/data.json para el mapa.

Se puede correr solo (python analizar.py) para regenerar el mapa sin
consultar la API.
"""
import json
import os
import sqlite3
import unicodedata
from datetime import date, datetime, timezone
from statistics import median

import config


def _norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def tipo_simple(tipo):
    t = _norm(tipo)
    for clave, nombre in (("depart", "Departamento"), ("ph", "PH"), ("casa", "Casa"),
                          ("terreno", "Terreno"), ("lote", "Terreno"), ("quinta", "Quinta"),
                          ("campo", "Campo"), ("local", "Local"), ("oficina", "Oficina"),
                          ("galpon", "Galpón"), ("deposito", "Galpón")):
        if clave in t:
            return nombre
    return "Otro"


def m2_para_comparar(tipo, cubiertos, totales):
    if tipo in ("Terreno", "Campo", "Quinta"):
        return totales or cubiertos
    return cubiertos or totales


def historial(db, pid, moneda):
    """Lista de (fecha, precio) solo cuando el precio cambió."""
    filas = db.execute("SELECT fecha, precio FROM precios WHERE id=? AND moneda=? "
                       "AND precio IS NOT NULL ORDER BY fecha", (pid, moneda)).fetchall()
    cambios = []
    for fecha, precio in filas:
        if not cambios or precio != cambios[-1][1]:
            cambios.append((fecha, precio))
    return cambios


def generar_datos_web(db=None):
    db = db or sqlite3.connect(config.BASE_DE_DATOS)
    hoy = datetime.now(timezone.utc).date()
    filas = db.execute("""SELECT id, titulo, link, tipo, barrio, direccion, lat, lng,
        m2_cubiertos, m2_totales, ambientes, dormitorios, moneda, precio_actual,
        precio_inicial, primera_vez FROM propiedades WHERE activa=1""").fetchall()

    props = []
    for (pid, titulo, link, tipo, barrio, direccion, lat, lng, m2c, m2t, amb, dorm,
         moneda, precio, precio_ini, primera) in filas:
        t = tipo_simple(tipo)
        m2 = m2_para_comparar(t, m2c, m2t)
        hist = historial(db, pid, moneda)
        bajas = sum(1 for a, b in zip(hist, hist[1:]) if b[1] < a[1])
        baja_total = 0.0
        if hist and hist[0][1] and precio is not None and precio < hist[0][1]:
            baja_total = round(100 * (hist[0][1] - precio) / hist[0][1], 1)
        props.append({
            "id": pid, "titulo": titulo, "link": link, "tipo": t,
            "barrio": barrio or "Sin barrio", "direccion": direccion,
            "lat": lat, "lng": lng, "m2": m2, "ambientes": amb, "dormitorios": dorm,
            "moneda": moneda, "precio": precio,
            "precio_m2": round(precio / m2) if (precio and m2 and m2 > 0) else None,
            "historial": hist, "bajas": bajas, "baja_total_porc": baja_total,
            "seguida_desde": primera,
            "dias_seguida": (hoy - date.fromisoformat(primera)).days if primera else 0,
        })

    # Medianas de precio por m² (solo en la moneda de análisis)
    grupos_barrio, grupos_tipo = {}, {}
    for p in props:
        if p["moneda"] != config.MONEDA_ANALISIS or not p["precio_m2"]:
            continue
        grupos_barrio.setdefault((p["tipo"], p["barrio"]), []).append(p["precio_m2"])
        grupos_tipo.setdefault(p["tipo"], []).append(p["precio_m2"])

    for p in props:
        p["mediana_m2"] = None
        p["comparado_con"] = None
        p["porc_vs_mediana"] = None
        if p["moneda"] == config.MONEDA_ANALISIS and p["precio_m2"]:
            barrio = grupos_barrio.get((p["tipo"], p["barrio"]), [])
            if len(barrio) >= config.MIN_COMPARABLES_BARRIO and p["barrio"] != "Sin barrio":
                p["mediana_m2"] = round(median(barrio))
                p["comparado_con"] = f"{p['tipo']} en {p['barrio']} ({len(barrio)})"
            elif len(grupos_tipo.get(p["tipo"], [])) >= config.MIN_COMPARABLES_BARRIO:
                lista = grupos_tipo[p["tipo"]]
                p["mediana_m2"] = round(median(lista))
                p["comparado_con"] = f"{p['tipo']} en {config.CIUDAD} ({len(lista)})"
            if p["mediana_m2"]:
                p["porc_vs_mediana"] = round(100 * (p["precio_m2"] - p["mediana_m2"])
                                             / p["mediana_m2"], 1)

        motivos = []
        if p["porc_vs_mediana"] is not None and p["porc_vs_mediana"] <= -config.PORC_DEBAJO_MEDIANA:
            motivos.append(f"{abs(p['porc_vs_mediana']):.0f}% debajo de la mediana")
        if p["bajas"] >= config.MIN_BAJAS and p["baja_total_porc"] >= config.MIN_BAJA_TOTAL_PORC:
            motivos.append(f"bajó {p['bajas']} veces ({p['baja_total_porc']:.0f}%)")
        p["oportunidad"] = bool(motivos)
        p["motivos"] = motivos
        # Puntaje para ordenar: cuánto más barata y cuánto más bajó
        p["puntaje"] = round(max(0, -(p["porc_vs_mediana"] or 0)) + p["baja_total_porc"]
                             + 3 * p["bajas"], 1)

    ultima = db.execute("SELECT * FROM corridas ORDER BY fecha DESC LIMIT 1").fetchone()
    salida = {
        "ciudad": config.CIUDAD,
        "generado": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "moneda_analisis": config.MONEDA_ANALISIS,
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
