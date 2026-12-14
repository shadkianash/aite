# Base de conocimiento

Este directorio contiene la documentación que alimenta el sistema RAG. El
contenido no se versiona en git; se cura manualmente y el servicio lo monta en
modo **read-only** (el agente no puede modificar su propia base de conocimiento).

## Estructura

| Directorio | Contenido | Colección | Prioridad |
|---|---|---|---|
| `cortex_xdr/official/` | Documentación oficial de Palo Alto Networks | `cortex_official_docs` | Máxima |
| `cortex_xdr/internal/` | Procedimientos internos del equipo | `cortex_internal_docs` | Alta |
| `cortex_xdr/resolved_cases/` | Incidentes resueltos y validados | `cortex_resolved_cases` | Media |
| `cortex_xdr/technical_reference/` | Referencias técnicas complementarias | `cortex_technical_reference` | Media |

## Metadatos obligatorios por documento

Cada documento (`.md` o `.txt`) requiere un sidecar con el mismo nombre más
`.meta.json`:

```json
{
  "manufacturer": "Palo Alto Networks",
  "product": "cortex_xdr",
  "version": "1.0",
  "category": "agent",
  "doc_type": "official",
  "source": "identificador-unico-del-documento",
  "updated_at": "2024-05-01",
  "approval_status": "approved"
}
```

- `approval_status`: `approved` se indexa; `draft` se omite hasta la revisión.
- `updated_at`: fecha ISO (`YYYY-MM-DD`).
- `source`: identificador único; reindexar reemplaza los fragmentos previos.
- El sistema filtra por tecnología (`product`) y versión.

## Reglas

- No incorporar automáticamente incidentes a la base permanente: los casos
  resueltos requieren validación humana (`approval_status: approved`).
- No volcar logs completos: los eventos se consultan desde PostgreSQL con
  búsqueda estructurada, no desde Qdrant.
- Diferenciar siempre documentación oficial, procedimientos internos, casos
  históricos e hipótesis generadas por IA.
- No inventar formatos, códigos de error ni referencias documentales.

## Indexación

```bash
docker compose exec backend python -m backend.knowledge.ingestion --dry-run
docker compose exec backend python -m backend.knowledge.ingestion
```
