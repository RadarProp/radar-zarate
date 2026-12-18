"""Cliente mínimo de la API oficial de MercadoLibre (OAuth + búsquedas).

Las credenciales se leen de variables de entorno:
    ML_CLIENT_ID, ML_CLIENT_SECRET, ML_REFRESH_TOKEN
El refresh token se renueva en cada uso; el nuevo se guarda en
data/refresh_token.txt para la próxima corrida.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.mercadolibre.com"
TOKEN_FILE = "data/refresh_token.txt"


class MLError(Exception):
    pass


def _http(method, url, data=None, headers=None, reintentos=4):
    headers = dict(headers or {})
    headers.setdefault("Accept", "application/json")
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    espera = 2
    for intento in range(reintentos):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            detalle = e.read().decode(errors="replace")[:500]
            # 429 = demasiadas consultas; 5xx = error temporal de ML
            if e.code in (429, 500, 502, 503, 504) and intento < reintentos - 1:
                time.sleep(espera)
                espera *= 2
                continue
            raise MLError(f"HTTP {e.code} en {url}\n{detalle}") from None
        except urllib.error.URLError as e:
            if intento < reintentos - 1:
                time.sleep(espera)
                espera *= 2
                continue
            raise MLError(f"No se pudo conectar a {url}: {e}") from None


def leer_refresh_token():
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            t = f.read().strip()
            if t:
                return t
    t = os.environ.get("ML_REFRESH_TOKEN", "").strip()
    if not t:
        raise MLError(
            "Falta conectar con MercadoLibre. Corré una vez la acción 'Conectar con MercadoLibre' (ver LEEME.md)."
        )
    return t


def obtener_access_token():
    client_id = os.environ.get("ML_CLIENT_ID")
    secret = os.environ.get("ML_CLIENT_SECRET")
    if not client_id or not secret:
        raise MLError("Faltan ML_CLIENT_ID y/o ML_CLIENT_SECRET.")
    r = _http("POST", f"{API}/oauth/token", data={
        "grant_type": "refresh_token",
        "client_id": client_id,
        "client_secret": secret,
        "refresh_token": leer_refresh_token(),
    })
    nuevo = r.get("refresh_token")
    if nuevo:  # MercadoLibre entrega uno nuevo y el viejo deja de servir
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        with open(TOKEN_FILE, "w") as f:
            f.write(nuevo)
    return r["access_token"]


class Cliente:
    def __init__(self, access_token):
        self.h = {"Authorization": f"Bearer {access_token}"}

    def get(self, path, **params):
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{API}{path}" + (f"?{q}" if q else "")
        time.sleep(0.3)  # ritmo amable con la API
        return _http("GET", url, headers=self.h)
