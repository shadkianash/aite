# Base de conocimiento

Este directorio contiene la documentación que alimenta el sistema RAG. El
contenido no se versiona en git; se cura manualmente y el servicio lo monta en
modo **read-only** (el agente no puede modificar su propia base de conocimiento).

## Estructura

| Directorio | Contenido | Prioridad |
|---|---|---|
| `cortex_xdr/official/` | Documentación oficial de Palo Alto Networks | Máxima |
| `cortex_xdr/internal/` | Procedimientos internos del equipo | Alta |
| `cortex_xdr/resolved_cases/` | Incidentes resueltos y validados | Media |

## Metadatos obligatorios por documento

Cada fragmento indexado debe declarar:

- Fabricante
- Producto
- Versión
- Categoría
- Tipo de documento (oficial, procedimiento interno, caso resuelto)
- Fuente
- Fecha de actualización
- Estado de aprobación

El sistema debe poder filtrar por tecnología y versión, y priorizar la
documentación oficial del fabricante.

## Reglas

- No incorporar automáticamente incidentes a la base permanente: los casos
  resueltos requieren validación humana.
- No volcar logs completos: los eventos se consultan desde PostgreSQL con
  búsqueda estructurada, no desde Qdrant.
- Diferenciar siempre documentación oficial, procedimientos internos, casos
  históricos e hipótesis generadas por IA.
- No inventar formatos, códigos de error ni referencias documentales.
