# Etap 12 — Production Hardening, Security & Operations

## Aktualny status (2026-12-12, `main` po PR #311)

Etap 12 pozostaje w toku. PR #311 jest scalony (merge commit `5a3ac17bf74b770fb410d1de61c15051636bb9f1`); CI #760 i PostgreSQL integration #655 przeszły. Zmiana zabezpiecza metadane właściciela/trybów przy odtwarzaniu `DATA_ROOT`, ale nie jest ćwiczeniem DR na urządzeniu. Otwarte zadania: #253 bezpieczna, jawnie uruchamiana retencja kopii; następnie zależny, opt-in harmonogram hosta #254. SEC-02 pozostaje częściowe i blokuje produkcję do czasu odbioru migracji `own`, legacy integracji i izolowanych testów rollout/rollback/odzyskiwania. Nie wykonano operacyjnego restore ani restartu hosta jako testu DR na Pi. Szczegóły są w [`PROJECT_STATUS.md`](../PROJECT_STATUS.md), [`CODEX_HANDOFF.md`](../audit/CODEX_HANDOFF.md) i trackerze #229.

## Aktualizacja po PR #117, #119, #122 i #148 (2026-12-10)

Te cztery przyrosty są scalone do main. #117 ogranicza powierzchnię API wdrożonego Runtime/Preview, #119 poprawia egzekwowanie bramek przy ASGI root_path, #122 dodaje test BackupManager szyfrowania/odtwarzania PostgreSQL 16 i sprzątanie błędów, a #148 dodaje częściowy backendowy fundament kont i sesji (SEC-02). CI i PostgreSQL CI dla #148 przeszły. To częściowy hardening, nie odbiór Etapu 12 ani pełny plan DR. PR #122 nie obejmuje BUSINESS_STUDIO_DATA_ROOT, kopii poza urządzeniem, odzyskania klucza age, prawdziwego Compose/ARM ani fizycznego Raspberry Pi. SEC-02 pozostaje otwarte; szczegóły i brakujące kryteria są w `docs/audit/SEC-02_RUNTIME_AUTH.md`.

Ten plik zapisuje postęp prac częściowych. Nie oznacza odbioru Etapu 12 ani spełnienia kryteriów akceptacji z `MASTER_ROADMAP.md`. Pełny audyt bezpieczeństwa nie został zakończony.

## SEC-02 — wyjątki uprawnień kont (rozszerzenie częściowe)

Rozszerzenie Runtime dodaje admin-only edycję wyjątków per konto dla akcji encji i dostępu
do stron. Reguły encji mogą jawnie zezwalać w zakresie `own`/`all` albo odmawiać dostępu;
zmiany są walidowane względem Blueprintu, audytowane i unieważniają sesje użytkownika.
Zmiana roli usuwa wyjątki. Trwałe workflow i zaplanowane raporty odczytują bieżącą rolę
i wyjątki przed wykonaniem; odmowa autoryzacji nie uruchamia retry.

Testy lokalne na Windows: `test_runtime_auth.py` oraz regresje workflow i harmonogramu
raportów — 21 passed, 4 skipped. Lokalny venv nie ma zależności `regex` ani ReportLab; testy
wykonano z tymczasowymi importowymi atrapami (nie obejmują dopasowań regex ani renderowania
PDF). Testy PostgreSQL 16 i frontendowe checki oczekują na CI. To rozszerzenie nie zamyka
SEC-02: pozostają odbiór UI, polityka danych historycznych, inwentaryzacja integracji
legacy oraz izolowany rollout/rollback/odzyskiwanie konta.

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

## 12.x — blokady zapisu w trybie licencji tylko do odczytu (częściowe)

Przegląd ścieżek zapisu Runtime przy licencji w trybie `read_only` (po wygaśnięciu i okresie karencji). Zasady licencjonowania nie zostały zmienione.

| Ścieżka | Gdzie egzekwowane | Dowód (test) |
| --- | --- | --- |
| CRUD rekordów: `POST /{entity}`, `PATCH`/`DELETE /{entity}/{id}` | middleware `enforce_license_read_only` w `create_app` (423 dla metod innych niż GET/HEAD/OPTIONS pod `/api/runtime`) | 423 i brak zmian w żadnej tabeli |
| Import: `POST /{entity}/import/commit` | middleware; `import/preview` jest zwolniony i nic nie zapisuje | preview 200, commit 423, brak rekordów i wpisów audytu |
| Ręczny workflow: `POST /workflows/{id}/run` | middleware | 423, brak zadania w kolejce i rekordu |
| Ponowienie zadania: `POST /workflows/jobs/{id}/retry` | middleware | 423, zadanie pozostaje `failed` |
| Webhook przychodzący: `POST /webhooks/{id}` | middleware i dodatkowo handler (`receive_webhook`) | 423, brak potwierdzenia odbioru, zadania i rekordu |
| Harmonogramy raportów: `POST`/`DELETE /reports/schedules` | middleware i `ensure_report_schedules_writable` | 423, brak harmonogramu |
| Workflow zaplanowane, kolejka zadań, raporty zaplanowane | `_workflow_scheduler_loop` pomija `run_due_schedules`, `run_next_job`, `enqueue_due` i `run_next` | brak wywołań, zadanie pozostaje `pending`; po aktywnej licencji ta sama pętla je wykonuje |
| Akcje integracji (REST, e-mail) | wykonywane wyłącznie przez `WorkflowExecutor` w kolejce lub raportach, więc obejmują je powyższe blokady | jak wyżej |
| Odnowienie licencji: `POST /license` | celowo dozwolone | test kontrolny: po odnowieniu te same zapisy przechodzą |

