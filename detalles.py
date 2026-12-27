"""Lee datos sueltos del texto de un aviso: tipo, m², expensas, cochera,
mascotas, ambientes, dormitorios y baños.

Se usa con el texto de la tarjeta del listado (webs.py), con la página de
la ficha (verificar.py) y con el título y la descripción ya guardados
(analizar.py). Si un dato no aparece, queda en None: nunca se inventa.
"""
import re
import unicodedata


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


TIPOS = (("departamento", "Departamento"), ("depto", "Departamento"), ("monoambiente", "Departamento"),
         ("ph", "PH"), ("p\\.h\\.", "PH"), ("duplex", "Casa"), ("casa", "Casa"), ("chalet", "Casa"),
         ("terreno", "Terreno"), ("lote", "Terreno"), ("quinta", "Quinta"), ("campo", "Campo"),
         ("local", "Local"), ("oficina", "Oficina"), ("galpon", "Galpón"), ("deposito", "Galpón"),
         ("nave", "Galpón"), ("cochera", "Cochera"))


def tipo_de(texto):
    """El tipo que se nombra primero en el texto. Así "Local comercial ...
    Terreno 330 m2" es un local, y "CASAS ... Interna P.H." es una casa."""
    t = norm(texto)
    mejor = None
    for clave, nombre in TIPOS:
        fin = r"(?:s|es)?\b" if clave[-1].isalpha() else ""
        m = re.search(rf"\b{clave}{fin}", t)
        if m and (mejor is None or m.start() < mejor[0]):
            mejor = (m.start(), nombre)
    return mejor[1] if mejor else None


def _numero(s):
    s = s.strip()
    if re.fullmatch(r"\d+\.\d{1,2}", s):        # "685.0": el punto es decimal
        return float(s)
    return float(s.replace(".", "").replace(",", "."))


# Donde una ficha empieza a mostrar otras propiedades: lo que sigue no es de este aviso
OTRAS = re.compile(r"(?i)puede interesarte|propiedades similares|tambi[eé]n te puede|"
                   r"otras propiedades|avisos similares|similares|te podr[ií]a interesar|"
                   r"propiedades relacionadas|[uú]ltimas propiedades")


def solo_del_aviso(texto):
    m = OTRAS.search(texto or "")
    return texto[:m.start()] if m else (texto or "")


def extraer(texto):
    """Datos que el texto dice con claridad. Devuelve solo los que encontró."""
    t = norm(texto).replace("²", "2")
    d = {}
    m = (re.search(r"(?:sup(?:erficie)?\.?\s*cubierta|cubiert[oa]s?)\s*:?\s*([\d.,]+)\s*m", t)
         or re.search(r"([\d.,]+)\s*m2?\s*(?:cubiert|cub\b)", t))
    if m:
        v = _numero(m.group(1))
        if 15 <= v <= 50000:
            d["m2_cubiertos"] = v
    m = (re.search(r"(?:sup(?:erficie)?\.?\s*total|terreno)\s*:?\s*([\d.,]+)\s*m", t)
         or re.search(r"([\d.,]+)\s*m2?\s*(?:totales|de terreno)", t))
    if m:
        v = _numero(m.group(1))
        if 15 <= v <= 1000000:
            d["m2_totales"] = v
    m = re.search(r"expensas\s*(?:mensuales)?\s*:?\s*(?:de\s*)?\$\s*([\d.]{3,})", t)
    if m:
        v = _numero(m.group(1))
        if v >= 1000:
            d["expensas"] = v
    elif re.search(r"sin expensas|no (?:paga|tiene) expensas", t):
        d["expensas"] = 0
    if re.search(r"\bsin (?:garage|garaje|cochera)", t):
        d["cochera"] = 0
    else:
        m = re.search(r"\b(\d{1,2})\s*cocheras?\b|cocheras?\s*:\s*(\d{1,2})\b", t)
        if m:
            d["cochera"] = int(m.group(1) or m.group(2))
        elif re.search(r"\bcon (?:garage|garaje|cochera)|\bgarage\b|\bgaraje\b|\bcochera\b", t):
            d["cochera"] = 1
    if re.search(r"no (?:se )?aceptan? mascotas|sin mascotas|mascotas\s*:\s*no|no apto mascotas", t):
        d["mascotas"] = 0
    elif re.search(r"aceptan? mascotas|apto mascotas|mascotas\s*:\s*s[ií]|pet ?friendly|"
                   r"se permiten mascotas|permite mascotas", t):
        d["mascotas"] = 1
    for campo, palabra in (("ambientes", r"ambientes?"), ("dormitorios", r"dormitorios?"),
                           ("banos", r"banos?")):
        m = re.search(rf"\b{palabra}\s*:\s*(\d{{1,2}})\b", t)
        if m and 0 < int(m.group(1)) < 20:
            d[campo] = int(m.group(1))
    return d
