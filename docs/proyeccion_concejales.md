# Proyección independiente de concejales

El dashboard público `/` tiene dos pestañas: **Alcaldes**, abierta por defecto,
y **Concejales**. La segunda muestra el reparto D’Hondt en tarjetas
con los nombres cargados, colores, fotografía y cantidad de puestos. Solo se
muestran referencias con al menos un puesto. Las referencias sin puestos siguen
participando en el cálculo y permanecen visibles en sus tablas de detalle.
La ruta anterior `/proyeccion` se conserva para enlaces existentes.
No se añaden formularios ni se cambian los votos recibidos de alcalde.

## Datos y suposición

Se usan las candidaturas activas y los votos agregados por `candidate_results`,
respetando actas incluidas, correcciones administrativas y selección de un único
envío por mesa. Blancos y nulos no participan. Actualmente hay nueve candidaturas,
con organizaciones y números de lista tomados del listado de Radio Colosal
(cotejo CNE pendiente). Cada candidatura representa una referencia independiente.

La proyección supone que cada lista de concejales recibe los mismos votos que su
candidatura a alcalde. No utiliza actas de concejales ni adjudica nombres de
concejales: ese catálogo no está cargado. En simulación se identifica que los votos
utilizados son ficticios. En producción el reparto sigue siendo una estimación.

## Número de puestos y fuente

`config/concejales.yaml` separa el número de puestos del número de candidaturas.
Se registran cinco puestos urbanos, documentados por el CNE Provincia Ejemplo en su
informe de 2019, página 6 del informe (página 11 del PDF): Ejemplo, 5 urbanos,
0 rurales. Fuente:
https://example.org/fuente-oficial-de-puestos.pdf

La página municipal también enumera cinco concejales:
https://example.org/concejales

No se ha verificado la resolución de puestos de la elección actual. La bandera
`current_election_confirmed: false` mantiene esa limitación visible. La referencia
histórica no se presenta como una resolución vigente de 2027. Nueve candidaturas
no equivalen a nueve puestos.

## Cálculo

Cada referencia se divide entre 1, 2, 3… hasta el número de puestos. Los cocientes
se comparan como fracciones exactas. Los dos decimales son solo de presentación.
Si un empate exacto afecta al último puesto, se muestran los puestos garantizados
y los que quedan pendientes. No se desempata por orden de catálogo ni por nombre.
Sin votos no se atribuyen puestos. Los votos cero no reciben puestos.

La tabla de cocientes y su orden se consulta en «Ver cálculo D’Hondt y cocientes».
El ejemplo A=4300, B=2400, C=1000 y D=817 produce A=3 y B=2 al repartir cinco
puestos; con las nueve candidaturas del CSV incluido, la proyección sigue sus
votos configurados y no sustituye esos nombres por listas ficticias A–D.

El dashboard no muestra enlaces a administración. `/admin` conserva su inicio
de sesión y sus controles de autorización; conocer la ruta no sustituye las credenciales.
