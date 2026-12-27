"""Configuración del Radar Inmobiliario.

Cambiá estos valores para otra ciudad o para ajustar qué cuenta como oportunidad.
"""

# --- Dónde buscar -----------------------------------------------------------
SITE_ID = "MLA"                    # MercadoLibre Argentina
CATEGORIA_INMUEBLES = "MLA1459"    # Categoría "Inmuebles"
PROVINCIA = "Buenos Aires Interior"  # Así llama MercadoLibre a la provincia sin GBA/CABA
CIUDAD = "Zárate"

# --- Qué publicaciones entran -----------------------------------------------
SOLO_VENTA = True                  # Ignora alquileres
MONEDA_ANALISIS = "USD"            # Las estadísticas de m² de ventas se hacen en dólares
MONEDA_ALQUILER = "ARS"            # ...y las de alquileres en pesos por mes

# --- Cuándo algo es una "oportunidad" ---------------------------------------
# Precio por m² al menos este % por debajo de la mediana de propiedades parecidas
PORC_DEBAJO_MEDIANA = 15
# O bien: bajó de precio al menos esta cantidad de veces...
MIN_BAJAS = 2
# ...y en total bajó al menos este %
MIN_BAJA_TOTAL_PORC = 5
# Mínimo de propiedades comparables para calcular una mediana por barrio;
# si hay menos, se compara contra toda la ciudad.
MIN_COMPARABLES_BARRIO = 5

# Casas o deptos con más m² cubiertos que esto se toman como dato dudoso
# (suele ser el terreno cargado como cubierto) y no se comparan por m²
MAX_M2_CUBIERTOS = 600
# Más barato que esto por debajo de la mediana casi siempre es un dato mal
# cargado (m² o precio): no se marca como oportunidad, se avisa "revisar datos"
MAX_PORC_DEBAJO_CREIBLE = 70

# --- Vigencia y duplicados ----------------------------------------------------
# Una propiedad que ninguna fuente volvió a ver (ni su link se pudo revisar)
# en estos días deja de mostrarse
DIAS_VIGENCIA = 7
# Dos avisos de la misma calle y centena, mismo tipo y precio a menos de este %
# de diferencia se toman como la misma propiedad (publicada en varios lados)
PORC_PRECIO_DUPLICADO = 3

# --- Archivos ---------------------------------------------------------------
BASE_DE_DATOS = "data/radar.db"
SALIDA_WEB = "web/data.json"
MIN_PORC_LECTURA = 60              # si una web trae menos de este % de lo que mostraba, no se retira nada ese día
