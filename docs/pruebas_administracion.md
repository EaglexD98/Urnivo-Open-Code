# Escenarios comprobados de administración

Las pruebas usan elecciones y almacenamiento temporales. No cambian las actas
reales de Kobo ni las decisiones de producción. La conexión HTTP de almacenamiento
tiene pruebas simuladas; esto no certifica la disponibilidad del servicio en vivo.

## Fallo, corrección y resultado

`test_fault_correction_lifecycle` comprueba para cada caso el estado inicial,
la corrección, el total exacto de votos, la desaparición de alertas, el registro de
la resolución y la persistencia al volver a leer el almacenamiento. También verifica
que el envío original se conserve.

| Fallo inicial | Corrección comprobada | Resultado esperado |
| --- | --- | --- |
| Candidato vacío o con texto | Introducir el entero de la foto | El acta puede contar y queda validada |
| Candidato negativo o decimal | Corregir la cifra | Cuenta una sola vez con los votos corregidos |
| Blancos con texto o nulos negativos | Corregir blancos o nulos | Se recalculan válidos, blancos, nulos y total |
| Sufragantes vacíos | Completar firmas/huellas | Se vuelve a comprobar la suma de votos |
| Votos distintos de las firmas por un voto | Corregir sufragantes según el acta | Se retira la alerta sin modificar votos innecesariamente |
| Votos y sufragantes superan los electores | Corregir electores y ausentes | Se actualiza el padrón de esa JRV y desaparece el exceso |
| Sufragantes superan el padrón | Corregir sufragantes y ausentes | Desaparecen las diferencias que quedaron resueltas |
| Sufragantes + ausentes no coincide con electores | Corregir ausentes | La participación cuadra; ausentes no se suman a los votos |
| Ausentes con texto | Completar una cifra válida | Se retira el bloqueo numérico |

## Casos combinados y controles

- **Corrección parcial:** aumentar electores resuelve el exceso, pero conserva
  la alerta de votos frente a firmas si sigue existiendo. Otra corrección puede
  resolver la diferencia restante.
- **Duplicados:** editar el segundo envío no lo elige. Elegirlo sustituye al
  anterior; nunca suma ambos. Corregir el elegido conserva la elección. Un tercer
  envío abre otro conflicto y mantiene una sola acta en conteo.
- **Cambio posterior en la fuente:** suspende la corrección y el conteo del
  reporte hasta volver a revisarlo y guardarlo explícitamente.
- **Reversión:** restaura votos, electores y decisión relacionada; rechaza
  sobrescribir cambios posteriores incompatibles.
- **Autorización o evidencia:** editar cifras no habilita un envío rechazado
  ni permite contabilizarlo sin la fotografía requerida.
- **Error al guardar:** no muestra éxito, no publica la corrección y conserva
  los campos para reintentar. Las revisiones concurrentes se rechazan sin
  sobrescribir el guardado de otro administrador.
- **Interfaz:** se prueba el guardado desde Actas y alertas, la apertura desde
  Recolección y control, la recarga de valores corregidos y la reversión.

La regla vigente distingue cifras inválidas de diferencias entre cifras válidas:
los campos ilegibles, vacíos, negativos o decimales impiden contar ese envío.
Las diferencias numéricas entre valores válidos mantienen el acta observada y sus
votos siguen contando con advertencia. Solo una respuesta de cada JRV puede contar.

## Reproducción

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/simulate_admin_workflow.py
```

## Revisión adicional de errores

Las regresiones también comprueban estos fallos y sus correcciones:

- Una reversión antigua se rechaza si hubo ediciones posteriores del mismo campo,
  incluso cuando las cifras acabaron volviendo a su valor anterior. Una corrección
  posterior de dirección no impide revertir cifras independientes del acta.
- Los números que el navegador no puede representar exactamente se rechazan y el
  editor permite corregirlos sin bloquear la pantalla ni contabilizarlos.
- Si Kobo falla después de guardar, la última fuente recibida se reprocesa con
  las correcciones actuales. Se conserva el aviso de desconexión y la fecha real
  de sincronización. Cambiar configuración o permisos invalida esa reutilización.
- Si otro administrador guarda durante la carga, la pantalla reinicia la lectura
  para mantener el padrón y los resultados bajo una misma revisión.
- Un timeout posterior a la aceptación de un guardado no afirma que nada se guardó:
  pide consultar el historial y fuerza la siguiente lectura del almacenamiento.
- La recarga de código no invalida cachés por diferencias de serialización de Python;
  sigue detectando cambios reales, incluidos constantes y argumentos predeterminados.
- Los avisos de guardado y de diferencias tienen posiciones estables: al aparecer
  o desaparecer no reinician las pestañas ni ocultan el control que se está usando.

## Comprobación en navegador

Se comprobó con Chromium, contra un servidor local y datos temporales: inicio de
sesión, apertura del editor desde una alerta, guardado en el diálogo, edición de
votos, selección de un duplicado y reversión de esa elección. El recorrido conserva
el original y verifica los cuatro eventos administrativos guardados.

Para repetirlo con los catálogos ficticios incluidos:

```bash
.venv/bin/pip install playwright
.venv/bin/python scripts/check_admin_browser.py --browser-executable /snap/bin/chromium
# Alternativa sin Chromium del sistema:
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/check_admin_browser.py
```

El script fuerza CSV/SIMULATION, genera credenciales temporales, usa un puerto
local libre y elimina su fuente y almacenamiento al terminar. Playwright es una
herramienta opcional para desarrollo; no se añade al despliegue de producción.

La batería de escenarios está en `tests/test_admin_workflow.py` y las diferencias
de un voto y la participación están en `tests/test_numeric_incidents.py`. No se
afirma cobertura de todas las combinaciones posibles ni una comprobación manual
del despliegue vivo de Streamlit; el ensayo en Chromium utiliza el servidor local.
