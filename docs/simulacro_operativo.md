# Preparación del simulacro operativo

Revisión: 9 de noviembre de 2026. El motor y el editor están comprobados con
224 pruebas y un recorrido en Chromium local. El ensayo con personas y dispositivos
reales sigue pendiente; no se confunde con una demostración de CSV.

## Preparación y verificación

1. **Aislar el ensayo.** Usar una fuente Kobo destinada a pruebas y un
   `election.id` propio, por ejemplo `ejemplo_simulacro_001`. Así no se reutilizan
   decisiones ni correcciones de otras elecciones. No borrar respuestas reales
   para reiniciar una prueba. El formulario configurado actualmente está vacío,
   pero no se ha cambiado su destino ni clonado durante esta revisión.
2. **Identificarlo en pantalla.** Añadir una indicación visible de SIMULACRO para
   la fuente Kobo. Actualmente SIMULATION exige CSV y PRODUCTION activa Kobo;
   la vista pública no usa `election.name` para mostrar un aviso de prueba. Cambiar
   solo el nombre de la elección no basta. Este ajuste está pendiente.
3. **Capturar ausentes: implementado.** El XLSForm y el formulario Kobo desplegado
   incluyen `ausentes` como entero obligatorio no negativo. Se copia del acta y
   se comprueba en el panel junto con sufragantes y electores. Queda comprobar
   su recepción desde la cuenta y el móvil del participante. Las advertencias
   numéricas no impiden recibir el acta; no se deducen ausentes silenciosamente.
4. **Autorizar participantes.** Elegir cuentas Kobo de ensayo, darles permiso de
   envío y registrarlas en recolectores y asignaciones. Para cubrir ambos recintos,
   preparar al menos una cuenta por recinto. Comprobar con una cuenta no propietaria.
   Los dos nombres del catálogo actual son provisionales, no participantes verificados.
5. **Comprobar Streamlit.** Abrir la URL desplegada y `/admin`, verificar el perfil
   activo y el almacenamiento remoto desde la aplicación. No basta con tener los
   secretos configurados en el ordenador de desarrollo. No compartir tokens en el chat.

Antes de guardar cambios de formulario o de catálogos, conservar una copia del
estado anterior y comprobar que las 25 opciones JRV y los nueve campos de votos
mantienen su correspondencia. Las listas definitivas y el padrón oficial no son
requisitos para este ensayo ficticio; las cifras provisionales deben identificarse.

## Primer ensayo reducido

Participan un administrador y una cuenta de veedor del recinto R01. Se usan fotos
de actas ficticias rotuladas como prueba. Las cuatro JRV de R01 elegidas aquí tienen
350 electores de referencia en el catálogo actual.

En las seis respuestas, los candidatos 02–09 tienen cero votos. Los blancos son 2
y los nulos 1. El acta de cada fila debe mostrar las cifras descritas; el motivo de
la corrección debe indicar qué se comprobó en esa fotografía.

| Caso | JRV | Candidato 01 | Sufragantes | Ausentes | Resultado esperado al llegar |
| --- | --- | ---: | ---: | ---: | --- |
| 1. Correcta | EJM-R01-J001-M | 100 | 103 | 247 | Validada y 103 votos en conteo |
| 2. Votos frente a firmas | EJM-R01-J001-F | 100 | 102 | 248 | Observada; 103 votos en conteo y diferencia +1 |
| 3. Supera electores | EJM-R01-J002-M | 348 | 351 | 0 | Observada; 351 votos, exceso y participación descuadrada |
| 4. Ausentes incorrectos | EJM-R01-J002-F | 100 | 103 | 246 | Observada; 103 votos y participación descuadrada |
| 5. Segundo envío de caso 1 | EJM-R01-J001-M | 101 | 104 | 246 | Duplicada; no añade votos |
| 6. Recinto sin asignación | EJM-R02-J007-M | 100 | 103 | 247 | Rechazada por autorización; no añade votos ni cambia la JRV recibida |

El campo ausentes ya está publicado. Para el guion, abra la versión actual del
formulario; una copia descargada antes de esa actualización debe renovarse.

## Correcciones y comprobaciones

1. Antes de corregir, deben existir seis respuestas fuente, cuatro JRV recibidas
   autorizadas y **660 votos contabilizados**: 103 + 103 + 351 + 103.
2. Caso 2: corregir sufragantes a 103 y ausentes a 247. Se retira su alerta y
   los votos siguen en 660.
3. Caso 3: la fotografía de prueba debe indicar un padrón de 355; corregir los
   electores a 355 y ausentes a 4. Desaparecen sus excesos y la participación cuadra.
   Los votos siguen en 660 y el padrón efectivo pasa de 8.517 a 8.522.
4. Caso 4: corregir ausentes a 247. Se retira la diferencia restante sin cambiar votos.
5. Caso 5: elegir el segundo envío del caso 1 como válido. Sustituye 103 por 104:
   el total pasa a **661**, nunca a 764. Debe desaparecer el conflicto conocido.
6. Revertir esa elección: vuelve el primer envío y el total baja a **660**.
   El conflicto de duplicados vuelve a quedar pendiente hasta resolverlo de nuevo.
7. Descargar el respaldo y comprobar originales, correcciones, decisiones, motivos
   y totales. Cerrar sesión, volver a entrar y verificar persistencia.
8. Repetir una recepción desde un móvil con conectividad interrumpida. Comprobar
   que la captura se conserva, el envío llega al recuperar conexión, su código
   coincide y la foto puede verse desde la administración.

## Criterio para ampliar a las 25 JRV

- Las seis respuestas se ven en Kobo y se clasifican como se indica arriba.
- Los resultados públicos y el panel administrativo muestran los mismos totales.
- Las alertas resueltas desaparecen y las pendientes se mantienen.
- La foto es accesible y cada corrección tiene administrador, hora y motivo.
- El almacenamiento persiste después de cerrar la sesión y volver a entrar.
- Se conocen los tiempos de recepción y actualización observados, sin confundir
  el intervalo de consulta de 30 segundos con una garantía de latencia.
- Hay una persona responsable de resolver incidencias y otra de comprobar el conteo.

El segundo ensayo incorpora las 25 JRV y más dispositivos, verifica llegadas
simultáneas, duplicados tardíos, desconexiones y cierre con respaldo. Las
notificaciones actuales están dentro del panel; no se ha implementado mensajería externa.
