# App Blueprint

Format JSON opisujący całą aplikację klienta (patrz [ADR-0001](../docs/adr/0001-app-blueprint-zrodlo-prawdy.md)).

- `schema/v1/` — JSON Schema formatu w wersji 1 
- `examples/` — przykładowe aplikacje, np. mini-CRM 

Format v1: `meta`, `entities` (pola, typy, relacje, walidacje), `pages` (drzewa komponentów), `roles` (uprawnienia i widoczność stron). Model: `backend/core/blueprint.py`, walidacja powiązań: `backend/core/validation.py`.
