# Millennium Copilot

- Mantén la API interna tipada y el contrato de `frontend/src/types/api.ts` sincronizado.
- Usa datos sintéticos en tests y desarrollo. No subas datos del reto, salidas de notebooks, artefactos ni credenciales.
- Conserva los cortes temporales, las unidades y el tratamiento explícito de GPS faltante. No derives ubicaciones sensibles.
- Toda recomendación de cobranza requiere revisión humana.
- Antes de entregar, ejecuta Ruff y Pytest en `backend/`, y `npm run lint`, `npm run typecheck` y `npm run build` en `frontend/`.
- Separa los cambios en commits pequeños por funcionalidad.
