"""Lee las propiedades en venta y en alquiler de las webs propias de
inmobiliarias de Zárate.

Cada web se abre con un navegador sin pantalla (Playwright), porque varias
cargan los avisos con JavaScript. De cada aviso se toma: link, título,
precio, moneda, dirección/zona y m² (cuando la web los muestra).

Si una web falla o no devuelve nada, se informa en el registro y sus
propiedades NO se marcan como retiradas ese día.

Uso suelto (para probar):  python webs.py [nombre_de_web]
"""
import json
import re
import sys
import unicodedata

import detalles

# --- Webs que se leen -------------------------------------------------------
# url: listado de ventas. patron: cómo es el link de cada ficha.
# paginar: "siguiente" (botón Siguiente/»), "scroll" (carga al bajar) o None.
# alquiler: lo mismo para el listado de alquileres (url y, si cambia, patron).
WEBS = {
    "Mattig": dict(
        url="https://www.inmobiliariamattig.com.ar/busqueda/todo/venta/",
        patron=r"/inmueble/[^\"'?#]+-(lp\d+)", paginar="scroll",
        alquiler=dict(url="https://www.inmobiliariamattig.com.ar/busqueda/todo/alquiler/")),
    "Iriarte": dict(
        url="https://dibellooperacionesinmobiliarias.tuinmobiliaria.com.ar/Venta",
        patron=r"/p/(\d+)-", paginar="siguiente",
        alquiler=dict(url="https://dibellooperacionesinmobiliarias.tuinmobiliaria.com.ar/Alquiler")),
    "Cadema": dict(
        url="https://cademaprop.com.ar/propiedades/?operation=sale",
        patron=r"/propiedades/(\d+)-", paginar="siguiente",
        alquiler=dict(url="https://cademaprop.com.ar/propiedades/?operation=rent")),
    "Mangiantini": dict(
        url=["https://www.mangiantini.com.ar/?tipo=venta&rubro=casas",
             "https://www.mangiantini.com.ar/?tipo=venta&rubro=departamentos",
             "https://www.mangiantini.com.ar/?tipo=venta&rubro=terrenos",
             "https://www.mangiantini.com.ar/?tipo=venta&rubro=locales"],
        patron=r"detalle\.php\?codigo=(\d+)&tipo=venta", paginar="siguiente",
        alquiler=dict(url=["https://www.mangiantini.com.ar/?tipo=alquiler&rubro=casas",
                           "https://www.mangiantini.com.ar/?tipo=alquiler&rubro=departamentos",
                           "https://www.mangiantini.com.ar/?tipo=alquiler&rubro=locales"],
                      patron=r"detalle\.php\?codigo=(\d+)&tipo=alquiler")),
    "Maya": dict(
        url="https://www.mayaprop.com.ar/propiedades.php?operacion=1",
        patron=r"detalle\.php\?id=([\w-]+)", paginar="siguiente",
        alquiler=dict(url="https://www.mayaprop.com.ar/propiedades.php?operacion=2")),
    "Yacoub": dict(
        url=["https://yacoub.com.ar/casas-en-venta-en-zarate/"],
        patron=r"/propiedad/[^/]+/(\d+)/", paginar=None,
        alquiler=dict(url=["https://yacoub.com.ar/casas-en-alquiler-en-zarate/"])),
    "Bartolomé De la Fuente": dict(
        url="https://www.bartolomedelafuente.ar/Venta",
        patron=r"/p/(\d+)-", paginar="siguiente",
        alquiler=dict(url="https://www.bartolomedelafuente.ar/Alquiler")),
}

# Localidades y barrios del partido de Zárate: solo entran avisos que los nombren.
ZONAS_ZARATE = ["zarate", "lima", "escalada", "atucha", "el aduar", "smithfield",
                "el casco", "chacras del parana", "puerto panal", "villa massoni",
                "solares del carmen", "talavera", "la florida", "los ceibos",
                "campina", "altos del casco", "la carona", "el amparo"]
# Si nombra una de estas y ninguna de las de arriba, queda afuera.
NO_ZARATE = ["campana", "pilar", "escobar", "cardales", "exaltacion", "capilla",
             "nordelta", "mar del plata", "entre rios", "lubo", "moreno"]

