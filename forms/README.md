# XLSForm para KoboToolbox

El archivo `acta_alcaldia.xlsx` captura una sola acta/JRV por submission.
Es un formulario para un conteo interno/preliminar y no constituye ni sustituye los
resultados oficiales del Consejo Nacional Electoral del Ecuador.

El libro incluido se genera desde los catálogos de ejemplo (`data/candidatos.csv`,
`data/juntas.csv`, `data/veedores.csv` y `data/asignaciones_veedores.csv`): nueve
candidaturas ficticias y 25 JRV en dos recintos. No pide ausentes ni electores y
genera un código de reporte automático por envío.

Para adaptarlo a su elección, edite los catálogos y vuelva a generarlo:

```bash
python scripts/generate_kobo_xlsform.py --config config/election.production.yaml \
  --output forms/acta_alcaldia.xlsx
```

Las claves de veedor de `data/veedores.csv` son de ejemplo: **genere claves nuevas**
antes de usar el formulario y cambie `KEY_SALT` en `scripts/generate_kobo_xlsform.py`.

## Importar y desplegar

1. Ingresar a KoboToolbox en el servidor correspondiente.
2. Crear un proyecto nuevo mediante **Upload an XLSForm**.
3. Seleccionar `forms/acta_alcaldia.xlsx`.
4. Revisar el formulario en vista previa, especialmente selección de JRV, cálculos y
   captura de imagen. No se pide ausentes ni electores.
5. Elegir **Deploy** desde la interfaz web.
6. Copiar el Asset UID del proyecto y configurarlo en `config/election.yaml`.

La aplicación de conteo no modifica ni despliega formularios automáticamente. Las
actualizaciones del formulario se realizan como mantenimiento autorizado desde Kobo
o su API, conservando una copia de la versión anterior. Para reemplazar el formulario
existente, use la opción de reemplazo y vuelva a desplegarlo; crear otro proyecto
genera un Asset UID distinto.

## Actualizar candidatos o JRV

- Candidatos: editar `data/candidatos.csv`. Solo las filas `activo=true` generan una
  pregunta de votos, siguiendo `orden`.
- JRV: editar `data/juntas.csv`. Solo las filas `activa=true` aparecen como
  opciones de `codigo_jrv`.

Después de cualquier cambio, regenerar sin modificar Python:

```bash
python scripts/generate_kobo_xlsform.py
```

El comando valida el libro después de escribirlo y conserva siempre el `form_id`
`acta_alcaldia`.

## Nombres internos que no deben cambiar

El pipeline requiere:

- `codigo_jrv`
- `numero_acta`
- `numero_control`
- `votos_candidato_01`, `votos_candidato_02`, … según candidatos activos
- `votos_blancos`
- `votos_nulos`
- `total_sufragantes`
- `ausentes` solo puede aparecer en respuestas históricas; la captura nueva lo omite
- `foto_acta`
- `observacion_delegado`

`total_contabilizado` y `diferencia_acta` son cálculos del formulario. Los campos
`start_time`, `end_time`, `device_id` y `form_username` son metadata automática. El
pipeline prioriza `_submitted_by` de Kobo; `form_username` no sustituye la identidad
autenticada del servidor.

## Probar un submission

1. Abrir el formulario desplegado con una cuenta autorizada.
2. Seleccionar una mesa del catálogo y copiar los votos y el total de sufragantes del acta.
3. Confirmar que el resumen muestre diferencia cero para una suma consistente.
4. Adjuntar una fotografía legible y enviar.
5. Ejecutar `python -m src.kobo_client --test` y luego
   `python scripts/inspect_kobo_form.py` con el Asset UID configurado.
6. Cambiar a `PRODUCTION + kobo` únicamente después de validar el schema y la
   identidad `_submitted_by` devuelta por Kobo.

La advertencia por diferencia no bloquea el envío deliberadamente: una acta
inconsistente debe poder llegar al pipeline y quedar `OBSERVADA`. Los valores
negativos y los campos obligatorios vacíos sí se bloquean en el formulario.

No se solicitan ausentes ni electores. La comprobación compara únicamente los
votos de candidatos más blancos y nulos con el total de sufragantes del acta.
El código de reporte se genera una sola vez por envío; el veedor no lo escribe.
Los duplicados se identifican por la misma mesa, no por repetir ese código.
Para reenviar una corrección se inicia un nuevo envío en el mismo formulario y
se selecciona la misma mesa. Administración elige qué versión aporta al conteo.

Número de acta, número de control y observaciones son opcionales. La foto y todos
los valores de votos y sufragantes son obligatorios; se admite cero y se rechazan
negativos. Una diferencia pide revisar la transcripción, pero permite enviar si
el propio documento contiene la inconsistencia.

Tras una actualización publicada, vuelva a abrir o actualizar el formulario web.
En KoboCollect, descargue la versión nueva antes del ensayo. La auditoría y el
respaldo privado del formulario anterior están separados de los datos simulados.
