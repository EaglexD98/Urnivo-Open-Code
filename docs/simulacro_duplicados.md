# Simulacro: digitación incorrecta y reenvío correcto

El perfil de simulacro local recibe 28 envíos correspondientes a 25 mesas,
uno cada 25 segundos. Tres mesas tienen un primer envío mal digitado y un
segundo envío cotejado con la foto. Las 22 mesas restantes llegan correctamente.
No se cambia Kobo ni se resuelven decisiones automáticamente.

Primera mesa: **EJM-R01-J001-M**.

1. El envío **SIM-DUP-001-V1** tiene 393 votos y 293 sufragantes. Los votos de
   Candidatura A fueron digitados como 147 en lugar de 47. La foto conserva 47.
   Debe aparecer una diferencia de +100, sin duplicado todavía.
2. 25 segundos después llega **SIM-DUP-002-V2**, con 293 votos y 293
   sufragantes. Se detecta el duplicado y se conserva el primer envío en conteo
   con su alerta hasta que el administrador resuelva.
3. En **Gestión administrativa → Resolver duplicados**, seleccionar la mesa,
   comparar sus versiones y fotografías y elegir el envío **2**,
   **SIM-DUP-002-V2**, en **Envío que debe representar a esta JRV**.
4. Escribir el motivo, por ejemplo «Primer envío mal digitado; segundo cotejado
   con la fotografía». Pulsar **Revisar resolución** y **Guardar resolución
   revisada**.
5. La primera versión queda **DESCARTADA**, la segunda **VALIDADA**. Solo se
   cuentan 293 votos de esta mesa. Ambas versiones y la decisión se conservan.

Cuando aparece el aviso de nuevos envíos, pulsar **Actualizar actas y alertas**.
La edición no cambia mientras el administrador la está revisando.

El plan completo con orden, mesa y diferencia está en
`data/plan_duplicados_vivo.csv`. Tras resolver los tres duplicados deben quedar
25 mesas contabilizadas, 25 envíos validados, tres descartados y 7.276 votos en
total. No se suman versiones de una misma mesa.
