"""Revisa el link de cada propiedad activa y saca las que ya no están publicadas.

Para cada aviso abre su página con un navegador sin pantalla y decide:
- "baja": la página dice que el aviso terminó (finalizado, vendido, reservado,
  no disponible...), devuelve 404/410, o redirige a un listado en vez de la ficha.
  La propiedad se marca como retirada y deja de verse en el mapa.
- "ok": la ficha sigue publicada. Se actualiza la fecha en que se vio.
- "sin verificar": la web bloqueó la visita, pidió un control antibots o no
  respondió. No se cambia nada; se vuelve a probar al día siguiente.

Una propiedad sin link no se puede revisar: deja de mostrarse cuando pasan
config.DIAS_VIGENCIA días sin que ninguna fuente la vuelva a ver.

Uso:
    python verificar.py            # revisa y guarda en la base
    python verificar.py --informe  # solo muestra qué haría, sin guardar
"""
import re
import sys
from datetime import datetime, timezone

TERMINADO = re.compile(
    r"ya no est[aá] (publicad|disponible)|aviso (finalizado|pausado|no disponible)|"
    r"fue finalizado|publicaci[oó]n (finalizada|pausada)|inmueble ?inexistente|"
    r"propiedad no (encontrada|disponible)|\bvendid[oa]\b|\breservad[oa]\b",
    re.I)
BLOQUEO = re.compile(r"confirm you are human|verify you are human|captcha|"
                     r"access denied|checking your browser|un momento", re.I)
# Dónde mirar el texto de estado: el comienzo de la página (título, encabezado)
LARGO_ENCABEZADO = 1200


def numero_aviso(link):
    m = re.search(r"(\d{6,}|lp\d+|codigo=\d+)", link or "")
    return m.group(1) if m else None


def revisar(page, link):
    try:
        resp = page.goto(link, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
    except Exception as e:
        return "sin verificar", f"no respondió ({type(e).__name__})"
    estado = resp.status if resp else 0
    texto = (page.title() + "\n" + page.inner_text("body"))[:LARGO_ENCABEZADO]
    if estado in (404, 410):
        return "baja", f"la página da {estado}"
    if BLOQUEO.search(texto) or estado in (401, 403, 429) or estado >= 500:
        return "sin verificar", f"la web bloqueó la visita ({estado})"
    if TERMINADO.search(texto):
        return "baja", TERMINADO.search(texto).group(0)
    num = numero_aviso(link)
    if num and num not in page.url:
        return "baja", "redirige a un listado"
    return "ok", ""


def verificar(db, guardar=True):
    from playwright.sync_api import sync_playwright
    hoy = datetime.now(timezone.utc).date().isoformat()
    filas = db.execute("""SELECT id, fuente, link FROM propiedades
                          WHERE activa=1 AND link IS NOT NULL""").fetchall()
    cuenta = {"ok": 0, "baja": 0, "sin verificar": 0}
    por_fuente = {}
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        ctx = nav.new_context(locale="es-AR", user_agent=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0 Safari/537.36 RadarZarate"))
        page = ctx.new_page()
        for pid, fuente, link in filas:
            resultado, motivo = revisar(page, link)
            cuenta[resultado] += 1
            por_fuente.setdefault(fuente, {"ok": 0, "baja": 0, "sin verificar": 0})[resultado] += 1
            if resultado == "baja":
                print(f"BAJA  {pid}  {motivo}  {link}")
            elif resultado == "sin verificar":
                print(f"SIN VERIFICAR  {pid}  {motivo}")
            if guardar and resultado == "baja":
                db.execute("UPDATE propiedades SET activa=0 WHERE id=?", (pid,))
            elif guardar and resultado == "ok":
                db.execute("UPDATE propiedades SET ultima_vez=? WHERE id=?", (hoy, pid))
        nav.close()
    if guardar:
        db.commit()
    for fuente, c in sorted(por_fuente.items()):
        print(f"{fuente}: {c['ok']} siguen, {c['baja']} dadas de baja, "
              f"{c['sin verificar']} sin verificar")
    print(f"Links revisados: {len(filas)} | siguen: {cuenta['ok']} | "
          f"dados de baja: {cuenta['baja']} | sin verificar: {cuenta['sin verificar']}")
    return cuenta


if __name__ == "__main__":
    from recolectar import abrir_db
    verificar(abrir_db(), guardar="--informe" not in sys.argv)
