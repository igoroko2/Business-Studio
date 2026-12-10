# Etap 12 — Production Hardening, Security & Operations

Ten plik zapisuje postęp prac częściowych. Nie oznacza odbioru Etapu 12 ani spełnienia kryteriów akceptacji z `MASTER_ROADMAP.md`. Pełny audyt bezpieczeństwa nie został zakończony.

## 12.x — oddzielenie API Buildera od aplikacji Runtime (częściowe)

Problem: `create_app` rejestrowało API Studio bez względu na tryb. Wdrożony Runtime (`studio/deployed_runtime.py`) i proces Live Preview (`studio/preview_worker.py`) korzystają z tej samej fabryki, więc aplikacja klienta wystawiała trasy Buildera.

Zmiana:

- `create_app(..., include_builder_api=True)` — domyślnie zachowanie Buildera bez zmian.
- Przy `include_builder_api=False` nie są rejestrowane: `/api/projects` (w tym instalacja/upgrade modułów, szablony i pakiety szablonów), `/api/modules`, `/api/templates`, `/api/integrations`, `/api/connections`, `/api/previews`, `/api/deployment`, `/api/blueprint/schema`, `/api/blueprint/validate`; nie są też tworzone menedżery Preview/Deployment, `ProjectStore` ani `ConnectionManager` i nie jest serwowany interfejs Buildera. Przekazanie menedżerów Studio w tym trybie kończy się błędem.
- Pozostają: Runtime API `/api/runtime/*` z dotychczasowym uwierzytelnieniem (Bearer w Runtime, `X-Preview-Token` w Preview), blokada zapisu licencji, publiczne webhooki zgodnie z `is_public_webhook_request`, `/healthz`, `/api/info`, `/api/components` oraz Runtime UI.
- `deployed_runtime.py` i `preview_worker.py` przekazują `include_builder_api=False`; wdrożony Runtime przekazuje też jawnie `serve_builder_ui=False`.
- Runtime UI (`frontend/apps/runtime-ui`) używa wyłącznie `/api/runtime/*`, co sprawdzono przeglądem kodu.
- Nieznane trasy `/api` zwracają 404 i nie otrzymują powłoki Runtime UI. W aplikacjach klienta wyłączone są endpointy HTTP `/docs`, `/redoc` i `/openapi.json`; `/api/info` oraz `/api/components` pozostają dostępne.

Testy regresji: `backend/tests/test_runtime_api_separation.py` sprawdzają zachowanie Buildera, deployed Runtime i Preview, nieznane trasy API, UI, dokumentację HTTP, autoryzację Runtime oraz webhooki. Dodatkowo lokalnie uruchomiono istniejące `test_runtime.py`, `test_previews.py` i `test_runtime_ui.py`.

Weryfikacja lokalna po aktualizacji z `main`: cztery powyższe zestawy — **115 passed**; Ruff check i formatowanie zmienionych plików oraz `git diff --check` zaliczone. Wystąpiły dwa ostrzeżenia deprecacyjne z OpenTelemetry i `starlette.testclient`/httpx. Testów na fizycznym Raspberry Pi nie wykonywano.

Pozostałe prace Etapu 12:

- Ta zmiana odcina API Buildera od aplikacji klienta, ale nie zastępuje pełnego audytu bezpieczeństwa, weryfikacji RBAC i izolacji klientów, cyklu życia tożsamości/sesji/tokenów ani przeglądu wszystkich ścieżek licencyjnych, backupu i wdrożeń.
- Pełne testy Etapu 12, kontrola produkcyjna i kryteria odbioru z `MASTER_ROADMAP.md` pozostają otwarte; powyższy zakres jest częściowym utwardzeniem.
