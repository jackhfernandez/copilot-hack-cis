# Nuevas predicciones

Puntúa datos nuevos con el modelo ya entrenado. No reentrena.

## Pasos

1. Elegir la fecha de corte (la aplicación muestra el rango válido).
2. Descargar la plantilla o el ejemplo, o usar el Excel oficial de cuotas y pagos.
3. Cargar archivos (o llenar el formulario de un contrato) y calcular.
4. Revisar la vista previa: puntuados, en mora, sin información suficiente y avisos.
5. Exportar, o confirmar «Actualizar cartera». «Volver a la original» deshace la vista.

## Formatos

Cuotas: `id_contrato, numero_cuota, fecha_vencimiento, fecha_primer_pago, fecha_completada, refinanciada`.

GPS diario: `id_contrato, fecha, estado, km, horas_activas, km_nocturno, excesos, maniobras_bruscas`. `estado` es `reportado` o `sin señal`; un día sin señal no lleva valores.

Fechas `aaaa-mm-dd` o `dd/mm/aaaa`. Hasta 8 MB y 100 000 filas por archivo.

## Reglas

- Mismo código de variables que en el entrenamiento (`build_features`); una prueba comprueba que se reproducen los puntajes.
- Solo cuenta lo anterior al corte; lo posterior se ignora con aviso.
- Sin probabilidad si hay menos de 2 cuotas vencidas, si faltan cuotas recientes o si el modelo usa GPS y no se entregó. No se rellenan historiales.
- Un contrato ya en 7+ días se marca en mora: no puede ser un atraso nuevo.
- Con menos de 30 vehículos no se calcula la comparación con la flota; con menos de 20 contratos prevenibles la alerta usa el umbral de la cartera de entrenamiento.
- Un corte anterior al entrenamiento se permite con aviso: no sirve para medir aciertos.
- Los lotes se guardan en `salidas\lotes\` y nunca modifican el CSV de la competencia.

## Cambios de reglas del reto

`backend/config/politica.json`: umbral y horizonte (`reglas`), definiciones GPS (`gps`), columnas oficiales (`tablas_oficiales`), tratamiento de mora (`entrega.mora_vigente`), denominador (`evaluacion.denominador`) y textos de gestión (`acciones`). Después de cambiarlo: `.\entrenar.ps1`.
