"""Busca en OpenStreetMap (Nominatim) la ubicación de las propiedades que no
traen coordenadas: primero la calle y altura, y si no, el barrio. Guarda lo
que encuentra en data/ubicaciones.json para no volver a preguntar.

Respeta las reglas de uso de Nominatim: una consulta por segundo como mucho,
un nombre de programa identificable y caché de resultados. Solo acepta
resultados dentro del partido de Zárate.

Uso: python geocodificar.py
"""
import json
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import date

import config

ARCHIVO = "data/ubicaciones.json"
URL = "https://nominatim.openstreetmap.org/search"
AGENTE = "RadarZarate/1.0 (+https://github.com/RadarProp/radar-zarate)"
MAX_CONSULTAS = 150         # por corrida (unos 3 minutos)
REINTENTAR_DIAS = 30        # lo no encontrado se vuelve a buscar después de esto
# Partido de Zárate (con margen): sur, norte, oeste, este
CAJA = (-34.35, -33.85, -59.35, -58.85)


def cargar():
    if not os.path.exists(ARCHIVO):
        return {"lugares": {}, "no_encontrados": {}}
    with open(ARCHIVO, encoding="utf-8") as f:
        datos = json.load(f)
    datos.setdefault("lugares", {})
    datos.setdefault("no_encontrados", {})
    return datos


def guardar(datos):
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
        f.write("\n")


def limpiar_barrio(barrio):
    """'Estancia El Aduar (Atucha)' -> 'Estancia El Aduar'; 'Lima (B° Luz y Fuerza)' -> 'Lima'."""
    b = re.sub(r"\(.*?\)", "", barrio or "").strip()
    b = re.sub(r"^(barrio|b°)\s+", "", b, flags=re.I)
    return b


def es_calle(direccion, barrio):
    """Solo vale la pena buscar 'Calle 1234' o 'Calle al 1200'."""
    from analizar import clave_direccion
    d = (direccion or "").strip()
    if not d or d.lower() == (barrio or "").lower():
        return False
    if re.search(r"\blote\b|\bkm\b|ruta|venta|c[oó]digo|terminad|^calle\s+\d", d, re.I):
        return False
    return clave_direccion(d) is not None


def consultar(texto):
    q = urllib.parse.urlencode({"q": texto, "format": "json", "limit": 1,
                                "countrycodes": "ar"})
    pedido = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(pedido, timeout=20) as r:
        res = json.load(r)
    if not res:
        return None
    lat, lng = float(res[0]["lat"]), float(res[0]["lon"])
    if not (CAJA[0] <= lat <= CAJA[1] and CAJA[2] <= lng <= CAJA[3]):
        return None
    return {"lat": round(lat, 5), "lng": round(lng, 5), "fuente": "OpenStreetMap (Nominatim)"}


def pendientes(db, datos):
    """Textos a buscar, en orden: direcciones primero, después barrios."""
    conocidos = {k.lower() for k in datos["lugares"]}
    hoy = date.today().toordinal()
    vistos, calles, barrios = set(), [], []
    from analizar import zona_de, _norm
    claves = [_norm(k) for k in datos["lugares"]]
    for direccion, barrio in db.execute(
            "SELECT direccion, barrio FROM propiedades WHERE activa=1 AND lat IS NULL"):
        b = limpiar_barrio(barrio)
        # En Lima, Escalada, barrios cerrados y chacras la calle confunde
        # (OpenStreetMap la encuentra en la ciudad): ahí va el centro del barrio
        if es_calle(direccion, barrio) and zona_de(barrio) == "Zárate urbano":
            calles.append((direccion.strip(), f"{direccion}, {config.CIUDAD}, Buenos Aires"))
        ya = any(k and k in _norm(barrio) for k in claves)
        if b and not ya and b.lower() not in ("zárate", "zarate", "sin barrio", "centro"):
            barrios.append((b, f"{b}, {config.CIUDAD}, Buenos Aires"))
    for clave, texto in calles + barrios:
        if clave.lower() in conocidos or clave in vistos:
            continue
        intento = datos["no_encontrados"].get(clave)
        if intento and hoy - date.fromisoformat(intento).toordinal() < REINTENTAR_DIAS:
            continue
        vistos.add(clave)
        yield clave, texto


def geocodificar(db=None):
    db = db or sqlite3.connect(config.BASE_DE_DATOS)
    datos = cargar()
    hechas = encontradas = 0
    for clave, texto in pendientes(db, datos):
        if hechas >= MAX_CONSULTAS:
            break
        hechas += 1
        try:
            lugar = consultar(texto)
        except Exception as e:  # sin red o Nominatim no responde: se sigue mañana
            print(f"  Nominatim no respondió ({e}); se reintenta en la próxima corrida")
            break
        finally:
            time.sleep(1.1)
        if lugar:
            datos["lugares"][clave] = lugar
            datos["no_encontrados"].pop(clave, None)
            encontradas += 1
            print(f"  ubicado: {clave} -> {lugar['lat']}, {lugar['lng']}")
        else:
            datos["no_encontrados"][clave] = date.today().isoformat()
            print(f"  sin resultado en Zárate: {clave}")
    if hechas:
        guardar(datos)
    print(f"Ubicaciones: {encontradas} nuevas de {hechas} consultas")
    return encontradas


if __name__ == "__main__":
    from recolectar import abrir_db
    geocodificar(abrir_db())