Znaleziona luka: bramki oparte na ścieżce (blokada licencji w `create_app`, token Bearer w `deployed_runtime.py`, `X-Preview-Token` w `preview_worker.py`) porównywały `request.url.path`. Przy skonfigurowanym ASGI `root_path` (`uvicorn --root-path` lub `UVICORN_ROOT_PATH`) ta ścieżka zachowuje prefiks, a routing go usuwa. Na `main` żądanie `POST /prefix/api/runtime/customer` przy licencji tylko do odczytu zwracało 201, a Preview udostępniał `/api/runtime/*` bez tokenu. Wdrożony Runtime nadal wymagał Bearer, bo sprawdza go też zależność trasy. Obecne obrazy i `previews.py` nie ustawiają `root_path`, więc luka była zależna od konfiguracji. Poprawka: `runtime.api.runtime_route_path` zwraca ścieżkę taką, jaką dopasowuje router, i używają jej wszystkie trzy bramki.

Testy regresji: `backend/tests/test_license_write_gates.py` (macierz zapisów z porównaniem migawki wszystkich tabel, wariant z `root_path`, test kontrolny po odnowieniu i pętla harmonogramu) oraz `test_runtime_token_gate_holds_behind_configured_root_path` w `test_runtime_api_separation.py`. Bez poprawki padają warianty z `root_path` (201 zamiast 423 i 200 zamiast 401 w Preview).

Weryfikacja lokalna (Linux, Python 3.13, SQLite w pamięci, dane syntetyczne): pełny `pytest backend/tests` — **505 passed, 7 skipped, 4 failed**; te same 4 testy (`test_deployments.py` ×3, `test_webhooks.py` ×1) padają na `main` (499 passed) z powodu uruchamiania jako root. Ruff check, formatowanie zmienionych plików i `git diff --check` zaliczone. Lokalnie nie uruchomiono PostgreSQL; odpowiada za to zadanie CI `backend-postgres`.

## 12.x — weryfikacja backupu i odtwarzania PostgreSQL (częściowe)

### Dodatkowy hardening rollbacku Runtime

Rollback aplikacji nie powinien uruchamiać poprzedniej wersji na starej kopii jej
izolowanej bazy: mogłoby to cofnąć również konta, sesje i unieważnienia tokenów, a także
zgubić rekordy utworzone po poprzednim wdrożeniu. Przed przełączeniem Runtime zatrzymuje
bieżącą usługę, wykonuje zaszyfrowany backup aktywnej bazy i odtwarza go do wolumenu
poprzedniej wersji. Dopiero potem uruchamia i sprawdza poprzedni Runtime. Jeśli backup,
odtworzenie lub health check zawiedzie, manager przywraca aktywną usługę. Rollback nadal
nie wykonuje migracji wstecz; poprzednia wersja musi umieć odczytać bieżący schemat, co
potwierdza health check. Testy regresji sprawdzają kolejność odtworzenia oraz odzyskanie
bieżącego Runtime po błędzie odtwarzania.

Kodowy przegląd konsumentów tokenów Runtime znajduje się w
`docs/audit/SEC-02_LEGACY_TOKEN_INVENTORY.md`. Konsumenci zewnętrzni w instalacjach klientów
pozostają nieznani do czasu sprawdzenia ich przez operatora; nie wyłączać tokenów dla takiej
instalacji bez tego kroku.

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

## 12.x — wspólny limit rozmiaru treści żądania (SEC-04, częściowe)

Problem: poza webhookami (1 MiB), importem (2 MiB), pakietami szablonów i ręcznym uruchomieniem workflow (32 KiB) żaden endpoint nie ograniczał treści żądania. Zwykły JSON CRUD Runtime, zapis projektu w Builderze czy instalacja licencji wczytywały całe ciało do pamięci, więc uwierzytelniony klient mógł zmusić Raspberry Pi do buforowania dowolnie dużego żądania.

