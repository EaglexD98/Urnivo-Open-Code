# Fotos y colores de las candidaturas

La asociación se hace por `candidate_id`, sin usar el nombre de la persona ni su
posición en los resultados.

- Coloque la fotografía aquí con el ID del catálogo: `C01.jpg`, `C02.png`, etc.
- Se admiten `.jpg`, `.jpeg`, `.png` y `.webp` (extensiones en minúsculas).
- También puede indicar otro nombre en la columna opcional `foto` de
  `data/candidatos.csv`, relativo a esta carpeta, por ejemplo `candidatura_a.png`.
- Se recomienda una foto cuadrada de 256 × 256 píxeles. El límite de lectura es
  2 MiB y 4096 píxeles por lado. El recorte circular se aplica solo en la vista.
- Si falta la foto o no puede leerse, se muestra `default-avatar.svg`, una silueta
  genérica de persona. No hace falta crear fotos ficticias.
- La columna opcional `color` del catálogo admite `#RRGGBB`. Si queda vacía se usa
  un color calculado desde el orden del catálogo, estable ante cambios de votos.

Las imágenes de esta carpeta se muestran en la página pública. No coloque aquí
credenciales, actas ni documentación privada. Los cambios de fotos se incluyen en
la revisión que consulta la actualización automática del dashboard.

El gráfico usa el mismo ancho de referencia 0–100 % para todas las candidaturas.
No aumenta artificialmente una barra con pocos o cero votos. El avatar se sitúa
al final del tramo coloreado y el porcentaje aparece inmediatamente después;
el espacio para ambos se reserva también cuando una candidatura alcanza el 100 %.
Las cifras se actualizan con los resultados de Streamlit, sin animaciones de votos
simulados ni interpolaciones que cambien los valores reales.
