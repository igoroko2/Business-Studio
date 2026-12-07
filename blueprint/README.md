# App Blueprint

Format JSON opisujący całą aplikację klienta (patrz [ADR-0001](../docs/adr/0001-app-blueprint-zrodlo-prawdy.md)).

- `schema/v1/` — JSON Schema formatu w wersji 1 (etap 2).
- `examples/` — przykładowe aplikacje, np. mini-CRM (etap 2).

Na etapie 1 format ma tylko `format_version` i `meta`. Model w Pythonie: `backend/core/blueprint.py`.
