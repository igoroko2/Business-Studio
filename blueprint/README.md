# App Blueprint

Format JSON opisujący całą aplikację klienta (patrz [ADR-0001](../docs/adr/0001-app-blueprint-zrodlo-prawdy.md)).

- `schema/v1/` — JSON Schema formatu w wersji 1 
- `examples/` — przykładowe aplikacje, np. mini-CRM 

Format v1: `meta`, `entities` (pola, typy, relacje, walidacje), `pages` (drzewa komponentów), `theme` (bezpieczne ustawienia wyglądu), `roles` (uprawnienia i widoczność stron) oraz `workflows`. Węzły widoków mogą też zawierać opcjonalne, ograniczone nadpisania `responsive.tablet` i `responsive.mobile`; wartości bazowe pozostają konfiguracją desktopową. `theme` i `responsive` są opcjonalne dla starszych dokumentów. Model: `backend/core/blueprint.py`, walidacja powiązań: `backend/core/validation.py`.
