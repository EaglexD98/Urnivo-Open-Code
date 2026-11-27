# Urnivo Open Code

**Urnivo** es un sistema abierto de **conteo electoral preliminar** hecho en Python +
Streamlit. Recibe las actas de cada Junta Receptora del Voto (JRV) que envían los
veedores desde un formulario de [KoboToolbox](https://www.kobotoolbox.org/) (o desde
un CSV en modo simulación), las valida, detecta errores y duplicados, y publica un
tablero de resultados en tiempo real con un panel de administración protegido.

> **Aviso:** el sistema genera un conteo interno/preliminar. No constituye ni
> sustituye los resultados oficiales de ningún organismo electoral.

**Autor:** EagleFl98 ([@EaglexD98](https://github.com/EaglexD98))

Todos los datos incluidos (candidaturas, partidos, recintos, juntas, veedores,
claves y actas) son **ficticios** y sirven solo como ejemplo. No se incluyen
credenciales: cada implementación debe configurar las suyas.

## Cómo funciona

```text
 Veedor en la mesa                    Servidor (Streamlit)
 ─────────────────                    ────────────────────────────────────────────
 Formulario Kobo  ──► API Kobo v2 ──► normaliza ─► valida ─► clasifica ─► métricas
 (foto del acta,      (solo lectura)      │            │          │           │
  votos, clave)                           ▼            ▼          ▼           ▼
                                     candidate_votes  reglas   VALIDADA /   Resultados
                                                      YAML     OBSERVADA /  públicos  /
                                                               RECHAZADA /  Panel /admin
                                                               DUPLICADA
```

1. **Catálogos** (`data/*.csv`): candidaturas, JRV/recintos, veedores y sus
   asignaciones. Nada está fijo en el código: sirve para 3 u 80 candidaturas/mesas.
2. **Configuración** (`config/election*.yaml`): identidad de la elección, fuente de
   datos (`csv` o `kobo`), reglas de validación y opciones del tablero.
3. **Recolección:** cada veedor llena el formulario Kobo con los votos y la foto del
   acta. Su clave de 6 caracteres identifica la mesa y se verifica en el servidor.
4. **Validación:** sumas (válidos + blancos + nulos = sufragantes), votos negativos,
   foto obligatoria, JRV desconocidas, veedor fuera de su asignación y duplicados.
5. **Resultados:** `/` muestra el avance y los resultados públicos; `/admin` (con
   usuario y contraseña) permite revisar actas, corregir cifras, resolver
   duplicados y administrar mesas, con historial y posibilidad de revertir.
6. **Proyección opcional de concejales** con el método D'Hondt.

## Armar el proyecto paso a paso

### 1. Requisitos

- Python 3.10 o posterior.
- (Producción) una cuenta en KoboToolbox y, opcionalmente, un token de GitHub para
  guardar las decisiones del panel de administración.

### 2. Instalar y probar con datos simulados

```bash
git clone https://github.com/EaglexD98/Urnivo-Open-Code.git
cd Urnivo-Open-Code
python -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run public_app.py
```

Abra `http://localhost:8501`. La configuración por defecto (`config/election.yaml`)
usa la simulación completa de `data/resultados_simulacion_completa.csv`.

### 3. Configurar credenciales (nunca en el repositorio)

Copie el ejemplo y complete sus valores:

```bash
cp .streamlit/secrets.example.toml .streamlit/secrets.toml
```

```toml
ELECTION_CONFIG = "config/election.production.yaml"
KOBO_API_TOKEN = "SU_TOKEN_DE_KOBO"

[admin]
username = "SU_USUARIO"
password = "UNA_CONTRASENA_LARGA"

[admin_storage]               # opcional: guarda decisiones del panel
repository = "SU_USUARIO/SU_REPOSITORIO"
branch = "urnivo-state"
token = "TOKEN_GITHUB_CONTENTS_READ_WRITE"
```

También puede usar variables de entorno: `KOBO_API_TOKEN`, `URNIVO_ADMIN_USERNAME`,
`URNIVO_ADMIN_PASSWORD` y `URNIVO_ADMIN_STORE_TOKEN`. `secrets.toml`, `.env` y
`apikey.txt` están en `.gitignore`.

### 4. Adaptar la elección

1. Edite `config/election.yaml` (y `election.production.yaml`): `id`, `name`,
   `province`, `canton`, `office`.
2. Reemplace los catálogos de `data/`:
   - `candidatos.csv`: candidaturas, listas, colores y fotos opcionales.
   - `juntas.csv`: JRV, recintos y electores de referencia.
   - `veedores.csv` + `asignaciones_veedores.csv`: un veedor y una clave por mesa.
     **Genere claves nuevas y aleatorias**; las incluidas son de ejemplo.
   - `concejales.csv` y `config/concejales.yaml` si usa la proyección de concejales.
3. Cambie `KEY_SALT` en `scripts/generate_kobo_xlsform.py`.

### 5. Crear el formulario en KoboToolbox

```bash
python scripts/generate_kobo_xlsform.py --config config/election.production.yaml \
  --output forms/acta_alcaldia.xlsx
```

Suba `forms/acta_alcaldia.xlsx` a Kobo (**Upload an XLSForm**), despliéguelo y copie
el **Asset UID** de la URL del proyecto en `kobo.asset_uid` de
`config/election.production.yaml`. Compruebe la conexión:

```bash
python -m src.kobo_client --test
python scripts/inspect_kobo_form.py
```

### 6. Ensayar antes del día de la elección

```bash
ELECTION_CONFIG=config/election.live_demo.yaml streamlit run app.py --server.port 8505
python scripts/run_live_simulation.py --duration-seconds 120   # en otra terminal
```

Vea también `docs/simulacro_operativo.md` y `docs/simulacro_duplicados.md`.

### 7. Desplegar

La guía [docs/despliegue_gratuito.md](docs/despliegue_gratuito.md) explica cómo
publicarlo en Streamlit Community Cloud con `public_app.py` como entrada y las
credenciales en **Secrets**.

### 8. Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Estructura

```text
app.py / public_app.py   Puntos de entrada de Streamlit (panel interno / público + /admin)
views/                   Páginas: resultados, proyección, administración
src/                     Lógica: configuración, carga, validación, métricas, Kobo, admin
config/                  Perfiles YAML (simulación, demo, simulacro, producción)
data/                    Catálogos CSV y actas simuladas de ejemplo
forms/                   XLSForm para KoboToolbox
scripts/                 Generadores de formularios y simulaciones
docs/                    Documentación técnica y operativa
tests/                   Pruebas automatizadas (pytest)
```

## Documentación técnica

## Arquitectura

```text
config/election.yaml
        +
catálogos CSV (candidatos, JRV, recolectores, asignaciones)
        +
submissions CSV / Kobo KPI v2
        ↓
normalización → candidate_votes → validación → clasificación
        ↓
métricas dinámicas + alertas operativas → Streamlit
```

- [config.py](src/config.py) es el único lector de `election.yaml` y valida la
  coherencia entre catálogos antes de procesar.
- [data_loader.py](src/data_loader.py) valida esquemas y ofrece una interfaz común
  para submissions CSV/Kobo.
- [processor.py](src/processor.py) transforma las columnas interoperables
  `votos_candidato_XX` en el diccionario interno `candidate_votes` indexado por
  `candidate_id`.
- [validators.py](src/validators.py) aplica solo las reglas habilitadas en YAML.
- [metrics.py](src/metrics.py) agrega actas contabilizables, incluidas las observadas por diferencias numéricas.
- [assignments.py](src/assignments.py) expande ámbitos `RECINTO` y `JRV`.
- [alerts.py](src/alerts.py) produce auditoría, cobertura y alertas; no envía
  mensajes ni constituye un ranking.
- [simulator.py](src/simulator.py) lee todos los catálogos y genera submissions.
- [kobo_client.py](src/kobo_client.py) encapsula HTTP GET, autenticación, errores,
  paginación y descarga privada de adjuntos.
- [kobo_mapper.py](src/kobo_mapper.py) convierte los nombres y metadatos Kobo al
  mismo esquema interno utilizado por CSV.
- [kobo_schema.py](src/kobo_schema.py) inspecciona el formulario y genera un informe
  de compatibilidad sin mostrar respuestas privadas.
- [kobo_source.py](src/kobo_source.py) compone cliente y mapper para el loader común.

El diseño detallado está en [docs/arquitectura.md](docs/arquitectura.md).
El [guion de simulacro operativo](docs/simulacro_operativo.md)
describe la preparación de Kobo, participantes y resultados esperados del ensayo.

## Ejecutar

Para publicar gratis la vista de resultados, seguir la
[guía de Streamlit Community Cloud](docs/despliegue_gratuito.md). El archivo de
entrada es `public_app.py`: resultados públicos en `/` y administración con inicio
de sesión en `/admin`. Las credenciales se configuran en Secrets, siguiendo esa guía.

Requiere Python 3.10 o posterior.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run public_app.py
```

Abrir `http://localhost:8501`. Para usar otro archivo YAML sin tocar Python:

```bash
ELECTION_CONFIG=/ruta/config/election.yaml streamlit run public_app.py
```

### Demostración en vivo de dos minutos

Para revisar el panel operativo, `app.py` exige las mismas credenciales de Secrets
que `/admin`. Para mostrar únicamente los resultados del demo se puede usar
`public_app.py` en su lugar.

La demostración progresiva está aislada del simulacro normal y de Kobo. Usa
`config/election.live_demo.yaml` y escribe exclusivamente
`data/resultados_demo_vivo.csv`. Primero se inicia su dashboard:

```bash
ELECTION_CONFIG=config/election.live_demo.yaml streamlit run app.py --server.port 8505
```

Después, en otra terminal, se inyectan todas las JRV válidas durante 120 segundos:

```bash
python3 scripts/run_live_simulation.py --duration-seconds 120
```

El dashboard comprueba el archivo cada tres segundos y se actualiza solo cuando
llega una nueva acta; no es necesario recargar el navegador. La interfaz separa
**Resultados en vivo**, que sí se actualiza, de **Recolección y control**, que
conserva estable la tabla y la JRV seleccionada. Cuando llegan submissions mientras
se revisa una JRV, la segunda pestaña muestra cuántas actas nuevas existen y ofrece
**Actualizar recolección**; solo esa acción del usuario sustituye su fotografía de
datos. Esta demostración representa el escenario “todo correcto”: todos los
recolectores están autorizados, las sumas son consistentes y las actas tienen
evidencia. Para repetirla basta con volver a ejecutar el comando; el archivo se
vacía al inicio y comienza nuevamente desde 0 JRV recibidas.

## Configurar una elección

Toda configuración parte de [config/election.yaml](config/election.yaml). Allí se
definen identidad, modo, reglas, opciones visuales y rutas a datos. Las rutas son
relativas a la raíz que contiene el directorio `config/`.

```yaml
election:
  id: ejemplo_alcaldia
  name: Conteo Preliminar - Alcaldía Ejemplo
  province: Provincia Ejemplo
  canton: Ejemplo
  office: Alcalde/Alcaldesa

validation:
  require_photo: true
  validate_totals: true
  reject_negative_votes: true
  check_collector_assignment: true
  reject_unknown_jrv: true
```

### Candidatos

Editar [data/candidatos.csv](data/candidatos.csv):

```csv
candidate_id,nombre,lista,orden,activo
C01,Candidatura A,Lista 10,1,true
C02,Candidatura B,Lista 21,2,true
```

El `orden` activo genera la columna de intercambio correspondiente:
`votos_candidato_01`, `votos_candidato_02`, etc. Al agregar cinco candidaturas hay
que agregar cinco filas al catálogo y sus columnas en la fuente de submissions. No
se modifica Python. El simulador crea esas columnas automáticamente.

### JRV y recintos

Reemplazar [data/juntas.csv](data/juntas.csv) por el catálogo
aprobado de su jurisdicción. `codigo_jrv` debe ser único; `codigo_recinto` agrupa automáticamente el
progreso. El total esperado es la cantidad de filas `activa=true`, no una constante.

### Recolectores

Editar [data/recolectores.csv](data/recolectores.csv):

```csv
collector_id,nombre,usuario,activo
V001,Veedor 1,delegado_01,true
```

Este archivo es un catálogo operativo, no un sistema de login. Kobo será responsable
de autenticar al usuario; Python solo comparará `usuario_recolector` con su ámbito.

### Asignaciones

Editar [data/asignaciones.csv](data/asignaciones.csv):

```csv
collector_id,tipo,objeto_id
V001,RECINTO,R01
V002,JRV,EJM-R01-J007-M
```

Un recolector puede acumular varias filas. `RECINTO` autoriza todas las JRV activas de
ese código y `JRV` autoriza una junta concreta. Si la comprobación está habilitada,
un usuario desconocido, inactivo o fuera de ámbito deja la submission `RECHAZADA`.
El envío se conserva para auditoría, pero la JRV continúa `PENDIENTE`.

## Validación de configuración

Antes de leer resultados, la aplicación comprueba:

- al menos una candidatura y una JRV activas;
- unicidad de `candidate_id`, orden, `codigo_jrv`, `collector_id` y usuario;
- coincidencia de provincia/cantón con el YAML;
- tipos de asignación válidos;
- que cada asignación apunte a un recolector y a una JRV/recinto existentes.

Los errores se muestran juntos y detienen el procesamiento con un mensaje claro.

## Reglas electorales

El [control de inconsistencias por JRV](docs/control_inconsistencias.md) compara
votos, firmas/huellas y electores de referencia. Una diferencia de un voto basta
para observar el acta sin excluir sus votos del conteo. `/admin` muestra una alerta con los
valores y la diferencia exacta, incluso si el total global no presenta diferencia.

```text
votos_validos = suma(candidate_votes)
total_contabilizado = votos_validos + blancos + nulos
diferencia = total_contabilizado - total_sufragantes
porcentaje_candidato = votos_candidato / votos_validos × 100
```

Blancos y nulos no integran el porcentaje por candidatura. `counted_only()` incluye
actas `VALIDADA` y `OBSERVADA` con observaciones únicamente numéricas, de JRV
existentes y activas, con cifras enteras no negativas. `incluida_en_conteo` indica
su inclusión independientemente de la revisión. Los primeros envíos y los seleccionados administrativamente pueden sumar. Los
siguientes envíos duplicados no desplazan al primero. Rechazos, pendientes,
fotografías requeridas ausentes y cifras ilegibles o inválidas requieren resolución. Los envíos rechazados tampoco cuentan como JRV recibidas ni participan en
la detección de duplicados.

## Generar un simulacro

El simulador ya no crea ni sobreescribe el catálogo maestro. Lee las rutas del YAML y
genera únicamente el archivo de submissions configurado:

```bash
python -m src.simulator \
  --config config/election.yaml \
  --pending 4 \
  --observed 3 \
  --duplicates 2 \
  --invalid-assignment 0 \
  --unknown-collector 1 \
  --unknown-jrv 0 \
  --seed 2026
```

`--observed` alterna errores de suma, fotografía y valores negativos. Las categorías
usan JRV distintas y los duplicados conservan todos sus submissions. El ejemplo deja
exactamente un envío `RECHAZADA`; su JRV permanece pendiente, por lo que se muestran
cinco pendientes totales (cuatro sin envío y una con envío rechazado).

## Recolección y alertas

El dashboard muestra por recolector: nombre, usuario, JRV recibidas/validadas/
observadas/duplicadas y último envío. La cobertura de asignaciones calcula JRV
esperadas, recibidas y pendientes desde catálogos. Las alertas identifican:

- recolectores activos sin envíos;
- JRV asignadas pendientes;
- submissions fuera de asignación;
- usuarios desconocidos.

Son datos operativos locales; no se envían a Telegram ni a servicios externos.

## Escalabilidad

No existen constantes de cantidad para candidaturas, JRV, recintos o recolectores.
Las pruebas ejecutan sin cambiar Python estas dos configuraciones:

- 3 candidatos, 30 JRV, 2 recintos y 4 recolectores;
- 8 candidatos, 80 JRV, 15 recintos y 20 recolectores.

Con 2–4 candidaturas se muestran cards individuales. Con 5 o más se priorizan tabla
y gráfico; el detalle distribuye resultados en filas de hasta cuatro cards.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Además de las reglas electorales previas, se cubren candidatos dinámicos, tamaños de
catálogo variables, asignaciones por recinto/JRV, recolectores desconocidos e
inactivos, reglas deshabilitadas, alertas y ambas configuraciones de escalabilidad.
Los tests Kobo simulan HTTP: no usan una credencial ni contactan el servicio real.

## KoboToolbox

### Configuración

El servidor Global es `https://kf.kobotoolbox.org`; para cuentas alojadas en la UE se
usa `https://eu.kobotoolbox.org`. Siempre debe ser HTTPS. Configurar en
[config/election.yaml](config/election.yaml):

```yaml
system:
  mode: PRODUCTION
  data_source: kobo

kobo:
  enabled: true
  server: "https://kf.kobotoolbox.org"
  asset_uid: "TU_ASSET_UID"
  api_token_env: "KOBO_API_TOKEN"
  local_token_file: "apikey.txt"
  timeout_seconds: 15
  collector_fallback_field: ""
  field_mapping: {}

dashboard:
  refresh_seconds: 30
```

El Asset UID aparece en la URL del proyecto Kobo. Si se deja vacío, la prueba de
conexión lista de forma segura los proyectos accesibles, su nombre y despliegue:

```bash
python -m src.kobo_client --test
```

Si hay varios proyectos, el sistema no elige ninguno automáticamente. Tras configurar
el UID, el mismo comando verifica el proyecto y cuenta submissions mediante GET.

### Seguridad de API Key

Para desarrollo local puede existir `apikey.txt` en la raíz, con únicamente el
token. Está incluido en `.gitignore`, nunca debe subirse y no se utilizará en
Streamlit Community Cloud. La prioridad es:

1. variable de entorno `KOBO_API_TOKEN` (o el nombre configurado);
2. Streamlit Secrets con esa misma clave;
3. `apikey.txt` solo como fallback local.

Ejemplo para una sesión local:

```bash
export KOBO_API_TOKEN="..."
python -m src.kobo_client --test
```

El token no se imprime, no se registra y no se transmite al navegador. En Streamlit
Cloud se configurará como Secret, no como archivo del repositorio.

### Inspeccionar y mapear el formulario

Con un Asset UID configurado:

```bash
python scripts/inspect_kobo_form.py
```

La herramienta imprime solamente `field name | type | label` y compara el formulario
con los campos electorales esperados. No muestra submissions. Si los nombres internos
de Kobo difieren, se declaran explícitamente sin cambiar Python:

```yaml
kobo:
  field_mapping:
    codigo_jrv: "identificacion/codigo_de_junta"
    foto_acta: "evidencia/fotografia"
    votos_candidato_01: "resultados/lista_10"
```

Los campos de candidatos esperados se derivan de `candidatos.csv`; funcionan igual
con 3 u 8 candidatos. El mapper prioriza `_submitted_by` y luego `_username` para
`usuario_recolector`. Solo si ninguno existe usa `collector_fallback_field`, si fue
configurado; nunca inventa un usuario. Para auditoría conserva `_id`, `_uuid`,
`_root_uuid`, `_formhub_uuid` y `_submission_time` cuando Kobo los entrega.

`foto_acta` se asocia con `_attachments`. La imagen se solicita desde el backend con
el header autenticado y se entrega a `st.image`; no se genera una URL pública ni se
expone el token.

Cuando se exige fotografía, Kobo debe aportar un adjunto coincidente, no eliminado
y con una URL HTTPS de descarga. Un nombre de archivo sin ese adjunto deja el acta
`OBSERVADA` y fuera del conteo. La disponibilidad se comprueba en los metadatos;
la imagen se descarga únicamente al revisarla, por lo que un fallo posterior de
descarga se muestra al abrir el acta.

### Cambiar entre CSV y Kobo

Simulación:

```yaml
system:
  mode: SIMULATION
  data_source: csv
kobo:
  enabled: false
```

Producción usa `mode: PRODUCTION`, `data_source: kobo` y `enabled: true`. Si Kobo
falla, la app puede conservar en esa sesión la última sincronización real obtenida;
nunca sustituye el error por `resultados_simulados.csv`. El botón **Actualizar
ahora** fuerza una nueva consulta y el refresco normal respeta
`dashboard.refresh_seconds`.

Ambas vistas, pública e interna, disponen de temporizador Kobo, incluso si falla
la primera conexión. Las cachés tienen tamaño limitado y se invalidan cuando cambia
el contenido del YAML o de cualquiera de los cuatro catálogos. Una sincronización
anterior solo se reutiliza si pertenece a la misma configuración y catálogos;
nunca se muestran sus resultados bajo autorizaciones nuevas sin reprocesarlos.

### Contrato interno

El CSV conserva columnas `votos_candidato_01...NN`. Kobo devuelve JSON crudo y
`KoboMapper` lo convierte a esas mismas columnas; después `processor.py` forma
`candidate_votes = {candidate_id: votos}`. Validadores, estados, asignaciones,
métricas y dashboard no saben de qué fuente llegó la submission.

## Actas, mesas y duplicados

Vea [Administración](docs/administracion.md) para conectar el almacenamiento persistente,
corregir identificación, observaciones, votos de candidatos, blancos, nulos y
sufragantes desde **Actas y alertas**. **Mesas y recintos** administra el catálogo
de mesas. **Resolver duplicados** separa pendientes y resueltas, permite elegir
una sola versión por mesa y conserva las demás descartadas. El aviso superior
cuenta las mesas pendientes y sus versiones. Los cambios se pueden revertir y
respaldar sin modificar las respuestas originales de Kobo.
La configuración de almacenamiento se añade en Secrets; no se deben publicar tokens.
El formulario de ejemplo (`forms/acta_alcaldia.xlsx`) genera el código de reporte
automáticamente, exige foto y cifras enteras no negativas y no solicita ausentes ni
electores. Ver [forms/README.md](forms/README.md).
La página pública mantiene la simulación hasta activar la fuente real.

## Barras de resultados, fotos y colores

La vista pública muestra una fila por candidatura activa, ordenada por votos y por
el orden del catálogo en empates. Cada barra usa la escala común 0–100 % de votos
válidos, con avatar circular, porcentaje y votos al extremo de la barra.

Para añadir fotos, coloque `C01.jpg`, `C02.png`, etc. en `assets/candidates/`. Puede
cambiar los colores y asociar otros nombres de archivo con las columnas `color` y
`foto` de `data/candidatos.csv`. Vea [Fotos de candidaturas](assets/candidates/README.md).

Para regenerar esta simulación completa y sus actas ficticias:

```bash
.venv/bin/python scripts/generate_complete_simulation.py --ranking C03 C02 C01
```

## Proyección de concejales

**Alcaldes** sigue como pestaña principal. **Concejales** es otra
pestaña del mismo dashboard, con tarjetas solo para referencias con puestos y
el detalle de cálculos desplegable. Usa las candidaturas y los votos
ya contabilizados para estimar un reparto D’Hondt bajo la suposición de que las
listas de concejales reciben los mismos votos que sus candidaturas a alcalde.
No es un resultado basado en actas de concejales. La fuente y confirmación de los
puestos se registran en `config/concejales.yaml`; no se deducen del número de listas.
Vea [datos, cálculo y limitaciones](docs/proyeccion_concejales.md).

## Licencia

Distribuido bajo la licencia MIT. Ver [LICENSE](LICENSE).
