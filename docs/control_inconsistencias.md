# Control de inconsistencias por JRV

El control se ejecuta al procesar cada envío con `validation.validate_totals: true`.
No utiliza un margen de tolerancia: una diferencia de una unidad genera incidencia.

1. Suma de votos de las nueve candidaturas más blancos y nulos frente a sufragantes
   reportados (firmas/huellas). Se informa la diferencia con signo, también cuando
   faltan votos respecto de las firmas.
2. Total de votos contabilizados frente a electores de referencia de esa JRV.
3. Sufragantes reportados frente a electores de referencia de esa JRV.
4. Sufragantes más ausentes frente a electores, cuando se reporta ausentes. El
   formulario Kobo actual captura esa cifra como entero obligatorio no negativo.
   Las respuestas históricas sin ausentes omiten únicamente esta comprobación.

Una JRV de 350 electores con 351 votos y 351 sufragantes produce dos incidencias de
exceso, aunque la suma del acta coincida con sus firmas. Las juntas con 314 o 153
electores usan su propio límite, no un máximo uniforme de 350.

El acta queda `OBSERVADA` y sus votos reportados SÍ se suman a los resultados.
El estado de revisión y `incluida_en_conteo` son independientes. No se corrigen ni
recortan los votos al límite del padrón. Cifras inválidas o fotos requeridas ausentes
siguen pendientes de resolución antes de sumar. El primer envío o el seleccionado conserva el conteo si llegan duplicados; los
siguientes no suman hasta resolverlos. Un problema de autorización sigue excluyendo
el envío. Las actas descartadas permanecen en el historial. Sus
incidencias numéricas permanecen disponibles para revisión.

`/admin` muestra la alerta por encima de las pestañas, con número de acta, JRV, inclusión en el conteo, envío, valor
reportado, referencia, diferencia, motivo y estado. Las alertas operativas incluyen
estas incidencias. La pestaña **Alertas de actas** reúne los números de acta y
control, JRV, motivos, inclusión y recolector. En **Control de JRV**, las filas
`OBSERVADA` aparecen en rojo y conservan la selección para abrir el detalle. Otros problemas de validación también muestran un aviso de
revisión. Una suma global con diferencia cero no elimina errores de juntas distintas.

El envío original se conserva. La aplicación no corrige cifras ni elige duplicados
automáticamente. El administrador puede corregir el acta con motivo e historial en
**Actas y alertas → Guardar acta**, o elegir el envío válido en **Resolver duplicados**.
Los resultados y las alertas se recalculan después de guardar. La causa debe
revisarse con la fotografía, firmas/huellas y padrón, incluyendo posibles registros
adicionales. El límite es una referencia de control interno, no una determinación
automática de la causa de la diferencia.

La junta 13 de mujeres conserva su advertencia de padrón provisional: un exceso
frente a 153 se marca como tal y exige verificar también esa cifra. Los catálogos
de demostración sin electores permiten comprobar sumas, pero no inventan un límite.

Los controles corren cuando se carga o sincroniza la fuente. Al conectar Kobo,
la aplicación consulta según `dashboard.refresh_seconds` (actualmente 30 segundos);
no hay envío de mensajes externos. La configuración y los resultados almacenados
se invalidan también cuando cambia la implementación de las reglas.
