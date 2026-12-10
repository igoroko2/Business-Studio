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

## 12.x — weryfikacja backupu i odtwarzania PostgreSQL (częściowe)

Stan przed zmianą: `BackupManager` (`studio/deployments.py`) tworzy `pg_dump -Fc` przez `docker compose exec -T db`, szyfruje go `age`, odtwarza do tymczasowej bazy `backup_check_*`, zapisuje manifest z SHA-256 i publikuje plik bez nadpisywania. `restore` sprawdza sumę i wykonuje `pg_restore --clean`. Istniejące testy sprawdzały ten mechanizm tylko na atrapach poleceń; `test_postgres_dump_and_restore_preserve_runtime_schema` wywołuje `pg_dump`/`pg_restore` bezpośrednio, z pominięciem `BackupManager` i szyfrowania.

Znaleziony błąd: gdy `createdb` lub `dropdb` próby odtworzenia kończył się błędem, `create` rzucał niezłapany `CalledProcessError`, a zaszyfrowany plik `.partial` zostawał w katalogu kopii na stałe (retencja usuwa tylko pliki z manifestem). Przekroczenie czasu `pg_restore` także zostawiało plik i działające procesy. Poprawka: próba odtworzenia jest w `_restore_drill`, który zawsze usuwa tymczasową bazę i zamienia błędy na `DeploymentError`; `create` usuwa `.partial` w każdym przypadku, a kopia jest publikowana tylko po udanej próbie.

Testy (`backend/tests/test_backup_restore_postgres.py`, PostgreSQL 16, dane syntetyczne):

- pełny cykl `create` → `restore` na prawdziwym serwerze: identyczne wiersze wszystkich tabel (rekordy, relacje, migracje, audyt), poprawne sekwencje, Decimal i polskie znaki, zastąpienie nieaktualnych danych w bazie docelowej, plik `0600`, katalog `0700`, archiwum zaszyfrowane (brak `PGDMP` i tekstu jawnego), brak pozostawionej bazy próby;
- zmienione archiwum jest odrzucane przed dotknięciem bazy docelowej i znika z listy zweryfikowanych kopii;
- niezgodny odbiorca age jest odrzucany przed `pg_dump`;
- nieudany `createdb`, `pg_restore` lub `dropdb` w próbie: nic nie jest publikowane i nie zostają pliki (bez poprawki padają warianty `createdb` i `dropdb`).

CI: `ci-postgres.yml` instaluje `age` i uruchamia nowy plik; narzędzia PostgreSQL działają w kontenerze `postgres:16`, tej samej wersji co w compose wdrożenia.

Weryfikacja lokalna (Linux, Python 3.13, lokalny PostgreSQL 16.15, `age` z Ubuntu): nowy plik **5 passed**; pełny `pytest backend/tests` z `TEST_DATABASE_URL` — **511 passed, 4 failed**; te same 4 testy (`test_deployments.py` ×3, `test_webhooks.py` ×1) padają na `main` z powodu uruchamiania jako root. Ruff i `git diff --check` zaliczone. Ścieżka z `TEST_POSTGRES_DOCKER_CONTAINER` nie była uruchomiona lokalnie (brak demona Docker); sprawdza ją CI.

Ograniczenia: test zastępuje `docker compose exec` nakładką, więc nie sprawdza prawdziwego compose wdrożenia ani obrazu na Raspberry Pi/ARM. `BackupManager` nie obejmuje `BUSINESS_STUDIO_DATA_ROOT` (rejestr wydań, klucze, tokeny, stan licencji, sekrety), kopii poza serwerem ani odzyskania klucza age; to pozostaje do osobnej procedury operacyjnej (`deploy/README.md`).

Pozostałe prace Etapu 12:

- Ta zmiana odcina API Buildera od aplikacji klienta, ale nie zastępuje pełnego audytu bezpieczeństwa, weryfikacji RBAC i izolacji klientów, cyklu życia tożsamości/sesji/tokenów ani przeglądu wszystkich ścieżek licencyjnych, backupu i wdrożeń.
- Pełne testy Etapu 12, kontrola produkcyjna i kryteria odbioru z `MASTER_ROADMAP.md` pozostają otwarte; powyższy zakres jest częściowym utwardzeniem.
