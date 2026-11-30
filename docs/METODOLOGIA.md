# Metodología

Las cifras reales no se versionan: se generan en `MILLENNIUM_DATA_DIR\salidas\metrics.json` y se ven en la vista **Rendimiento**.

## Objetivo y etiqueta (provisional)

- Positivo: contrato con menos de 7 días de atraso en el corte que llega a 7+ en el estado semanal de +7 o +14 días.
- Sin `estados_semanales` oficiales, el estado se reconstruye desde la planilla: antigüedad de la cuota vencida más antigua que seguía impaga. Todo queda marcado como **derivado**.
- Los contratos ya en 7+ días no pueden ser un atraso *nuevo*. En la entrega reciben probabilidad 0 (`entrega.mora_vigente = "sin_nuevo_atraso"`). Con `"estado"` reciben la frecuencia histórica de permanecer en 7+. Cada entrenamiento guarda la otra variante en `salidas\reportes\variante_mora.csv`. **Debe confirmarlo Millennium.**

## Corte temporal

- Variables: cuotas, pagos y GPS con fecha estrictamente anterior al corte.
- Entrenamiento: solo cortes cuyo horizonte de 14 días ya concluyó en el corte evaluado.
- Refinanciaciones: la planilla marca el estado al 1 de noviembre. En un corte anterior la cuota solo se excluye si la cuota siguiente ya se había pagado.
- No se usan `N° de pagos` ni el comentario de fraccionamiento, porque reflejan el estado final.
- Limitación: la planilla trae la fecha de vencimiento **vigente**; una reprogramación posterior a un corte no se puede detectar.

## Variables

- Pagos: atraso vigente, cuotas abiertas, tasas y promedios de atraso, tendencia, racha, calendario (días desde el último vencimiento), últimas tres cuotas, pagos adelantados y parciales.
- GPS (agregados diarios): cobertura, huecos, kilómetros, horas activas, días con movimiento, cambios a 7/14/28 días, comparación con el historial propio y con la mediana de la flota, conducción nocturna, excesos y maniobras bruscas por 100 km.
- Un día sin reportes es faltante, no cero. No se usa `ignition` ni coordenadas.

## Validación y selección

- Cortes semanales; los cortes diarios intermedios pueden ampliar el ajuste, nunca la evaluación.
- **Desarrollo** (primeros cortes): optimización y selección. Puntaje = Recall@20% + 0,5·PR-AUC − 0,5·Brier.
- **Prueba** (dos últimos cortes): ya se habían examinado en iteraciones anteriores; se informa, pero **no es una evaluación independiente**.
- **Selección anidada**: en cada corte se elige candidato solo con cortes anteriores observables. El espacio de búsqueda se diseñó conociendo la historia, así que sigue siendo optimista.
- Candidatos: regresión logística, Random Forest, Extra Trees, HistGradientBoosting, CatBoost, LightGBM, XGBoost, los hallados por Optuna (mismo presupuesto con y sin GPS) y un ensamble que solo se acepta si gana en la mayoría de cortes de desarrollo.
- Calibración de Platt solo si mejora el Brier en cortes posteriores.

## Incertidumbre

- Bootstrap pareado por contrato (2 000 remuestras) para GPS frente a pagos y modelo frente a regla; una variante remuestrea además semanas (orientativa).
- Por contrato se muestra el rango entre los cinco mejores candidatos: es desacuerdo entre modelos, no un intervalo de confianza.
- No se afirma significancia cuando el intervalo incluye el cero.

## Hallazgo sobre atrasos de 1 a 6 días

Se compara la tasa de llegada a 7+ entre contratos al día y con 1–6 días, en cortes semanales, con riesgo relativo y remuestreo por contrato. Es una asociación en parte mecánica (ya están más cerca del umbral); no prueba que una gestión la reduzca. Para eso se necesita un piloto con grupo de control.
