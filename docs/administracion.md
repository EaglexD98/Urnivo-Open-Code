# Administración de actas, duplicados y padrón

En `/admin`, abra **Gestión administrativa**. Las herramientas no modifican las
respuestas originales de Kobo. Se guardan las correcciones de actas, el padrón efectivo, las decisiones y su
historial en un archivo privado compartido y versionado.

## Flujo administrativo acordado

La operación debe centrarse en dos tareas sencillas:

- Recibir avisos de actas duplicadas, comparar los envíos y decidir cuál es válida
  y cuáles se descartan.
- Recibir avisos de inconsistencias en las cifras y abrir el acta para corregir
  todos sus valores: electores, votos de cada candidato, blancos, nulos,
  ausentes y totales, conservando el motivo y el historial de la corrección.

La primera pestaña de Gestión administrativa es **Actas y alertas**. **Padrón y
juntas** queda para mantener el catálogo; corregir los votos se hace en el acta.

## Corregir un acta

1. En **Recolección y control → Alertas de actas**, seleccione el reporte y pulse
   **Corregir acta seleccionada**. También puede abrirlo en **Gestión administrativa
   → Actas y alertas**. La vista muestra primero las actas con alertas; active
   **Mostrar todas las actas** para buscar una que no tenga observaciones.
2. Compare la fotografía y corrija los votos de cada candidato, blancos, nulos,
   sufragantes (firmas/huellas), ausentes y electores de la junta.
3. Escriba el motivo en esa misma sección y pulse **Guardar acta**. No existe un
   botón de revisión previo. Los números deben ser enteros no negativos y los
   electores mayores que cero. Si falla el guardado, las cifras no se publican.

El total de votos se calcula como candidatos + blancos + nulos. Los ausentes no
son votos: se comprueba que sufragantes + ausentes coincida con los electores.
Si un envío antiguo no contiene ausentes, se sugiere la diferencia entre electores
y sufragantes; compruebe esa sugerencia con el acta antes de guardar. La columna
opcional `ausentes` también puede recibirse desde CSV o mediante `kobo.field_mapping`.
El formulario Kobo actual ya la solicita como entero obligatorio no negativo; las
versiones anteriores siguen siendo legibles sin inventar un valor.

Las diferencias numéricas se muestran mientras se edita y se recalculan al guardar.
Si se conservan cifras que no cuadran, el acta permanece observada y sus diferencias
siguen notificándose. No se ocultan alertas por haber pulsado Guardar.

La corrección se aplica a un reporte concreto; no elige automáticamente un duplicado.
Solo el envío seleccionado para esa junta puede aportar votos. Si corrige los electores,
el padrón de esa JRV se actualiza en la misma operación y afecta la validación de todos
sus envíos. Las restricciones de autorización y evidencia siguen vigentes.

Se conservan el envío original, las cifras anteriores y nuevas, administrador, hora,
motivo y alertas resueltas. El historial permite revertir la corrección si no hubo
cambios posteriores incompatibles. El respaldo incluye originales y valores efectivos.
Si el original cambia en Kobo o CSV después de una corrección, la corrección se suspende
y ese reporte deja de contar hasta que el administrador vuelva a corregirlo y guardarlo.

## Conectar el almacenamiento en Streamlit

La rama `urnivo-state` de `TU_USUARIO/TU_REPOSITORIO` ya contiene `admin-state.json`.
Es independiente de `master`: guardar una decisión no despliega otra versión del código.

1. Cree un token personal de GitHub de acceso granular. Seleccione únicamente
   `UrnivoOpenCode` y permiso **Contents: Read and write**. Conserve acceso a esa
   rama y revise su fecha de caducidad antes de la jornada.
2. En Streamlit, abra **Manage app → Settings → Secrets**.
3. Conserve las credenciales actuales y añada al final:

```toml
[admin_storage]
repository = "TU_USUARIO/TU_REPOSITORIO"
branch = "urnivo-state"
token = "PEGAR_TOKEN_PRIVADO_AQUI"
```

El token permanece en el servidor. No se imprime ni se incluye en descargas.
No se solicitan contraseñas o tokens a los visitantes. Sin esta conexión las
herramientas se muestran, pero los botones de guardar están desactivados.

Cada guardado utiliza el SHA anterior del archivo: si otra sesión guardó primero,
la segunda debe actualizar y revisar de nuevo. No se reintenta sobrescribiendo a ciegas.
Una falla de almacenamiento no se comunica como un guardado exitoso.