Zmiana: `studio/body_limit.py` (`RequestBodyLimitMiddleware`, czyste ASGI) jest dodawany w `create_app` dla Buildera, wdrożonego Runtime i Live Preview z limitem 4 MiB. Odrzuca żądanie od razu na podstawie `Content-Length` i liczy bajty treści przesyłanej strumieniowo (chunked), zwracając `413`. Middleware jest najbardziej wewnętrzny, więc bramki tokenu i licencji odpowiadają wcześniej (np. `401` dla nieuwierzytelnionego żądania bez czytania treści). Mniejsze limity poszczególnych endpointów działają jak dotąd.

Testy: `backend/tests/test_request_body_limit.py` — `413` dla zadeklarowanej i strumieniowej treści (JSON i surowe ciało), brak zapisu rekordu po odmowie, zapis projektu w Builderze, zachowanie własnego limitu importu poniżej 4 MiB. Bez middleware padają testy CRUD Runtime i zapisu projektu.

Weryfikacja lokalna (Linux, Python 3.13): nowy plik **6 passed**; pełny backend **532 passed, 12 skipped, 4 failed** (te same 4 testy środowiskowe co na `main`). Ruff i `git diff --check` zaliczone.

Ograniczenia: limit nie zastępuje limitów reverse proxy (np. `client_max_body_size`) ani rate limitingu; nie mierzono zużycia pamięci na Raspberry Pi.

## 12.x — ReDoS we wzorcach `pattern` z Blueprintu (SEC-03, uzupełnienie)

Stan przed zmianą: walidacja odrzucała tylko powtórzenie wewnątrz powtórzenia (`has_nested_quantifier`, np. `(a+)+`), a Runtime wykonuje `re.fullmatch(field.pattern, value)` bez limitu czasu, z limitem 1000 znaków wartości. Pomiar lokalny (CPython 3.13) pokazał wzorce przechodzące walidację i blokujące worker: `(a|a)+` ok. 4 s dla 26 znaków, `(a?a?)+` ok. 8 s dla 21 znaków, `(a|aa)+` i `(\d|\d\d)+` rosnące wykładniczo, `\d*\d*\d*\d*` ok. 1,8 s dla 300 znaków (przy 1000 znaków minuty), `\w+\s*\w+\s*\w+` ok. 0,9 s dla 1000 znaków.

Zmiana: nowy moduł `backend/core/regex_safety.py` (bez nowych zależności) buduje z drzewa parsera `re` automat Glushkova z krotnościami ścieżek i sprawdza:

- wykładniczą niejednoznaczność (EDA): dwie różne ścieżki tego samego słowa na wspólnym cyklu, przez automat iloczynowy i równoległe przejścia (np. `(a|aa)+`, `(a|a)+`, `(a?a?)+`, `(\w+\s?)+`);
- wielomianową niejednoznaczność (IDA) od stopnia 3 (np. `\d*\d*\d*`); stopień 2 (`\d*\d*`) jest dopuszczony, bo przy 1000 znakach to milisekundy.

`BlueprintValidator` zgłasza błąd „pattern jest niejednoznaczny … (ReDoS)” po dotychczasowej regule zagnieżdżonych kwantyfikatorów, więc wzorzec nie przejdzie walidacji, publikacji ani importu. Analiza jest konserwatywna: kotwice i asercje traktuje jak puste przejścia, `{m,n}` z `n > 1` jak powtórzenie nieograniczone, odwołania wsteczne jak dowolny znak, a wzorzec przekraczający budżet analizy (400 pozycji, 2 mln kroków) odrzuca jako zbyt złożony. Znany fałszywy alarm: `.*a.*b.*c` (CPython optymalizuje ten przypadek, ok. 0,04 s dla 1000 znaków).

Testy: `backend/tests/test_regex_safety.py` — 15 groźnych wzorców wykrytych, 18 typowych wzorców pól (kod pocztowy, telefon, e-mail, IBAN, IP itd.) przepuszczonych, każdy przepuszczony wzorzec sprawdzony złośliwą wartością 1000 znaków (< 0,5 s), budżet analizy, komunikaty walidacji Blueprintu. Wzorce w repozytorium (przykłady, szablony) przechodzą bez zmian.

### Limit czasu w Runtime dla starych Blueprintów

Wdrożony Runtime może wczytać niezmienny Blueprint starszego wydania w trybie zgodności,
który zmienia wyłącznie wykryte błędy ReDoS na ostrzeżenia. Builder, import i publikacja
domyślnie nadal odrzucają takie wzorce. Runtime ogranicza dopasowanie pola `pattern` do 50 ms
przy użyciu biblioteki `regex` z przypiętą wersją; nadal obowiązuje limit wejścia 1000 znaków.
Przekroczenie czasu zwraca zwykły błąd walidacji pola i nie zapisuje rekordu. Test
`test_legacy_redos_pattern_times_out_without_creating_record` sprawdza załadowanie takiego
Blueprintu przez tryb zgodności i odmowę zapisu z poziomu API Runtime.

Tryb zgodności musi być używany wyłącznie przez wdrożony Runtime. Ogranicza CPU dla pól danych,
ale nie zamyka SEC-03 bez zielonego CI i przeglądu pozostałych punktów dopasowania regex.