# Barrios y localidades que se reconocen en el texto o el link del aviso
# (de más largo a más corto, así "Altos del Casco" no queda como "El Casco").
BARRIOS = {
    "chacras del parana": "Chacras del Paraná", "solares del carmen": "Solares del Carmen",
    "altos del casco": "Altos del Casco", "puerto del sol": "Puerto del Sol",
    "villa massoni": "Villa Massoni", "puerto panal": "Puerto Panal",
    "smithfield": "Smithfield", "talavera": "Náutico Talavera", "el aduar": "El Aduar",
    "el casco": "El Casco", "la florida": "La Florida", "los ceibos": "Los Ceibos",
    "campina": "La Campiña", "el amparo": "El Amparo", "saavedra": "Saavedra",
    "atucha": "Atucha", "escalada": "Escalada", "lima": "Lima",
}

PAGINAS_MAX = 15
NO_DISPONIBLE = re.compile(r"\b(vendid[oa]|reservad[oa]|no disponible)\b", re.I)
# Solo para alquileres: una venta puede decir "actualmente alquilado"
YA_ALQUILADO = re.compile(r"\b(alquilad[oa]|ya alquil)", re.I)


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def es_de_zarate(texto):
    t = norm(texto)
    zarate = any(re.search(rf"\b{z}\b", t) for z in ZONAS_ZARATE)
    otra = any(re.search(rf"\b{z}\b", t) for z in NO_ZARATE)
    # "Centro (Campana)" con un título que dice "Zárate" pasa solo si dice Zárate explícito
    return zarate and (not otra or re.search(r"\bzarate\b", t) is not None)


def leer_precio(texto):
    """Devuelve (moneda, precio) del primer precio que encuentre."""
    m = re.search(r"(U\$S|US\$|USD|U\$D|\$)\s*([\d.]{3,}(?:,\d+)?)", texto)
    if not m:
        return None, None
    moneda = "ARS" if m.group(1) == "$" else "USD"
    numero = float(m.group(2).replace(".", "").replace(",", "."))
    return moneda, numero


def leer_m2(texto):
    """Prefiere m² cubiertos; si no, el primer número seguido de m2/m²."""
    t = texto.replace("²", "2")
    m = re.search(r"cubiert[oa]s?\D{0,12}([\d.]+(?:,\d+)?)\s*m2", t, re.I) or \
        re.search(r"([\d.]+(?:,\d+)?)\s*m2", t, re.I)
    if not m:
        return None
    n = m.group(1)
    if re.fullmatch(r"\d+\.\d{1,2}", n):      # "685.0" o "52.5": el punto es decimal
        v = float(n)
    else:                                       # "1.250" o "52,5"
        v = float(n.replace(".", "").replace(",", "."))
    return v if v >= 15 else None      # descarta los "0,01 m2" de relleno


def contar(texto, palabra):
    """'3 dorm.' -> 3; '2 Dormitorios' -> 2; None si no aparece."""
    m = re.search(rf"\b(\d{{1,2}})\s*(?:{palabra})", texto, re.I)
    return int(m.group(1)) if m else None


def tipo_de(texto):
    return detalles.tipo_de(texto)


# JavaScript que corre en la página: para cada link de ficha, sube hasta la
# "tarjeta" que también contiene un precio y devuelve su texto.
JS_TARJETAS = """(patron) => {
  const re = new RegExp(patron);
  const vistos = new Set(), out = [];
  const FALSAS = /placeholder|loading|blank|spinner|\\.gif|icon|logo|nodisponible|no-disponible|sin-foto|\\.svg/i;
  for (const a of document.querySelectorAll('a[href]')) {
    const href = a.href;
    if (!re.test(href) || vistos.has(href)) continue;
    // Se sube hasta la tarjeta, pero nunca a un bloque que ya tiene el link
    // de otro aviso: si no, se mezclan textos de dos propiedades
    let el = a, txt = '', previo = a;
    const otros = x => { const s = new Set();
      for (const b of x.querySelectorAll('a[href]')) if (re.test(b.href)) s.add(b.href);
      s.delete(href); return s.size; };
    for (let i = 0; i < 8 && el; i++, el = el.parentElement) {
      if (i && otros(el)) { el = previo; txt = el.innerText || ''; break; }
      txt = el.innerText || '';
      previo = el;
      if (/(U\\$S|US\\$|USD|U\\$D|\\$)\\s*[\\d.]{3,}/.test(txt) && txt.length < 1500) break;
    }
    // Foto: la primera imagen de verdad de la tarjeta (las webs cargan las
    // fotos de a poco y dejan un "data:" o un gif de relleno en src)
    let foto = null;
    for (const img of (el ? el.querySelectorAll('img') : [])) {
      const cands = [img.currentSrc, img.dataset.src, img.dataset.lazySrc, img.dataset.original,
                     (img.getAttribute('srcset') || '').split(' ')[0], img.src];
      // Íconos de superficie, logos y "foto no disponible" no son fotos
      if (img.naturalWidth && img.naturalWidth < 150) continue;
      foto = cands.find(u => u && /^https?:/.test(u) && !FALSAS.test(u)) || null;
      if (foto) break;
    }
    if (!foto && el) {
      const bg = [el, ...el.querySelectorAll('*')].map(x => getComputedStyle(x).backgroundImage)
                   .find(b => b && b.startsWith('url("http'));
      if (bg) foto = bg.slice(5, -2);
    }
    vistos.add(href);
    out.push({href, texto: txt, foto});
  }
  return out;
}"""


