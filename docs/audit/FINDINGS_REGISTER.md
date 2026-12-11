# Rejestr ustaleń — ponowny audyt Business Studio, etapy 1–7

Baza przeglądu: main po PR #27, commit 45327e6b397e6d773f8076d47be77b55fc888b64 (2026-12-08).

**Stan wierszy tabeli (2026-12-11, `main` po PR #225):** wiersze SEC-02, SEC-03, SEC-05, SEC-06, ENG-04 i QUAL-02 opisują stan po późniejszych PR-ach. Dwa akapity poniżej to historyczne notatki z serii #25–#39 (zawierają nieaktualnego „następnego kandydata 8.4” i stan ENG-04 po #63). Bieżący status etapów: [`docs/PROJECT_STATUS.md`](../PROJECT_STATUS.md).
Pełne uzasadnienie, zakres i testy: [STAGES_1_7_REAUDIT.md](STAGES_1_7_REAUDIT.md).

Status funkcjonalny zaktualizowano po PR #28–#39 na `main` (merge PR #39: `c6dbc59`). PR #39 CI i PostgreSQL integration przeszły; następny kandydat 8.4 dotyczy wyszukiwania i kolejności pól w Inspectorze.
SEC-08 zamknięto po scaleniu PR #35; jego CI i PostgreSQL integration przeszły.

Status PR-ów: OPS-01/#25, OPS-02/#26 i OPS-03/#27 scalone. Wszystkie trzy zestawy kontroli CI po PR #27 przeszły. Fizyczny Raspberry Pi 5 nie był testowany. SEC-02 pozostaje otwarty i blokuje produkcję; ENG-04 ma częściową implementację kolejki w PR #63, lecz wymaga dalszej weryfikacji; skany sekretów/obrazów pozostają otwarte.

## Skala i status

- P0 krytyczne, P1 wysokie, P2 średnie, P3 niskie.
- **Otwarte** wymaga implementacji lub dodatkowej weryfikacji.
- **Częściowe/mitigowane** oznacza, że naprawiono fragment ścieżki, ale nie całość.
- **Zamknięte** oznacza, że kod i testy potwierdzają naprawę opisanego scenariusza.

## Ustalenia

| ID | Sev | Etap | Ustalenie i bieżący status |
|---|---:|---:|---|
| SEC-01 | P1 | 4 | **Mitigowane:** walidator odrzuca role nieadministracyjne z DELETE own na encji będącej celem relacji cascade/set_null. Ograniczenie jest zachowawcze; nie znaleziono już opisanej konfiguracji omijającej zakres own. |
| SEC-02 | P2 | 6/7/12 | **Częściowa implementacja — nadal otwarte i blokuje produkcję:** PR #148 w `main` dodaje konta, unikalny UUID, sesje cookie/CSRF, endpointy administracyjne i bazowy audyt uwierzytelniania; PR #150 scala Runtime UI logowania, zaproszeń, zmiany/resetu hasła, sesji, kont i unieważniania tokenów. CI Linux PR #150 (backend, frontend, E2E, security scan, runtime image i PostgreSQL integration) przeszło. Pełny backend na Windows zakończył się wynikiem 611 passed, 23 skipped, 8 failed i 10 errors w testach zależnych od `icacls`/subprocess w sandboxie; Linux CI przeszło. Aktywne tokeny legacy dostają jednorazowe 90-dniowe okno wygaśnięcia od pierwszej migracji schematu; bootstrap nie unieważnia tokenu automatycznie, by zachować możliwość awaryjnego odzyskania. Stare rekordy `own` nie są przypisywane automatycznie. Pozostają jawna reguła migracji historycznych właścicieli, inwentaryzacja starych integracji i test rollout/odzyskiwania na izolowanej instalacji. Wymagania: `docs/audit/CODEX_HANDOFF.md`; szczegóły: `docs/audit/SEC-02_RUNTIME_AUTH.md`. |
| SEC-03 | P2 | 4/12 | **Mitigowane w Runtime, otwarte do CI i pełnego audytu:** Blueprinty nowe nadal odrzucają wykryte wzorce wykładnicze i wielomianowe od stopnia 3. Tylko wdrożony Runtime może przyjąć takie wzorce ze starszych wydań w trybie zgodności; każde dopasowanie wartości w Runtime używa `regex` z limitem 50 ms i limitem wejścia 1000 znaków. Test `test_legacy_redos_pattern_times_out_without_creating_record` sprawdza start aplikacji i brak zapisu. Przegląd wywołań w `backend` (2026-12-11) znalazł wyłącznie wzorzec Blueprintu jako konfigurowalny regex dopasowywany do wartości rekordu; pozostałe znalezione wywołania używają stałych wzorców. Od PR #196 pole `long_text` bez `max_length` ma domyślny limit 10 000 znaków (tyle co maksymalny `max_length` w Blueprincie); wcześniej przyjmowało tekst aż do limitu treści żądania 4 MiB. Istniejące dłuższe wartości pozostają, a częściowa edycja innych pól działa. Nie potwierdzono wspólnego limitu długości dla wszystkich tekstów wejściowych poza polami rekordów; globalny audyt limitów wejścia pozostaje otwarty. Przegląd źródeł nie zastępuje zielonego CI, fuzzingu ani pełnego audytu ReDoS. |
| DATA-01 | P2 | 4 | **Zamknięte dla opisanych limitów:** walidacja egzekwuje 255 znaków domyślnie, zakres int32 i maksymalną wartość dla Numeric(18,4); testy graniczne istnieją. PostgreSQL CI potwierdza migracje i constraints. |
| ENG-01 | P2 | 5 | **Częściowo mitigowane:** limit eventów zwraca wpis failed zamiast HTTP 500 po zapisie. Wcześniejsze kroki workflow nadal mogą zostać zapisane przed błędem; brak transakcyjności/outbox/retry powiązany z ENG-04. |
| OPS-01 | P2 | 1/4 | **Zamknięte PR #25:** osobny PostgreSQL 16 CI job testuje migracje, constraints, transakcje, współbieżność i backup/restore. |
| OPS-02 | P2 | 1 | **Zamknięte dla CI, częściowe dla sprzętu PR #26:** amd64/arm64 build i QEMU smoke. Test fizycznego Raspberry Pi 5 pozostaje niewykonany. |
| PERF-01 | P2 | 4 | **Zamknięte:** indeksy created_by i kolumn relacji tworzone przez schema planner. |
| PERF-02 | P2 | 5 | **Zamknięte dla limitów logu:** retencja czasowa i maksymalna liczba wierszy, czyszczenie okresowe. |
| SEC-04 | P3 | 6/7 | **Częściowo zamknięte:** PR #117 usunął API Studio (w tym `blueprint/schema` i `blueprint/validate`), OpenAPI i UI Buildera z wdrożonego Runtime i Preview; publiczne pozostają tylko `/healthz`, `/api/info` i `/api/components`. Wspólny limit treści żądania 4 MiB (`studio/body_limit.py`) obejmuje Builder, Runtime i Preview. Brak rate limitingu. |
| SEC-05 | P3 | 7 | **Częściowo zamknięte (Etap 12):** działania i nieudane próby klucza Deployment API trafiają do audytu `release_audit` (bez sekretów), a po 10 błędnych kluczach w 5 minut adres dostaje 429 — testy `test_deployment_api_audit.py`. Otwarte: jeden statyczny klucz bez rotacji i tożsamości operatora, licznik w pamięci procesu, brak retencji audytu. Dostęp do API musi pozostać w zaufanej sieci. |
| SEC-06 | P3 | 6/7 | **Częściowo mitigowane:** obrazy działają jako użytkownik nie-root. Generowany Compose ma częściowy hardening (Runtime: `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, limity pamięci i PID; PostgreSQL: `no-new-privileges`, limit PID). Od PR #192 obrazy bazowe (`node`, `python`, `postgres`) są przypięte digestem indeksu wieloarchitekturowego, a `test_image_pinning.py` pilnuje braku pływających tagów. PR #198 konfiguruje Dependabota do propozycji nowych digestów; pierwszy przebieg aktualizacji digestów nie został jeszcze zweryfikowany. PR #210: PostgreSQL ma `read_only` z `tmpfs`, `cap_drop: [ALL]` z `cap_add` tylko `CHOWN`, `DAC_OVERRIDE`, `SETGID`, `SETUID` (zmierzone: bez `DAC_OVERRIDE` restart nie działa) i rotację logów; kontener Studio ma `read_only`, `tmpfs /tmp`, `cap_drop: [ALL]`, `no-new-privileges` i rotację logów; testy dymne z prawdziwym Dockerem w CI. Nadal otwarte: brak testu na fizycznym Raspberry Pi 5 (ARM64 tylko w QEMU), brak zmierzonych limitów pamięci (PostgreSQL i Studio bez limitu, limit Runtime niezmierzony na Pi), brak polityki egress (Studio z `network_mode: host`), pełny przegląd hardeningu Compose. |
| SEC-07 | P3 | 4 | **Mitigowane w API i workflow:** brakujący i niedostępny cel relacji zwracają tę samą walidację; wspólną kontrolę egzekwuje `RecordStore`. |
| SEC-08 | P2 | 4/5 | **Zamknięte PR #35:** `RecordStore.create/update` walidują widoczność relacji w API i krokach workflow. Dodano regresje dla create/update workflow; lokalnie 207 passed/5 skipped, CI i PostgreSQL integration PR #35 — sukces. |
| ENG-02 | P3 | 2/5 | **Naprawione dla encji delete:** walidator sprawdza istnienie encji w delete_record; integracje nieznane hostowi są ostrzeżeniem, bo ich rejestr jest runtime-hostowy. |
| ENG-03 | P3 | 2/4 | **Zamknięte:** prefiks business_studio_ i nazwy pól systemowych są zarezerwowane w walidatorze. |
| ENG-04 | P3 | 5/10 | **Częściowo rozwiązane:** PR #63 wprowadził trwałą kolejkę, stany pending/running/completed/failed, dzierżawy, retry/backoff i klucze idempotencji zapisów; odzyskiwanie po awarii potwierdzono na SQLite i PostgreSQL (`test_workflow_crash_recovery.py`). Od PR #155 udane wywołania nie są powtarzane przy ponowieniu joba. Od PR #203 provider bez `workflow_retry_safe` (domyślnie akcje REST zmieniające dane i SMTP) jest wywoływany co najwyżej raz: wynik nieznany kończy job jako `failed` z `unknown_effects`, a ręczne ponowienie wymaga `confirm_unknown_effects: true`. PR #222: odpowiedź HTTP błędu po wysłaniu (także 4xx) to wynik nieznany, chyba że manifest wymieni status w `rest.not_performed_statuses`. PR #224: nieznany skutek omija `try_catch`, a spóźniony worker nie nadpisuje wyniku. SMTP (PR #223, #225): błąd połączenia, odmowa 4xx lub niepoprawne kodowanie danych logowania przed poleceniem `DATA` oznacza, że wiadomość nie została wysłana, więc kolejka może ponowić job; błąd po `DATA` to wynik nieznany. Cała wysyłka ma jeden łączny limit czasu. Nadal otwarte: audyt operatora ręcznego ponowienia (zależy od SEC-02), odbiór end-to-end i test na Raspberry Pi; nie obiecywać exactly-once. Szczegóły: `docs/stages/STAGE_10.md`, sekcja 10.1b. |
| QUAL-01 | P3 | 7 | **Otwarte:** studio/deployments.py łączy rejestr wydań, backup, deployment i router; refaktoryzować przed dalszą rozbudową, nie jako warunek pilota. |
| QUAL-02 | P3 | 7 | **Częściowo:** od PR #188 nieudane zatrzymanie Runtime po nieudanym wdrożeniu lub rollbacku (`down`/`stop`, także z nieudaną dezaktywacją workflow) jest dopisywane do komunikatu błędu (`test_deployment_cleanup_errors.py`). Informacja trafia tylko do odpowiedzi API: bez pola w rejestrze wdrożeń i bez wpisu audytu. Pozostałe ścieżki recovery nie były ponownie audytowane. |
| QUAL-03 | P3 | 4/5 | **Częściowo:** nadal inicjalizuje tabelę logów przy list_runs; sprzątać przy okazji zmian workflow. |
| PERF-03 | P3 | 5 | **Otwarte — etap 10:** eventowe workflow wykonują się synchronicznie w request po zapisie CRUD; ciężkie wykonanie blokuje żądanie, skutki wcześniejszych kroków pozostają. |
| PERF-04 | P3 | 7 | **Niezweryfikowana hipoteza:** zużycie pamięci przy wielu aplikacjach Compose nie zostało zmierzone na Pi 5. |
| OPS-03 | P3 | 1 | **Częściowo zrealizowane PR #27:** pinowane akcje, timeouty, minimalne uprawnienia, npm lockfile/npm ci, pip/npm audit raportują. Skany sekretów i obrazów oraz blokowanie nowych HIGH/CRITICAL nie są wdrożone. |
| BUILDER-01 | P1 | 3 | **Częściowo zamknięte:** PR #28–#35 dodały trwałe projekty, autosave, rewizje, przywracanie, archiwizację i routing. Publikowanie/wdrożenie nie jest jeszcze połączone z Builderem, a pełny odbiór pozostaje otwarty. |
| RUNTIME-01 | P1 | 4 | **Częściowo zamknięte PR #37–#39:** tabele Runtime mają serwerową paginację, wyszukiwanie, filtr, sortowanie, total i akcje edycji/usuwania przez chronione API. Wykresy i wskaźniki nadal bazują na pobranej stronie do 100 rekordów. PR #39 CI i PostgreSQL integration przeszły; pełny odbiór UI pozostaje otwarty.
| DOC-01 | P2 | 6 | **Zamknięte:** `docs/LICENCJE.md` opisuje format v2 i TrustStore zgodnie z bieżącym Runtime; testy formatu i walidacji licencji są w `backend/tests/test_licensing.py`. |

## Testy i ograniczenia

- PR #35: GitHub CI run #129 i PostgreSQL integration run #24 — sukces; SEC-08 jest scalony.
- PR #37: GitHub CI run #132 oraz PostgreSQL integration run #27 — sukces.
- Kandydat `codex/stage-8-table-ux`: Vitest **127 passed**; TypeScript, buildy Vite i Ruff — zaliczone przed końcowym sprawdzeniem limitu wyszukiwania; CI oczekuje na draft PR.
- Lokalny Ruff: sukces.
- Baza pierwotnego audytu po PR #27: 159 passed, 5 skipped, 2 deprecation warnings; skipped wymagały lokalnego PostgreSQL.
- Po PR #27: GitHub CI, PostgreSQL integration i multi-arch build na commit 45327e6 zakończone sukcesem.
- Frontend i Docker potwierdzone w GitHub Actions, nie lokalnie; lokalnie brak CLI npm/Docker.
- ARM64 testowane w QEMU, nie na fizycznym Raspberry Pi.