Weryfikacja lokalna (Linux, Python 3.13, SQLite, dane syntetyczne): nowy plik i `test_blueprint.py` — **205 passed**; pełny `pytest backend/tests` — **584 passed, 12 skipped, 4 failed**; te same 4 testy (`test_deployments.py` ×3, `test_webhooks.py` ×1) padają na `main` z powodu uruchamiania jako root. Ruff check zaliczony.

Ograniczenia: analiza statyczna nie jest dowodem formalnym dla wszystkich konstrukcji (np.
odwołań wstecznych i asercji), a tryb zgodności obejmuje wyłącznie pola danych `pattern`.
Przegląd źródeł z 2026-12-11 objął jawne wywołania regex w `backend`: konfigurowalny wzorzec
Blueprintu jest jedynym wzorcem użytkownika dopasowywanym do wartości rekordu; nowe wzorce
pozostają walidowane, a Runtime stosuje limit 50 ms także dla wzorców ze starszych Blueprintów.
Pozostałe znalezione wywołania korzystają ze stałych wzorców walidacji/parsowania, nie
z konfiguracji użytkownika. Część ścieżek ogranicza długość wejścia, ale nie stwierdzono
jednego globalnego limitu dla wszystkich tekstów obsługiwanych przez te wywołania. To przegląd
statyczny kodu, nie formalny dowód bezpieczeństwa wszystkich wzorców i danych; wymaga zielonego
CI oraz dalszego audytu przy nowych ścieżkach regex.

### Domyślny limit długości `long_text` (PR #196)

Pole `long_text` bez `max_length` przyjmowało wcześniej tekst aż do limitu treści żądania
4 MiB, podczas gdy zadeklarowany `max_length` w Blueprincie nie może przekroczyć 10 000. Od
PR #196 `RecordStore` stosuje domyślny limit 10 000 znaków we wszystkich ścieżkach zapisu
(API, import, kroki workflow); jawny `max_length` nadal ma pierwszeństwo. Istniejące dłuższe
wartości nie są zmieniane, a częściowa edycja innych pól rekordu działa, bo walidowane są
tylko przesłane pola. Testy: `backend/tests/test_long_text_limit.py`. To ogranicza tylko
pola tekstowe rekordów; globalny audyt limitów wejścia i SEC-03 pozostają otwarte.

Weryfikacja rozszerzenia zgodności (Windows, Python 3.15.2, dane syntetyczne): zestaw Runtime,
ReDoS i separacji API — **166 passed**. Pełny backend — **659 passed, 32 skipped, 1 failed**;
jedyny błąd to `test_simulation_key_tool_cli`, który oczekuje POSIX mode `0600`, podczas gdy
Windows raportuje dla tego pliku `0666`. Ruff dla zmienionych plików, `pip check` i
`git diff --check` przeszły. Linux/Python 3.12 CI dla PR pozostaje wymagane.

## 12.x — audyt i limit prób Deployment API (SEC-05, częściowe)

Stan przed zmianą: `/api/deployment/**` chroni statyczny klucz `X-Deployment-Key` (porównanie `hmac.compare_digest`), ale ani działania (utworzenie wydania, publikacja, licencja, wdrożenie, rollback, backup), ani nieudane próby klucza nie były nigdzie zapisywane, a liczba prób nie była ograniczona.

Zmiana (`backend/studio/deployments.py`):

- nowa tabela `release_audit` w rejestrze wydań (`CREATE TABLE IF NOT EXISTS`, migracja wyłącznie addytywna); zależność `audit` zapisuje każde żądanie do routera z wynikiem `ok`, `denied` (401), `rejected` (np. 422/404), `rate_limited` (429) lub `error` (500), szablonem trasy, `app_id`, wersją, kodem HTTP i adresem klienta; bez klucza, treści Blueprintu i licencji;
- `FailedAuthLimiter`: po 10 błędnych kluczach z jednego adresu w 5 minut kolejne żądania z tego adresu dostają 429 bez sprawdzania klucza i bez wykonania akcji;
- `GET /api/deployment/audit?limit=` (wymaga klucza) do odczytu ostatnich wpisów.

Testy: `backend/tests/test_deployment_api_audit.py` — audyt udanych, odrzuconych i nieautoryzowanych żądań bez sekretów, blokada po serii błędnych kluczy (z poprawnym kluczem też 429, brak zapisu do rejestru) i odblokowanie po oknie, udane żądania nie zwiększają licznika, dodanie tabeli do istniejącego rejestru.

Weryfikacja lokalna (Linux, Python 3.13, SQLite, dane syntetyczne): nowy plik **4 passed**; pełny `pytest backend/tests` — **534 passed, 15 skipped, 4 failed**; te same 4 testy (`test_deployments.py` ×3, `test_webhooks.py` ×1) padają na `main` z powodu uruchamiania jako root. Ruff check zaliczony.