JS_PRIMER_LINK = """(patron) => { const re = new RegExp(patron);
  const a = [...document.querySelectorAll('a[href]')].find(x => re.test(x.href));
  return a ? a.href : ''; }"""


def _paginas(page, conf):
    """Recorre el listado y va devolviendo las tarjetas de cada página."""
    yield page.evaluate(JS_TARJETAS, conf["patron"])
    if conf["paginar"] == "scroll":
        antes = -1
        for _ in range(PAGINAS_MAX):
            n = page.evaluate(f"document.querySelectorAll('a[href]').length")
            if n == antes:
                break
            antes = n
            page.mouse.wheel(0, 20000)
            page.wait_for_timeout(2500)
            yield page.evaluate(JS_TARJETAS, conf["patron"])
    elif conf["paginar"] == "siguiente":
        for _ in range(PAGINAS_MAX):
            boton = page.locator("a:has-text('Siguiente'), button:has-text('Siguiente'), "
                                 "a[rel=next], a:has-text('»'), li.next a").first
            if not boton.count() or not boton.is_enabled():
                break
            antes = page.evaluate(JS_PRIMER_LINK, conf["patron"])
            try:
                boton.click(timeout=10000)
            except Exception:
                break
            # Webs lentas: se espera a que cambien los avisos de la página, no
            # solo a que la red quede quieta (si no, se vuelve a leer la misma)
            try:
                page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                pass
            try:
                page.wait_for_function(f"(p) => ({JS_PRIMER_LINK})(p) !== {json.dumps(antes)}",
                                       arg=conf["patron"], timeout=30000)
            except Exception:
                break       # no cambió: era la última página o la web no respondió
            page.wait_for_timeout(1500)
            yield page.evaluate(JS_TARJETAS, conf["patron"])


def leer_web(page, nombre, conf, operacion="Venta"):
    if operacion == "Alquiler":
        conf = {**conf, **conf["alquiler"]}
    props = {}
    urls = conf["url"] if isinstance(conf["url"], list) else [conf["url"]]
    for url in urls:
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(2000)
        for tarjetas in _paginas(page, conf):
            for t in tarjetas:
                m = re.search(conf["patron"], t["href"])
                if not m or t["href"] in props:
                    continue
                texto = " ".join(t["texto"].split())
                if NO_DISPONIBLE.search(texto) or not es_de_zarate(texto + " " + t["href"]):
                    continue
                if operacion == "Alquiler" and YA_ALQUILADO.search(texto):
                    continue
                moneda, precio = leer_precio(texto)
                if operacion == "Alquiler" and moneda == "ARS" and precio and precio < 20000:
                    precio = None       # "$ 700.0": precio mal cargado en la web, mejor "Consultar"
                props[t["href"]] = {
                    # Los alquileres llevan "A:" en el id: la misma web puede usar el
                    # mismo número para una venta y un alquiler
                    "id": f"{nombre}:{'A:' if operacion == 'Alquiler' else ''}{m.group(1)}",
                    "fuente": nombre, "inmobiliaria": nombre,
                    "titulo": texto[:140], "link": t["href"], "foto": t["foto"],
                    "tipo": tipo_de(texto + " " + t["href"]), "operacion": operacion,
                    "barrio": barrio_de(texto + " " + t["href"]), "direccion": direccion_de(texto),
                    "lat": None, "lng": None,
                    "m2_cubiertos": leer_m2(texto), "m2_totales": None,
                    "ambientes": contar(texto, r"amb"), "dormitorios": contar(texto, r"dorm|habitaci"),
                    "banos": contar(texto, r"baño"),
                    "moneda": moneda, "precio": precio,
                    **{k: v for k, v in detalles.extraer(texto).items()
                       if k in ("expensas", "cochera", "mascotas")},
                }
    return list(props.values())