Para pruebas locales puede definir `URNIVO_ADMIN_STORE_PATH=/tmp/urnivo-state.json`.
Este modo utiliza archivo atómico y bloqueo; no debe usarse como almacenamiento
persistente de Community Cloud. Los archivos locales de Streamlit no están garantizados
entre reinicios: https://docs.streamlit.io/develop/concepts/configuration/serving-static-files

## Mesas y recintos

Esta sección administra el listado de mesas que esperamos recibir. Muestra mesas
activas, mesas de hombres y mesas de mujeres; la tabla permite consultar su código,
número, recinto, dirección y condición activa. Sirve para identificar reportes,
calcular mesas pendientes y aplicar las asignaciones de recolectores. Los votos se
corrigen en **Actas y alertas**.

En los perfiles actuales, con `check_reference_register: false`, no se muestran
las cifras de electores ni los controles para modificarlas. Las referencias
anteriores permanecen almacenadas. La tabla permite editar las mesas existentes;
para retirar una mesa, desactívela. Las mesas con actas recibidas conservan su
identificación.

Edite una celda y pulse Enter. Escriba el **Motivo del cambio** y pulse **Guardar
cambios**. Hasta guardar, el resumen conserva los datos anteriores. Los cambios
quedan en el historial y se pueden revertir. **Descartar cambios pendientes**
restaura la tabla guardada y elimina el motivo de esa edición.

Solo en configuraciones que activen expresamente la referencia de electores se
habilitan su edición, el ajuste de varias mesas y la incorporación de nuevas filas
con esa referencia. Las asignaciones y la identidad de las mesas con envíos siguen
protegidas.

## Duplicados

1. El primer envío autorizado conserva el conteo. Las advertencias numéricas no lo excluyen.
2. Los siguientes envíos de esa JRV se marcan `DUPLICADA` y no suman votos.
3. En **Resolver duplicados**, compare foto, valores, código, orden y recepción.
4. Seleccione el envío correcto, indique el motivo y revise el impacto.
5. Guarde la resolución. Los restantes envíos conocidos quedan `DESCARTADA`.
6. Si llega otro envío, se abre un conflicto nuevo y se mantiene la selección vigente.

Una JRV puede estar validada u observada y tener simultáneamente un conflicto de
duplicados: son dimensiones diferentes. El resumen de conflictos no debe sumarse a
los estados como si fueran categorías excluyentes. El control resalta en rojo las
observaciones y los conflictos pendientes. Solo una respuesta por JRV puede aportar votos.

Si los valores del envío seleccionado cambian directamente en Kobo, su huella deja
de coincidir con la revisión guardada. Se abre una revisión y se suspende esa selección
hasta volver a aprobarla; no se aceptan silenciosamente valores distintos a los revisados.
Los rechazos por autorización, las cifras inválidas y la evidencia requerida ausente
conservan las restricciones previas. Ninguna selección permite saltarlas.

## Historial, reversiones y respaldo

El historial conserva identificador de evento, usuario administrador, hora, motivo,
valores anteriores/posteriores y alertas resueltas por el cambio. Una reversión crea
un evento adicional. Se rechaza una reversión que sobrescribiría cambios posteriores
sobre el mismo elemento.

La pestaña de respaldos permite descargar el padrón CSV y un JSON de padrón efectivo,
envíos originales y procesados, totales, correcciones y decisiones. Son descargas privadas del administrador.
Las alertas resueltas permanecen en el historial; si reaparecen se indica su estado actual.

Las sesiones abiertas comprueban los cambios administrativos cada 30 segundos. El
administrador que guarda ve la nueva versión inmediatamente. La lectura remota se
comparte mediante una caché de cinco segundos. No se mezclan un padrón nuevo con
resultados calculados bajo una revisión anterior; una revisión concurrente exige recargar.

## Código del reporte en Kobo

Formulario nuevo, activo y sin respuestas de prueba:
(enlace del formulario Kobo)

Asset: ``. El anterior `` conserva sus
respuestas. `config/election.production.yaml` apunta al formulario nuevo; la página
pública sigue en `SIMULATION` hasta conectar la recepción real.

