# Arquitectura data-driven

## Límites

Una única aplicación Streamlit presenta un conteo interno/preliminar. Los módulos de
dominio no conocen Ejemplo, códigos de recintos, usuarios concretos ni cantidades.
La autenticación propia de recolectores y Telegram quedan fuera
de esta fase. Kobo es una fuente read-only; nunca recibe escrituras desde la app.

## Responsabilidades

| Capa | Entrada | Salida |
|---|---|---|
| Configuración | Un YAML | `AppConfig` inmutable |
| Catálogos | Cuatro CSV | DataFrames normalizados |
| Fuente | CSV o Kobo KPI v2 | Submission con columnas comunes |
| Borde Kobo | JSON API v2 + catálogos | Campos comunes + metadata de adjunto |
| Procesador | Catálogos + submissions | `candidate_votes`, derivados y estados |
| Validadores | Registro + `ValidationSettings` | Lista de motivos |
| Métricas | Pipeline clasificado | Resultados y progreso |
| Alertas | Asignaciones + pipeline | Eventos operativos tabulares |
| UI | Todas las salidas anteriores | Dashboard Streamlit |

Solo `src/config.py` interpreta YAML. Los demás módulos reciben dataclasses o
DataFrames, lo que evita configuración global y ramas `if MODE` dispersas.

## Modelo dinámico de votos

El borde CSV conserva una columna por orden electoral porque es práctico para Kobo y
hojas de cálculo. `data_loader.py` deriva esas columnas desde las candidaturas
activas. Inmediatamente después, `processor.py` forma:

```python
candidate_votes = {"C01": 120, "C02": 98, "C03": 31}
```

Validación y agregación iteran este mapa. Ninguna de ellas referencia C01, C02 ni una
cantidad máxima. El catálogo de candidatos aporta etiqueta, lista y orden visual.

## Autorización operativa

`assignments.py` expande cada fila a un conjunto de códigos JRV activos:

- `RECINTO,R01`: todas las JRV cuyo `codigo_recinto` sea R01.
- `JRV,<codigo>`: la JRV específica.

Los ámbitos de un recolector se unen. Cuando la regla está activa, el validador
resuelve `usuario_recolector → collector_id → conjunto permitido`. Esto no autentica
usuarios: únicamente comprueba la asignación declarada. Los errores posibles son
“Recolector desconocido”, “Recolector inactivo” y “Recolector no autorizado para esta
JRV”.

## Estados y frontera de seguridad

`RECIBIDA` es transitorio. Los errores de identidad, autorización, catálogo o JRV
inactiva producen `RECHAZADA`. Esos envíos se aíslan antes de agrupar por código: no
cuentan como recibidos, no participan en duplicados y la JRV permanece `PENDIENTE`.

Entre los envíos autorizados, el primero o el seleccionado administrativamente
conserva su estado `VALIDADA` u `OBSERVADA` y su inclusión en el conteo. Los siguientes
quedan `DUPLICADA` hasta la revisión, o `DESCARTADA` tras ella. Un conflicto de
duplicados es independiente del estado de revisión del envío seleccionado.

`metrics.counted_only()` exige simultáneamente:

```text
incluida_en_conteo AND estado IN (VALIDADA, OBSERVADA) AND en_catalogo AND jrv_activa
```

Las observaciones exclusivamente numéricas se contabilizan con advertencia; las cifras
deben ser enteras no negativas. El estado de revisión se conserva para auditoría.
Toda suma electoral atraviesa esa función. Con autorización habilitada, un envío
rechazado tampoco puede convertir en duplicado un envío autorizado posterior para la
misma JRV.

## Configuración coherente

La carga tiene dos niveles:

1. Cada loader valida columnas, tipos, vacíos y claves duplicadas de su CSV.
2. `validate_configuration()` cruza elecciones, candidatos, JRV, recolectores y
   asignaciones y devuelve todos los problemas en un único error.

La app ejecuta ambos niveles antes de leer submissions. Así un cambio incompleto de
catálogo no produce cifras parciales.

## Métricas operativas

La actividad por recolector describe quién envió cada submission. La cobertura de
asignación responde otra pregunta: cuántas JRV de su ámbito ya tienen algún envío,
independientemente de quién lo hizo. Las alertas combinan ambas perspectivas para
encontrar ausencia de envíos, pendientes, usuarios desconocidos y reportes fuera de
ámbito.

## Escalabilidad prevista

Todos los agrupamientos provienen de los catálogos. El costo principal es lineal en
submissions y asignaciones expandidas. Para el alcance cantonal —incluidas decenas de
candidatos, cientos de JRV y decenas de recolectores— pandas y caché de Streamlit son
suficientes. Una base de datos o microservicio no aporta valor en esta fase.

## Fuente sustituible y Kobo

`system.data_source` selecciona el borde, no el dominio:

```text
CSV ───────────────┐
                   ├─> esquema interno ─> processor ─> validators/metrics/UI
KoboClient → Mapper┘
```

`KoboClient` solo ejecuta GET contra KPI v2. Usa `requests.Session`, timeout en cada
petición y sigue `next` hasta `null`. Las URLs de paginación y adjuntos deben conservar
HTTPS y el mismo origen para que una credencial no pueda desviarse a otro host. Los
errores HTTP se convierten en excepciones seguras, sin cuerpo de respuesta ni header
Authorization.

`KoboMapper` resuelve nombres exactos o nombres agrupados con sufijo único. La relación
de candidato a pregunta sale de `campo_votos`, derivado del orden activo en
`candidatos.csv`; los overrides viven en `kobo.field_mapping`. Los metadatos del
servidor tienen prioridad para usuario y fecha/hora. La metadata del adjunto permanece
en el registro para que el backend pueda descargar la imagen autenticada.

`KoboSchemaReport` compara `content.survey` con el modelo esperado e informa campos
faltantes, inesperados, tipos incompatibles y cantidad de preguntas de candidatos. No
modifica el formulario.

## Separación de modos y caché

`SIMULATION + csv` y `PRODUCTION + kobo` son combinaciones explícitas validadas al
inicio. En producción no existe fallback a CSV. Streamlit agrupa consultas con una
ventana configurable (`dashboard.refresh_seconds`) y permite actualización manual.
Si una actualización falla, solo puede reutilizar la última respuesta Kobo real de la
misma sesión; si no existe, detiene el dashboard.

La descarga de fotos tiene una caché moderada independiente y ocurre server-side. El
navegador recibe bytes de imagen, nunca el token Kobo.

## Actualización administrativa

La gestión actual se documenta en [Administración](administracion.md). Sustituye la
política inicial de excluir todos los duplicados: el primer envío conserva el conteo
y los siguientes esperan resolución. Se añade almacenamiento persistente privado
con control de versiones, independiente del despliegue del código.
