# Radar Inmobiliario Zárate

Página gratis para compradores: mapa de propiedades en venta en Zárate,
bajas de precio y oportunidades. Los datos salen de la **API oficial de
MercadoLibre** y cada propiedad lleva a su publicación original.

Todo corre gratis en GitHub: una vez por día consulta MercadoLibre, guarda
los precios, detecta bajas y actualiza la página. No hace falta tener una
computadora prendida.

---

## Cómo ponerlo en marcha (una sola vez, ~20 minutos)

### 1. Subir el proyecto a GitHub
1. Creá una cuenta en https://github.com (gratis).
2. Botón **New repository** → nombre `radar-zarate` → **Public** → *Create*.
3. *uploading an existing file* → arrastrá **todo el contenido** de esta carpeta
   (incluida la carpeta `.github`) → *Commit changes*.
   > Si la carpeta `.github` no se sube (algunos sistemas ocultan las carpetas que
   > empiezan con punto), creá los dos archivos a mano con *Add file → Create new
   > file*, escribiendo como nombre `.github/workflows/radar.yml` y
   > `.github/workflows/conectar.yml`, y pegando su contenido.

### 2. Activar la página
*Settings → Pages → Source:* **GitHub Actions**.
Tu página va a quedar en `https://radarprop.github.io/radar-zarate/`.

### 3. Crear la app en MercadoLibre
1. Entrá a https://developers.mercadolibre.com.ar con tu cuenta de MercadoLibre.
2. *Mis aplicaciones → Crear aplicación*.
3. **Redirect URI:** `https://radarprop.github.io/radar-zarate/`
4. Permisos: lectura y **offline_access** (para que el radar pueda renovar el acceso solo).
5. Guardá el **Client ID** y el **Client Secret**.
6. Leé los términos de uso de la API y confirmá que permiten este uso.

### 4. Cargar los secretos en GitHub
*Settings → Secrets and variables → Actions → New repository secret*. Creá tres:

| Nombre | Valor |
|---|---|
| `ML_CLIENT_ID` | el Client ID |
| `ML_CLIENT_SECRET` | el Client Secret |
| `ML_REDIRECT_URI` | `https://radarprop.github.io/radar-zarate/` |

### 5. Conectar con MercadoLibre
1. Abrí este link (reemplazá `TU_CLIENT_ID` por tu Client ID):
   `https://auth.mercadolibre.com.ar/authorization?response_type=code&client_id=TU_CLIENT_ID&redirect_uri=https://radarprop.github.io/radar-zarate/`
2. Aceptá. Te lleva a tu página con `?code=...` en la dirección. **Copiá esa dirección completa.**
   El código vence en pocos minutos, así que seguí rápido.
3. En GitHub: *Actions → Conectar con MercadoLibre (una sola vez) → Run workflow* → pegá la dirección → *Run*.

### 6. Primera actualización
*Actions → Radar diario → Run workflow*. En un par de minutos la página muestra las propiedades.
Desde ahí se actualiza sola todos los días a las 7:17.

---

## Cómo funciona
- `recolectar.py`: consulta MercadoLibre (si está conectado) y las webs de
  inmobiliarias, guarda cada precio en `data/radar.db` y marca las propiedades
  que ya no están publicadas, fuente por fuente.
- `webs.py`: lee con un navegador sin pantalla las ventas de Mattig, Iriarte,
  Cadema, Mangiantini, Maya, Yacoub y Bartolomé De la Fuente (solo Zárate).
  Para sumar otra web, agregala en `WEBS`. Se prueba con `python webs.py Mattig`.
- `importar.py`: carga una sola vez `data/importados.json`, el relevamiento previo
  de Zonaprop, Argenprop y MercadoLibre.
- **Avisos repetidos:** si dos avisos tienen la misma calle, la misma centena de
  altura, el mismo tipo y un precio a menos de 3%, se muestran como uno solo con
  un link a cada publicación. Los avisos sin calle se unen si tienen el mismo
  tipo, precio a menos de 1%, m² a menos de 3% y la misma inmobiliaria o barrio.
- `geocodificar.py`: a los avisos sin coordenadas les busca la calle y altura, o
  el barrio, en OpenStreetMap (una consulta por segundo, solo resultados dentro
  del partido de Zárate) y guarda lo encontrado en `data/ubicaciones.json`. Ese
  archivo se puede corregir a mano. En el mapa salen como "ubicación aproximada".
- `verificar.py`: todos los días abre el link de cada aviso activo. Si dice que
  terminó (finalizado, vendido, reservado, no disponible) o da 404, se saca del
  mapa. Si la web bloquea la visita, se vuelve a probar al día siguiente.
  `python verificar.py --informe` muestra qué sacaría sin guardar nada.
- Una propiedad que ninguna fuente vuelve a ver en 7 días (por ejemplo, una sin
  link) deja de mostrarse (`DIAS_VIGENCIA` en `config.py`).
- `analizar.py`: calcula USD/m² **cubiertos** (los terrenos, por m² totales),
  compara cada propiedad con la mediana de propiedades del mismo tipo en el
  mismo barrio, o si hay pocas, en la misma zona: ciudad, Lima y Escalada, o
  barrios cerrados y chacras. Una casa con más de 600 m² cubiertos se toma como
  dato dudoso y no se compara (`MAX_M2_CUBIERTOS`). Saca ambientes, dormitorios
  y baños del texto del aviso o de su link. Escribe `web/data.json`.
- `web/index.html`: el mapa y la lista.
- `config.py`: ciudad y criterios de oportunidad. Para otra ciudad, cambiá `CIUDAD`.

**Qué es una oportunidad** (se ajusta en `config.py`):
- precio por m² **15% o más por debajo** de la mediana de propiedades parecidas, o
- bajó de precio **2 o más veces**, sumando **5% o más**.

## Límites a tener en cuenta
- Son precios **publicados**, no de cierre.
- Las bajas se cuentan **desde que el radar empezó a seguir cada propiedad**.
  El historial se arma con los días.
- Los precios en pesos se muestran pero no entran en las comparaciones de m².
- La búsqueda de la API deja leer hasta 1.000 publicaciones por consulta; si la
  ciudad tiene más, el script avisa en el registro de la corrida.

## Si algo falla
Mirá el registro en *Actions → Radar diario → la última corrida*.
- **"Falta conectar con MercadoLibre"** o error de token: repetí el paso 5.
- **"No encontré la ciudad"**: el registro lista los nombres que usa
  MercadoLibre; copiá el correcto en `CIUDAD` dentro de `config.py`.
- **Error 403**: revisá los permisos de la app en MercadoLibre.
