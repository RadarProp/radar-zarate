"""Paso único: conecta el radar con tu cuenta de desarrollador de MercadoLibre.

Normalmente lo corre GitHub con la acción "Conectar con MercadoLibre".
También se puede correr en una computadora:
    python autorizar.py
"""
import os
import sys
import urllib.parse

from ml_api import API, TOKEN_FILE, _http


def main():
    client_id = os.environ.get("ML_CLIENT_ID") or input("Client ID (App ID): ").strip()
    secret = os.environ.get("ML_CLIENT_SECRET") or input("Client Secret: ").strip()
    redirect = os.environ.get("ML_REDIRECT_URI") or input(
        "Redirect URI (la misma que pusiste al crear la app): "
    ).strip()

    pegado = os.environ.get("ML_CODE", "").strip()
    if not pegado:
        url = "https://auth.mercadolibre.com.ar/authorization?" + urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
        })
        print("\n1) Abrí este link, iniciá sesión y aceptá:\n")
        print(url)
        print("\n2) Te va a llevar a tu Redirect URI con '?code=...' en la dirección.")
        pegado = input("   Pegá acá esa dirección completa (o solo el código): ").strip()

    code = pegado
    if "code=" in pegado:
        code = urllib.parse.parse_qs(urllib.parse.urlparse(pegado).query)["code"][0]

    r = _http("POST", f"{API}/oauth/token", data={
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": secret,
        "code": code,
        "redirect_uri": redirect,
    })
    refresh = r.get("refresh_token")
    if not refresh:
        print("No llegó refresh_token. Revisá que la app tenga el permiso 'offline_access'.")
        print(r)
        sys.exit(1)

    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    with open(TOKEN_FILE, "w") as f:
        f.write(refresh)
    if os.environ.get("GITHUB_ACTIONS"):
        # En GitHub no se muestra: queda guardado en el caché privado del repositorio
        print("Listo: el radar quedó conectado a MercadoLibre.")
    else:
        print(f"\nListo. Quedó guardado en {TOKEN_FILE}.")


if __name__ == "__main__":
    main()
