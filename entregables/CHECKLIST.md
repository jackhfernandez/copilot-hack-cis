# Checklist de entrega · cierra el miércoles 2 de diciembre, 4:00 p. m. (Lima)

Los commits fuera de plazo no valen. Se entrega en la página «Mi equipo».

## Antes de enviar

- [ ] Preguntar a Millennium: definición de `estados_semanales` y tabla `evaluacion`.
- [ ] Preguntar a Millennium: qué probabilidad deben llevar los contratos ya en 7+ días.
- [ ] Preguntar a Millennium: ¿la columna es `codigo_cliente` (plantilla) o `id_contrato` (bases)?
- [ ] Preguntar a Millennium: ¿el 20% se calcula sobre contratos prevenibles o sobre todas las filas?
- [ ] Aplicar el cambio de regla de negocio anunciado (en `backend/config/politica.json`) y reentrenar.
- [ ] `.\entrenar.ps1` sin errores y `.\datos.ps1 validar-csv` válido.
- [ ] `.\pruebas.ps1` en verde y, con la demo en marcha, `entregables\e2e.py` sin fallos.
- [ ] `.\revisar-privacidad.ps1` sin hallazgos.
- [ ] Revisar el PDF (máximo 7 láminas) y decidir con el equipo si las cifras agregadas pueden mostrarse.
- [ ] Ver el video completo (máximo 60 s).
- [ ] Publicar la rama `dnl_v1` (o la que indique el equipo) y comprobar que el repositorio es accesible.

## Archivos

| Entregable | Ubicación | ¿Va a GitHub? |
| --- | --- | --- |
| Repositorio con licencia MIT | rama `dnl_v1` | Sí |
| Video ≤ 60 s | `MILLENNIUM_DATA_DIR\entregables\demo_millennium_copilot.mp4` | No (se sube a «Mi equipo») |
| Láminas PDF ≤ 7 | `MILLENNIUM_DATA_DIR\entregables\millennium_copilot.pdf` | No (se sube a «Mi equipo») |
| CSV de predicciones | `MILLENNIUM_DATA_DIR\salidas\entrega\predicciones_millennium.csv` | **Nunca**: solo por el canal privado |
| Ranking y alertas | `MILLENNIUM_DATA_DIR\salidas\reportes`, `alertas.csv` | **Nunca** |
| Pitch, preguntas y autoevaluación | `MILLENNIUM_DATA_DIR\entregables\*.md` | No (contienen cifras) |
| Demo pública | `.\run.ps1` (datos sintéticos) | Sí |

## Gran Final (sábado 5)

- [ ] Asistencia mínima según el tamaño del equipo.
- [ ] Ensayar el pitch (≤ 4 min) y las preguntas (≤ 2 min).
- [ ] Equipo con la demo sintética ya generada y sin depender de internet.