Ograniczenia: klucz pozostaje jeden i statyczny (bez rotacji i tożsamości operatora — to część SEC-02/kont, poza tym zadaniem); licznik prób jest w pamięci procesu; za reverse proxy wszyscy klienci dzielą adres; audyt nie ma retencji ani ochrony przed modyfikacją przez kogoś z dostępem do `BUSINESS_STUDIO_DATA_ROOT`. API nadal musi działać w zaufanej sieci.

## 12.x — kopia `BUSINESS_STUDIO_DATA_ROOT` (CLI, częściowe)

Decyzja Igora (2026-12-10): kopia katalogu danych jako narzędzie CLI w `tools/`, nie endpoint Deployment API.

Zmiana: `tools/data_root_backup` (`create`, `verify`, `restore`; bez nowych zależności Pythona, wymaga `age`, jak kopie PostgreSQL). `create` sprawdza inwentarz i metadane dwa razy przed kopiowaniem i ponownie po snapshotach; obejmuje plik bazy SQLite oraz niepusty WAL/journal, a pomija ulotny `-shm` i pusty WAL, które SQLite może utworzyć przy samym odczycie. Dodanie, usunięcie lub wykryta zmiana trwałego pliku przerywa operację przed manifestem; `create` usuwa plik tymczasowy i nie publikuje niepełnej kopii. Nie blokuje zapisów Studio. Szczegóły i procedura: `deploy/README.md`, sekcja „Kopia `BUSINESS_STUDIO_DATA_ROOT`”.

Testy (`backend/tests/test_data_root_backup.py`, dane syntetyczne, prawdziwe `age` ze świeżym kluczem): pełny cykl z wierszem obecnym tylko w pliku WAL, sekretami i trybami `0640`/`0600`; brak sekretów i nazw plików w zaszyfrowanym pliku i jawnym manifeście; odtworzony rejestr otwiera `ReleaseStore`; opcjonalne dołączenie kopii PostgreSQL; stabilny snapshot z aktywnym i checkpointowanym WAL oraz jawne przerwanie przy zmianie zwykłego pliku lub WAL; brak opublikowanego archiwum/manifestu i sprzątanie `.partial` po przerwaniu; cudzy klucz, katalog niepusty, katalog kopii w katalogu danych, zły odbiorca, dowiązanie; archiwa z `..`, ścieżką absolutną, dowiązaniem i plikiem spoza manifestu; CLI. CI: zadanie `backend` instaluje `age` (w CI brak `age` kończy test błędem, nie pominięciem) i lintuje `tools/data_root_backup`.

Weryfikacja lokalna (Linux, Python 3.13, `age` z Ubuntu): nowy plik **11 passed**.

Weryfikacja bieżących zmian lokalnie (Windows, Python 3.15.2; bez `age`/`age-keygen`): `backend/tests/test_data_root_backup.py` — **9 passed, 18 skipped** (testy wymagające prawdziwego `age`); Ruff (`check` i `format --check`) oraz `git diff --check` — zaliczone. GitHub Actions CI #693: pełny backend **1013 passed, 46 skipped**; fixture CI wymaga zainstalowanego `age`, więc testy szyfrowania i pełnego round-trip nie są pomijane. PostgreSQL integration #588 oraz joby frontend, E2E, runtime-image i security-scan — zaliczone.

Weryfikacja uzupełnienia metadanych (Windows, Python 3.15.2): `backend/tests/test_data_root_backup.py` — **26 passed, 24 skipped**. Pominięte są testy wymagające `age`/`age-keygen`, testy POSIX na Windows i jeden test wymagający `/proc`; dlatego wymagany jest wynik CI na Linuxie z `age`. Test zastępowania pustego katalogu i odzyskania pierwotnej ścieżki po błędzie publikacji przeszedł na Windows. Ruff check, format check i `git diff --check` (z uwzględnieniem CRLF repozytorium) — zaliczone. Wystąpiło jedno ostrzeżenie deprecacyjne OpenTelemetry.

