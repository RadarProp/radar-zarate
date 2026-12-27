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
import json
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


ALQUILADO = re.compile(r"\b(alquilad[oa]|ya (fue|est[aá]) alquilad)", re.I)


def revisar(page, link, operacion="Venta"):
    try:
        resp = page.goto(link, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
    except Exception as e:
        return "sin verificar", f"no respondió ({type(e).__name__}: {str(e).splitlines()[0][:120]})", {}
    estado = resp.status if resp else 0
    texto = (page.title() + "\n" + page.inner_text("body"))[:LARGO_ENCABEZADO]
    if estado in (404, 410):
        return "baja", f"la página da {estado}", {}
    if BLOQUEO.search(texto) or estado in (401, 403, 429) or estado >= 500:
        return "sin verificar", f"la web bloqueó la visita ({estado})", {}
    if TERMINADO.search(texto):
        return "baja", TERMINADO.search(texto).group(0), {}
    if operacion == "Alquiler" and ALQUILADO.search(texto):
        return "baja", ALQUILADO.search(texto).group(0), {}
    num = numero_aviso(link)
    if num and num not in page.url:
        return "baja", "redirige a un listado", {}
    return "ok", "", ficha(page)


def ficha(page):
    """Foto principal y descripción del aviso, de las etiquetas que la web
    deja para compartir en redes (og:image, og:description)."""
    try:
        datos = page.evaluate("""() => {
          const m = n => { const e = document.querySelector(`meta[property="${n}"],meta[name="${n}"]`);
                           return e ? (e.content || '').trim() : ''; };
          // Todas las fotos grandes del aviso (galería), sin íconos ni logos
          const malas = /icon|logo|nodisponible|no-disponible|sin-foto|placeholder|avatar|banner|whatsapp|\\.svg|\\.gif/i;
          const fotos = [];
          const sumar = u => { if (u && /^https?:/.test(u) && !malas.test(u) && !fotos.includes(u)) fotos.push(u); };
          sumar(m('og:image'));
          for (const img of document.querySelectorAll('img')) {
            if (img.naturalWidth && img.naturalWidth < 300) continue;
            const u = img.dataset.src || img.dataset.lazySrc || img.dataset.original ||
                      (img.getAttribute('srcset') || '').split(',').pop().trim().split(' ')[0] || img.currentSrc || img.src;
            if (img.naturalWidth || /\\.(jpe?g|webp|png)(\\?|$)/i.test(u || '')) sumar(u);
          }
          for (const a of document.querySelectorAll('a[href]'))
            if (/\\.(jpe?g|webp)(\\?|$)/i.test(a.href)) sumar(a.href);
          // Texto de la ficha sin menús, buscadores, formularios ni pie de página
          const fuera = 'select,option,nav,header,footer,form,script,style,noscript,button,[role=navigation],[role=contentinfo]';
          const partes = [];
          const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          for (let n = tw.nextNode(); n && partes.join(' ').length < 8000; n = tw.nextNode()) {
            const p = n.parentElement;
            if (!p || p.closest(fuera)) continue;
            const t = n.textContent.trim();
            if (t) partes.push(t);
          }
          // Punto del mapa de la ficha, si la web lo pone (Leaflet, Google Maps, data-lat)
          const html = document.documentElement.innerHTML;
          const c = html.match(/(-3[34]\\.\\d{4,})\\s*[,&]\\s*(?:lng=|lon=)?(-5[89]\\.\\d{4,})/) ||
                    html.match(/lat["':=\\s]+(-3[34]\\.\\d{4,})[\\s\\S]{0,40}?(?:lng|lon)["':=\\s]+(-5[89]\\.\\d{4,})/i);
          return {foto: m('og:image') || m('twitter:image'), fotos: fotos.slice(0, 15),
                  lat: c ? parseFloat(c[1]) : null, lng: c ? parseFloat(c[2]) : null,
                  texto: partes.join(' '),
                  descripcion: m('og:description') || m('description') || m('twitter:description')};
        }""")
    except Exception:
        return {}
    foto = datos.get("foto") or None
    if foto and (not re.match(r"https?://", foto)
                 or re.search(r"(?i)icon|logo|nodisponible|no-disponible|\.svg", foto)):
        foto = None
    desc = " ".join((datos.get("descripcion") or "").split())
    # Descripciones genéricas de la web (no del aviso) no sirven
    if len(desc) < 40 or re.search(r"(?i)inmobiliaria .* (somos|líder)|bienvenid", desc):
        desc = None
    elif len(desc) > 500:
        desc = desc[:497].rsplit(" ", 1)[0] + "…"
    fotos = datos.get("fotos") or []
    if not foto and fotos:
        foto = fotos[0]
    import detalles
    datos_ficha = detalles.extraer(detalles.solo_del_aviso(datos.get("texto") or ""))
    lat, lng = datos.get("lat"), datos.get("lng")
    if not (lat and lng and -34.35 <= lat <= -33.85 and -59.35 <= lng <= -58.85):
        lat = lng = None          # solo puntos dentro del partido de Zárate
    return {"foto": foto, "descripcion": desc, "fotos": fotos, "lat": lat, "lng": lng, **datos_ficha}


def verificar(db, guardar=True):
    from playwright.sync_api import sync_playwright
    hoy = datetime.now(timezone.utc).date().isoformat()
    filas = db.execute("""SELECT id, fuente, link, COALESCE(operacion, 'Venta') FROM propiedades
                          WHERE activa=1 AND link IS NOT NULL""").fetchall()
    cuenta = {"ok": 0, "baja": 0, "sin verificar": 0}
    por_fuente = {}
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        ctx = nav.new_context(locale="es-AR", user_agent=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0 Safari/537.36 RadarZarate"))
        page = ctx.new_page()
        for pid, fuente, link, operacion in filas:
            resultado, motivo, extra = revisar(page, link, operacion)
            if motivo.startswith("no respondió"):
                # Una pestaña que se trabó no sirve para las siguientes: se abre otra y se prueba una vez más
                try:
                    page.close()
                except Exception:
                    pass
                page = ctx.new_page()
                resultado, motivo, extra = revisar(page, link, operacion)
            if extra.get("descripcion"):
                cuenta["con descripción"] = cuenta.get("con descripción", 0) + 1
            if extra.get("foto"):
                cuenta["con foto"] = cuenta.get("con foto", 0) + 1
            cuenta[resultado] += 1
            por_fuente.setdefault(fuente, {"ok": 0, "baja": 0, "sin verificar": 0})[resultado] += 1
            if resultado == "baja":
                print(f"BAJA  {pid}  {motivo}  {link}")
            elif resultado == "sin verificar":
                print(f"SIN VERIFICAR  {pid}  {motivo}")
            if guardar and resultado == "baja":
                db.execute("UPDATE propiedades SET activa=0 WHERE id=?", (pid,))
            elif guardar and resultado == "ok":
                fotos = json.dumps(extra["fotos"]) if extra.get("fotos") else None
                db.execute("""UPDATE propiedades SET ultima_vez=?, foto=COALESCE(?, foto),
                              descripcion=COALESCE(?, descripcion), fotos=COALESCE(?, fotos),
                              m2_cubiertos=COALESCE(m2_cubiertos, ?), m2_totales=COALESCE(m2_totales, ?),
                              expensas=COALESCE(?, expensas), cochera=COALESCE(?, cochera),
                              mascotas=COALESCE(?, mascotas), ambientes=COALESCE(ambientes, ?),
                              dormitorios=COALESCE(dormitorios, ?), banos=COALESCE(banos, ?),
                              lat=COALESCE(lat, ?), lng=COALESCE(lng, ?)
                              WHERE id=?""",
                           (hoy, extra.get("foto"), extra.get("descripcion"), fotos,
                            extra.get("m2_cubiertos"), extra.get("m2_totales"), extra.get("expensas"),
                            extra.get("cochera"), extra.get("mascotas"), extra.get("ambientes"),
                            extra.get("dormitorios"), extra.get("banos"),
                            extra.get("lat"), extra.get("lng"), pid))
                for campo in ("m2_cubiertos", "expensas", "cochera", "mascotas", "lat"):
                    if extra.get(campo) is not None:
                        cuenta[f"con {campo}"] = cuenta.get(f"con {campo}", 0) + 1
        nav.close()
    if guardar:
        db.commit()
    for fuente, c in sorted(por_fuente.items()):
        print(f"{fuente}: {c['ok']} siguen, {c['baja']} dadas de baja, "
              f"{c['sin verificar']} sin verificar")
    print(f"Links revisados: {len(filas)} | siguen: {cuenta['ok']} | "
          f"dados de baja: {cuenta['baja']} | sin verificar: {cuenta['sin verificar']} | "
          f"con foto: {cuenta.get('con foto', 0)} | con descripción: {cuenta.get('con descripción', 0)} | "
          f"con m²: {cuenta.get('con m2_cubiertos', 0)} | con expensas: {cuenta.get('con expensas', 0)} | "
          f"con cochera: {cuenta.get('con cochera', 0)} | con mascotas: {cuenta.get('con mascotas', 0)} | "
          f"con punto en el mapa de la ficha: {cuenta.get('con lat', 0)}")
    return cuenta


if __name__ == "__main__":
    from recolectar import abrir_db
    verificar(abrir_db(), guardar="--informe" not in sys.argv)