CALLE = re.compile(r"((?:Av\.?\s+|Avenida\s+)?[A-ZÁÉÍÓÚÑ0-9][\wÁÉÍÓÚÑáéíóúñ.\s]{2,30}?)\s+(?:al\s+)?(\d{2,5})\b")


def barrio_de(texto):
    """Barrio o localidad que nombra el aviso, o None (casco urbano).
    No confunde las calles Justa Lima ni Remedios de Escalada."""
    t = norm(texto).replace("-", " ")
    for clave, nombre in BARRIOS.items():
        if re.search(rf"(?<!justa )(?<!de )\b{clave}\b", t):
            return nombre
    return None


FECHA_CALLE = re.compile(r"(?i)\b(\d{1,2} de (?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
                         r"septiembre|setiembre|octubre|noviembre|diciembre))\s+(?:al\s+)?(\d{2,5})\b")


def direccion_de(texto):
    """Primera 'Calle 1234' o 'Calle al 1200' que aparezca en la tarjeta.
    Calles con fecha ('19 de Marzo al 400', '25 de Mayo 300') van primero."""
    m = FECHA_CALLE.search(texto or "")
    if m:
        calle = m.group(1)
        return f"{calle[0]}{calle[1:].split(' de ')[0]} de {calle.split(' de ')[1].capitalize()} {m.group(2)}"
    for m in CALLE.finditer(texto):
        calle = m.group(1).strip()
        # Lo que queda pegado antes de la calle: "U$S 55.000 VENTA Conesa", "Zarate Chile"
        calle = re.sub(r"(?i)^.*\b(venta|vende|alquiler)\b\s*", "", calle)
        calle = re.sub(r"(?i)^.*\bzona norte\b\s*", "", calle)
        calle = re.sub(r"(?i)^.*\b(?:con|sin) (?:garage|garaje|cochera)\b\s*", "", calle)
        calle = re.sub(r"(?i)^(z[aá]rate|centro)\s+", "", calle).strip()
        if (len(calle) < 3 or not re.search(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]{3,}", calle)
                or re.search(r"(?i)u\$s|usd|m2|dorm|baño|amb|cochera|c[oó]digo|terminad|mostrando|buscar|terreno|cubiert|\bnaves?\b|\blotes?\b|superficie", calle)):
            continue
        return f"{calle} {m.group(2)}"
    # Sin altura: lo que la web pone después del pin, hasta la localidad
    # ("📍 Camino de la Costa Brava km 3,3 Parque Industrial Zárate (2800)")
    m = re.search(r"📍\s*(.{4,60}?)\s*(?:[,(]\s*)?(?:Centro\s*)?\(?Z[aá]rate", texto or "")
    if m and not re.search(r"(?i)u\$s|usd|\bm2\b", m.group(1)):
        return re.sub(r"(?i)\s+(en|de)$", "", m.group(1).strip(" ,.-"))
    return None


def leer_todas(solo=None):
    """Devuelve {(nombre_web, operación): [propiedades] o None si falló}.
    Venta y alquiler se leen y se guardan por separado: si falla uno, el otro
    no se toca."""
    from playwright.sync_api import sync_playwright
    resultado = {}
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        ctx = nav.new_context(locale="es-AR", user_agent=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0 Safari/537.36 RadarZarate"))
        for nombre, conf in WEBS.items():
            if solo and norm(solo) not in norm(nombre):
                continue
            for operacion in ("Venta", "Alquiler"):
                if operacion == "Alquiler" and "alquiler" not in conf:
                    continue
                page = ctx.new_page()
                try:
                    props = leer_web(page, nombre, conf, operacion)
                    resultado[(nombre, operacion)] = props or None
                    print(f"{nombre} ({operacion.lower()}): {len(props)} propiedades en Zárate")
                except Exception as e:
                    resultado[(nombre, operacion)] = None
                    print(f"{nombre} ({operacion.lower()}): no se pudo leer ({type(e).__name__}: {e})")
                finally:
                    page.close()
        nav.close()
    return resultado


if __name__ == "__main__":
    r = leer_todas(sys.argv[1] if len(sys.argv) > 1 else None)
    for (web, op), props in r.items():
        nombre = f"{web} ({op.lower()})"
        props = props or []
        cuenta = {c: sum(1 for p in props if p.get(c)) for c in ("foto", "ambientes", "dormitorios", "banos")}
        print(f"{nombre}: {len(props)} avisos | " + " | ".join(f"con {c}: {n}" for c, n in cuenta.items()))
        for p in (props or [])[:3]:
            print(" ", nombre, p["moneda"], p["precio"], p["direccion"], p["m2_cubiertos"], p["link"])