Uzupełnienie odtwarzania metadanych (PR #311, scalony): format manifestu v2 zapisuje tryby oraz UID/GID katalogu głównego, katalogów i plików. `restore` sprawdza każdą parę UID:GID względem jawnej allowlisty; domyślnie akceptuje tylko bieżącą parę procesu. Walidacja jest wykonywana również bezpośrednio przed ekstrakcją. Odrzuca specjalne bity uprawnień, niebezpieczne ścieżki i metadane spoza zakresu. Manifest v1 pozostaje obsługiwany, ale nie zawiera właścicieli. Na Windows manifest zapisuje wartości metadanych jako `null` i narzędzie nie deklaruje odtwarzania POSIX UID/GID ani trybów; istniejący pusty katalog jest przenoszony na bok i przywracany, jeśli publikacja się nie powiedzie. Szczegóły procedury i `--allow-owner` są w `deploy/README.md`.

Weryfikacja PR #311 na Linuxie (GitHub Actions, head `47356a29043cec80a5e2623b4a4b9ad58a194818`): CI #760 — backend **1065 passed, 51 skipped**, `age` zainstalowany i wymagany; E2E **45 passed**; frontend, runtime-image i security-scan zaliczone. PostgreSQL integration #655 — zaliczone. Nie wykonano testu na fizycznym Raspberry Pi ani operacyjnego odtworzenia kopii na urządzeniu.

Ograniczenia: brak wysyłki poza serwer, retencji i harmonogramu; kontrola nie jest blokadą współdzieloną z procesami zapisującymi i nie gwarantuje transakcyjności operacji obejmujących wiele niezależnych plików — dla takiego snapshotu należy wstrzymać zapisy; odzyskanie klucza `age` pozostaje procedurą operatora. Weryfikacja operacyjna odtworzenia poza środowiskiem developerskim nadal pozostaje do wykonania.

### Odtwarzanie i odzyskanie klucza (PR #211, częściowe)

Zmiana (`tools/data_root_backup`, procedura w `deploy/README.md`):
- `restore` zapisuje do katalogu tymczasowego obok celu, synchronizuje każdy plik i katalog (od najgłębszych) i dopiero kompletny katalog przenosi pod docelową nazwę jednym `rename`. Błąd przed przeniesieniem usuwa katalog tymczasowy, a cel zostaje nietknięty, więc odtworzenie można powtórzyć.
- Po przeniesieniu synchronizowany jest katalog nadrzędny celu i każdy utworzony katalog nadrzędny. Błąd na tym etapie zgłasza `RestorePublishedNotDurable` i nie usuwa odtworzonych danych.
- `create` synchronizuje archiwum, manifest i katalog kopii. Jawny manifest zapisuje klucz publiczny odbiorcy (`recipient`) i ścieżki kluczy prywatnych `age` z katalogu danych (`age_identities_in_backup`).
- `create` odmawia, gdy klucz prywatny pasujący do `--recipient` leży w kopiowanym katalogu danych. Brak `age-keygen` przy obecnym kluczu w katalogu danych przerywa kopię (fail closed).
- `verify`/`restore` wskazują wymagany klucz publiczny przed odszyfrowaniem. Nowe polecenie `check-key` służy do ćwiczenia odzyskania klucza.

Testy: `backend/tests/test_data_root_backup.py` (prawdziwe `age`, dane syntetyczne): przerwane odtworzenie z błędem zapisu i ponowienie, kolejność synchronizacji katalogów przed publikacją, synchronizacja utworzonych katalogów nadrzędnych, błąd synchronizacji po publikacji, odmowa bez `age-keygen`, `recipient` i błąd złego klucza, `check-key`, odmowa klucza w katalogu danych, klucz PostgreSQL odtworzony z trybem `0600`. Ćwiczenie DR (kopia → odtworzenie → podmiana → status i rollback wdrożenia) w `backend/tests/test_data_root_dr_drill.py`. Uzupełnienie (PR #226): tryb pliku jest ustawiany `os.fchmod()` na otwartym deskryptorze przed końcowym `fsync`; test sprawdza tryb w chwili `fsync` i kolejność przed publikacją.

Ograniczenia:
- brak wysyłki kopii poza serwer, retencji i harmonogramu;
- `age` nie uwierzytelnia autora kopii; integralność wobec podmiany zależy od zaufanego miejsca przechowywania;
- wykrywanie kluczy w katalogu danych obejmuje tylko pliki z `AGE-SECRET-KEY-1` w pierwszych 64 KiB; klucz zaszyfrowany hasłem nie zostanie rozpoznany;
- archiwum jest odszyfrowywane w pamięci;
- w formacie v1 właściciel i grupa plików nie są dostępne; format v2 odtwarza je wyłącznie po walidacji jawnej allowlisty UID:GID;
- brak ćwiczenia DR na prawdziwej instalacji, na Raspberry Pi i ręcznego odbioru.

## 12.x — utwardzenie generowanego Compose (SEC-06, częściowe)

Stan przed zmianą: generowany Compose nie ograniczał kontenerów (brak `read_only`, `cap_drop`, `no-new-privileges`, limitów pamięci i PID, rotacji logów). Dodatkowo wpisy montowania plików konfiguracji miały postać `"ścieżka":/config/plik:ro`, która nie jest poprawnym YAML-em (PyYAML jej nie parsuje); żaden test nie uruchamiał wygenerowanego Compose w Dockerze, więc nie było to sprawdzane.

Zmiana (`backend/studio/deployments.py`): ograniczenia z `deploy/README.md` („Obraz Runtime”) oraz każdy wpis montowania jako jeden skalar YAML.

Testy: `backend/tests/test_compose_hardening.py` — treść Compose parsowana jako YAML; test dymny z prawdziwym `docker compose build/up` w zadaniu CI `runtime-image` (dane syntetyczne, tylko 127.0.0.1): wdrożenie aktywne i zdrowe, `docker inspect` potwierdza ograniczenia, uwierzytelnione `GET /api/runtime/<encja>` zwraca 200, stan licencji zapisany na `/state`, zapis do `/app` odrzucony.

Ograniczenia: limit pamięci nie był mierzony na Raspberry Pi; PostgreSQL bez `cap_drop`.

Uzupełnienie (PR #192, #198): obrazy bazowe `node:22-bookworm-slim`, `python:3.12-slim` i
`postgres:16` są przypięte digestem indeksu wieloarchitekturowego w obu Dockerfile, w
generowanym Compose i w teście ARM64; `backend/tests/test_image_pinning.py` odrzuca pływające
tagi. PR #198 dodaje Dependabota (`.github/dependabot.yml`, ekosystem `docker`, bez zmian
wersji major/minor, jeden PR na obraz) i plik referencyjny `deploy/postgres/Dockerfile`.
Pierwszy przebieg Dependabota dla digestów nie został jeszcze zweryfikowany. SEC-06 pozostaje
częściowo mitigowane: hardening i limity PostgreSQL oraz pomiar na Raspberry Pi są otwarte.

### Najmniejsze uprawnienia PostgreSQL i kontenera Studio (PR #210, częściowe)

PostgreSQL w generowanym Compose (`_db_hardening` w `backend/studio/deployments.py`):
- `read_only: true` z zapisem wyłącznie do woluminu danych oraz `tmpfs` dla `/tmp` (64 MiB) i `/var/run/postgresql` (8 MiB);
- `cap_drop: [ALL]` i `cap_add` tylko dla zmierzonego zestawu `CHOWN`, `DAC_OVERRIDE`, `SETGID`, `SETUID`. Entrypoint obrazu `postgres` zmienia właściciela katalogów i przechodzi na użytkownika `postgres`. Bez `DAC_OVERRIDE` restart istniejącego woluminu kończy się błędem. `FOWNER` nie jest potrzebne;
- `no-new-privileges`, limit PID, rotacja logów `json-file`.

Kontener Studio (`deploy/studio/compose.yaml`): `read_only: true`, `tmpfs` `/tmp` (64 MiB), `cap_drop: [ALL]`, `no-new-privileges`, rotacja logów. Studio działa jako `10001:10001` i pisze tylko do `BUSINESS_STUDIO_DATA_ROOT`.

Testy: `backend/tests/test_compose_hardening.py` (oczekiwane flagi PostgreSQL; test dymny z prawdziwym Dockerem: `docker inspect`, odrzucony zapis poza woluminem, `pg_dump`, `createdb` + `pg_restore`, restart bazy) oraz `backend/tests/test_studio_install.py` (flagi czytane z `compose.yaml` i sprawdzane na uruchomionym kontenerze). Lokalnie (AMD64, Docker): wdrożeniowy test dymny i instalacja Studio przechodzą; Live Preview uruchamia się i zatrzymuje w utwardzonym Studio. CI: `runtime-image` uruchamia oba testy dymne.

Ograniczenia, przez które SEC-06 pozostaje częściowe/otwarte:
- brak testu na fizycznym Raspberry Pi (ARM64 sprawdzany tylko w emulacji QEMU w CI);
- brak limitów pamięci dla PostgreSQL i Studio, bo nie zostały zmierzone. Limit Runtime także nie jest zmierzony na Pi;
- brak polityki ruchu wychodzącego (egress): Studio działa z `network_mode: host`, a Runtime i PostgreSQL nie mają ograniczeń sieci wychodzącej;
- zestaw capabilities PostgreSQL zależy od obrazu `postgres:16` przypiętego digestem; zmiana obrazu wymaga powtórzenia testu dymnego.

### Stan zdrowia po nieudanym wdrożeniu lub rollbacku (PR #215, częściowe)

Stan przed zmianą: gdy nowe wdrożenie albo rollback nie przechodził health checku, manager przywracał poprzedni Runtime, ale w rejestrze zostawał stary wynik kontroli aktywnej wersji. Panel mógł więc pokazywać `healthy` dla Runtime, który nie wrócił, albo stary wynik dla Runtime, który wrócił.

Zmiana (`backend/studio/deployments.py`, `_record_recovery_health`):
- `healthy` jest zapisywane tylko wtedy, gdy przywrócony Runtime przeszedł health check;
- `unhealthy` jest zapisywane, gdy przywrócenie lub health check zawiódł;
- wynik jest zapisywany po zapisaniu nieudanej operacji, więc nie jest starszy od niej i Builder pokazuje go wprost, a nie jako „Niepotwierdzone”;
- jeśli zapis wyniku do rejestru się nie powiedzie, odpowiedź nadal niesie pierwotny błąd wdrożenia lub rollbacku. Stary wynik nie jest pokazywany jako aktualny: w katalogu danych powstaje znacznik `health-unconfirmed/<deployment_id>`, a `status()` zwraca `health: "unconfirmed"`, poprzedni wynik w `health_previous` i komunikat z prośbą o kontrolę zdrowia. Gdy nie da się zapisać nawet znacznika, stan jest trzymany w pamięci procesu. Jawna kontrola (`check_health`) albo udany zapis usuwa znacznik.

Testy: `backend/tests/test_deployment_failure_health.py` (11 testów, w tym kolejność zapisu zdrowia i błędu, atrapa Dockera i health checku): odzyskany i nieodzyskany Runtime po nieudanym wdrożeniu i rollbacku, błąd zapisu do rejestru pokazany jako `unconfirmed` z zachowaniem pierwotnego błędu, czyszczenie znacznika, wariant tylko w pamięci. Testy korzystają z fiksury `test_deployments`, więc w kontenerze uruchamianym jako root trzeba je wykonać jako zwykły użytkownik.

Ograniczenia:
- stan w pamięci (gdy nie da się zapisać znacznika) znika po restarcie Studio; wtedy do czasu kolejnej kontroli widoczny jest zapisany wcześniej wynik;
- przerwanie Studio w trakcie wdrożenia lub rollbacku (crash, restart) obsługuje osobny mechanizm, opisany niżej (PR #232, #235);
- nie było testu z prawdziwym Dockerem ani na Raspberry Pi.

### Odzyskiwanie po przerwanym wdrożeniu lub rollbacku (PR #232, #235, częściowe)

Stan przed zmianą: wdrożenie i rollback najpierw wstrzymują aktywny Runtime (wyłączają workflow i zatrzymują kontener), a dopiero potem uruchamiają kandydata. Jeśli proces Studio zatrzymał się w tym momencie, kandydat zostawał na zawsze w stanie `preparing`, aplikacja klienta była wyłączona, a plik prywatnych połączeń kandydata zostawał na dysku.

Zmiana (`backend/studio/deployments.py`, `recover_interrupted_operations`; uruchamiane w tle przy starcie Studio w `backend/studio/app.py`). Dla każdego wdrożenia w stanie `preparing`:
- usuwa znacznik aktywacji workflow kandydata i osobno zatrzymuje jego kontener (`stop`, bez `down -v`; wolumeny zostają). Błąd pierwszego kroku nie pomija drugiego;
- usuwa plik `runtime-secrets/integrations-<id>.json` kandydata;
- ponownie uruchamia aktywny Runtime (`up -d`, aktywacja workflow, health check);
- dopiero potem zapisuje kandydata jako `failed`, a następnie wynik kontroli aktywnego Runtime. Jeśli Studio padnie w trakcie odzyskiwania, kandydat nadal jest `preparing` i następny start powtarza kroki (są idempotentne);
- błędy trafiają do raportu i logu Studio; odzyskiwanie przechodzi do kolejnych wdrożeń.

Testy: `backend/tests/test_deployment_interrupted_recovery.py` (8 testów, atrapa Dockera, przerwanie przez `BaseException`): przerwane wdrożenie i rollback, aktywny Runtime, który nie wrócił, błąd zatrzymania kandydata, błąd usunięcia znacznika przy dalszym zatrzymaniu kontenera, ponowne przerwanie w trakcie odzyskiwania, usunięcie pliku połączeń tylko kandydata, odzyskiwanie przy starcie aplikacji Studio. Testy korzystają z fiksury `test_deployments`, więc w kontenerze jako root trzeba je uruchomić jako zwykły użytkownik.

Ograniczenia:
- zakłada jeden proces Studio na katalog danych (stan `preparing` innego procesu zostałby uznany za przerwany);
- wolumeny przerwanego kandydata zostają; ich usunięcie jest decyzją operatora;
- wynik jest widoczny w logu Studio i w stanie zdrowia, Builder nie pokazuje osobnego komunikatu;
- brak testu z prawdziwym Dockerem, na Raspberry Pi i ręcznego odbioru.

Pozostałe prace Etapu 12:

- Ta zmiana odcina API Buildera od aplikacji klienta, ale nie zastępuje pełnego audytu bezpieczeństwa, weryfikacji RBAC i izolacji klientów, cyklu życia tożsamości/sesji/tokenów ani przeglądu pozostałych ścieżek licencyjnych (np. wydawania i rotacji kluczy), wdrożeń oraz backupu poza bazą PostgreSQL (`BUSINESS_STUDIO_DATA_ROOT`, kopie poza serwerem, odzyskanie klucza age). Indywidualne konta i cykl życia tokenów (SEC-02) nie są częścią tej zmiany.
- Pełne testy Etapu 12, kontrola produkcyjna i kryteria odbioru z `MASTER_ROADMAP.md` pozostają otwarte; powyższy zakres jest częściowym utwardzeniem.