El XLSForm genera `codigo_reporte` con `once(concat('URN-', uuid()))` y lo muestra
al final. El veedor puede guardar una captura **antes de enviar**; el código no es
una confirmación de recepción. Debe comprobar además que Kobo confirme el envío.
Un formulario nuevo genera otro código. Para corregir una respuesta, cree otro envío
y resuelva su conflicto en Urnivo; no copie un formulario ya completado.

Urnivo conserva un identificador interno separado del código visible. Para registros
antiguos sin código genera uno estable a partir de su origen e identificador; ese código
retroactivo no se entrega automáticamente al veedor. Se ordena por hora de recepción
del servidor, con ID numérico para desempatar. Los CSV usan su fecha/hora y el orden
del archivo en empates. Las horas se muestran en Ecuador (UTC−5), no como hora local UTC.

Cambiar el número de electores no requiere modificar el formulario. Agregar JRV o
cambiar su identificación sí exige actualizar las opciones del formulario de recepción;
no se redepliega automáticamente Kobo desde una edición del padrón.

## Verificación reproducible

Vea la [matriz de fallos, correcciones y resultados esperados](pruebas_administracion.md)
para el detalle de la cobertura y sus límites.

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/simulate_admin_workflow.py
# Opcional, usando la conexión remota y una elección temporal independiente:
.venv/bin/python scripts/simulate_admin_workflow.py --remote
```

El simulador crea 25 respuestas ficticias en una carpeta temporal. Comprueba 8.517
sufragios iniciales, exceso que cuenta con advertencia, corrección del padrón,
duplicados, selección sustitutiva, tercer envío, reversiones, concurrencia y persistencia.
Retira únicamente su ámbito de prueba al terminar. No escribe actas en la fuente pública.
La prueba remota deja versiones de prueba en el historial privado de GitHub, pero el
estado vigente vuelve a quedar libre de esa elección temporal.

## Revisión y edición del acta

La revisión muestra primero la suma de votos (candidaturas + blancos + nulos),
el total de sufragantes copiado de firmas/huellas y la diferencia exacta.
Una diferencia pide comparar con la fotografía; no determina por sí sola qué
campo está equivocado.

El apartado **Editar acta completa** reúne número de acta, número de control,
observaciones, sufragantes, votos de cada candidatura, blancos y nulos. Dentro
hay un apartado de padrón de referencia y ausentes. Ausentes se puede dejar
vacío y no se deduce automáticamente. La junta y la fotografía original
identifican el envío recibido. Guardar exige motivo, conserva la fuente original,
recalcula resultados y registra los cambios para su reversión.

Esta edición administrativa no cambia los campos obligatorios del formulario Kobo.

### Revisión de alcaldía sin padrón confirmado

Los perfiles principal, producción y simulacro de errores usan
`validation.check_reference_register: false`. En esos perfiles no se muestran
los campos electores/ausentes en el editor del acta y no intervienen en la
validación ni en la inclusión de votos. Las referencias anteriores se conservan
almacenadas. La comprobación es únicamente suma de votos (candidatos + blancos +
nulos) frente al total de sufragantes reportado. Los controles de autorización,
foto, duplicados y cifras enteras no negativas siguen vigentes.

Por ejemplo, 299 votos frente a 307 sufragantes producen una diferencia de −8.
Hay ocho personas reportadas más que votos sumados; se debe cotejar el documento
para determinar si hubo un error de transcripción o si el acta ya contiene esa
diferencia. Cambiar el padrón no resuelve esta comparación.

Este ajuste del panel no modifica el formulario que ya está desplegado en Kobo.

### Contador y cola de duplicados

Debajo del aviso numérico aparece el número de **mesas con duplicados pendientes**,
las versiones recibidas para esas mesas y los envíos adicionales. Cuatro mesas
con varias versiones son cuatro casos pendientes; una mesa con cuatro versiones
es un solo caso, con tres envíos adicionales.

**Resolver duplicados** abre por defecto la cola **Pendientes**. Cada mesa muestra
todas sus versiones. Al elegir una y guardar la resolución, las demás versiones
conocidas quedan descartadas, el contador baja y esa mesa pasa a **Resueltas**.
Las otras mesas permanecen pendientes y conservan sus decisiones. El motivo se
vacía para documentar la siguiente resolución.

Si llega una nueva versión de una mesa resuelta, vuelve a Pendientes. Se conserva
la versión que ya estaba elegida hasta revisar el nuevo envío; no se suma dos veces.
