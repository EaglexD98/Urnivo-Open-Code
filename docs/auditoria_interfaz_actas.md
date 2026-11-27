# Auditoría de Actas y alertas — 11 de noviembre de 2026

Se revisaron la sección Actas y alertas, su acceso desde Recolección y control,
el resumen superior y las herramientas de duplicados, historial y respaldos.

| Hallazgo | Cambio aplicado |
| --- | --- |
| «Mostrar todas las actas» parecía una acción, pero era un filtro | Selector explícito «Con alertas / Todas las actas», con cantidades y mensaje cuando no hay resultados |
| El selector decía «Acta a corregir» incluso al consultar un acta correcta | «Seleccionar acta», seguido de un bloque con junta, acta, recepción e inclusión en conteo |
| Los identificadores largos dificultaban elegir una mesa | Opciones con junta, acta y orden del envío |
| Dos comprobaciones de votos podían mostrar cifras distintas sin explicar el motivo | Una sola comparación que indica si muestra valores guardados o cambios sin guardar |
| El detalle repetía votos, métricas, estado, alertas y observaciones ya disponibles | La consulta de fotografía muestra solo la evidencia, con un único interruptor |
| La misma diferencia aparecía como aviso técnico y explicación legible | Se evita repetir el aviso numérico; otros errores se muestran por separado |
| El botón Guardar invitaba a guardar sin haber cambiado nada | Se habilita cuando hay cambios o una corrección desactualizada que revalidar |
| La tabla global de diferencias ocupaba espacio antes de cualquier pestaña | Resumen plegado, manteniendo el aviso general |
| Una suma global consistente parecía validar cada mesa | Se aclara que diferencias opuestas pueden compensarse y que deben revisarse por acta |
| «Revise el pipeline» exponía lenguaje de implementación | Mensaje que indica revisar las actas con alertas |

## Controles conservados y motivo

- **Editar acta completa:** reúne la edición de identificación, votos y
  observaciones. La comparación permanece visible en el mismo bloque.
- **Acceso desde Recolección y control:** es un atajo al mismo editor, no otra
  lógica de corrección. Permite actuar sobre una alerta sin buscarla de nuevo.
- **Resolver duplicados:** decide qué envío representa a una junta. Editar
  cifras no debe elegir silenciosamente un envío distinto.
- **Revisión previa de selección y reversión:** permite consultar su efecto
  antes de sustituir un envío contado o deshacer una decisión.
- **Historial y respaldos:** el historial permite consultar/revertir acciones;
  el respaldo descarga originales y decisiones. Sus funciones son distintas.
- **Catálogo de juntas:** se conserva para gestionar las juntas y recintos.
  En los perfiles actuales, electores y ausentes no intervienen en el conteo
  ni se editan desde el acta.

## Alcance y límites

La auditoría no cambia las reglas de inclusión de actas, las autorizaciones,
los datos recibidos ni el formulario ya desplegado en Kobo. La fotografía y
la junta siguen identificando el envío original. Los cambios se verifican con
pruebas de interfaz, guardado, reversión y recorrido en navegador aislado.
