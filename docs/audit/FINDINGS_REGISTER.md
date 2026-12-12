# Rejestr ustaleń — ponowny audyt Business Studio, etapy 1–7

Baza przeglądu: main po PR #27, commit 45327e6b397e6d773f8076d47be77b55fc888b64 (2026-12-08).

**Stan audytu (2026-12-12, `main` po PR #311):** bazowe przeglądy etapów 1–7 w tym rejestrze pochodzą z `main` po PR #27; dynamiczne wiersze SEC-02/ENG-04/PERF-03 niżej zostały skorygowane po zmianach do #311. Pozostałe findingi są kandydatami z poprzednich przeglądów, nie pełnym audytem aktualnego kodu; przed wdrożeniem lub zamknięciem findingu sprawdź obecny kod i testy. Dawne notatki poniżej tabeli są historyczne. Bieżący status etapów: [`docs/PROJECT_STATUS.md`](../PROJECT_STATUS.md); aktywna kolejka: GitHub [#229](https://github.com/igoroko2/Business-Studio/issues/229).
Pełne uzasadnienie, zakres i testy: [STAGES_1_7_REAUDIT.md](STAGES_1_7_REAUDIT.md).

Historyczna notatka (stan z PR #28–#39): PR #39 CI i PostgreSQL integration przeszły; wzmianka o kandydacie 8.4 nie jest aktywnym zadaniem.
SEC-08 zamknięto po scaleniu PR #35; jego CI i PostgreSQL integration przeszły.

Historyczny zakres bazowy: OPS-01/#25, OPS-02/#26 i OPS-03/#27 scalone, a ich pierwotne CI przeszło. Szczegółowe i nowsze wyniki sprzętowe są w `PROJECT_STATUS.md`; nie używaj tej notatki jako bieżącego CI statusu.

## Skala i status

- P0 krytyczne, P1 wysokie, P2 średnie, P3 niskie.
- **Otwarte** wymaga implementacji lub dodatkowej weryfikacji.
- **Częściowe/mitigowane** oznacza, że naprawiono fragment ścieżki, ale nie całość.
- **Zamknięte** oznacza, że kod i testy potwierdzają naprawę opisanego scenariusza.

## Ustalenia

| ID | Sev | Etap | Ustalenie i bieżący status |
|---|---:|---:|---|
| SEC-01 | P1 | 4 | **Mitigowane:** walidator odrzuca role nieadministracyjne z DELETE own na encji będącej celem relacji cascade/set_null. Ograniczenie jest zachowawcze; nie znaleziono już opisanej konfiguracji omijającej zakres own. |
| SEC-02 | P2 | 6/7/12 | **Częściowa implementacja — nadal otwarte i blokuje produkcję.** `main` zawiera indywidualne konta/UUID, sesje, reset i zaproszenia, audyt, rotację/unieważnianie legacy tokenów, kontrolę zakresu dla nowych rekordów `own` i wyjątki per konto (PR-y do #271). Nie przypisuj historycznych rekordów ze wspólnego `user_id` automatycznie. Pozostają decyzja/inwentaryzacja danych historycznych i legacy integracji oraz izolowane testy migracji, rollout/rollback i odzyskiwania. Stare wyniki CI z PR #150 nie opisują bieżącego zestawu. Wymagania i ograniczenia: `CODEX_HANDOFF.md`, `SEC-02_RUNTIME_AUTH.md`, `SEC-02_LEGACY_TOKEN_INVENTORY.md`. |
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
| ENG-04 | P3 | 5/10 | **Częściowo zrealizowane, nie exactly-once:** trwała kolejka/outbox, stany, dzierżawy, retry/backoff, idempotency, recovery i kontrola skutku zewnętrznego są w `main` (#63, #155, #203, #222–#225); importowy dispatch po awarii uzupełniono w #310. Działania zewnętrzne bez jawnej idempotencji kończą się `unknown_effects` i nie są automatycznie ponawiane. Pozostają audyt operatora/manual retry (zależny od SEC-02), odbiór end-to-end, realny provider i test operacyjny na Pi. Nie twierdzić, że problem jest całkowicie zamknięty. Szczegóły: `docs/stages/STAGE_10.md`. |
| QUAL-01 | P3 | 7 | **Otwarte:** studio/deployments.py łączy rejestr wydań, backup, deployment i router; refaktoryzować przed dalszą rozbudową, nie jako warunek pilota. |
| QUAL-02 | P3 | 7 | **Częściowo:** od PR #188 nieudane zatrzymanie Runtime po nieudanym wdrożeniu lub rollbacku (`down`/`stop`, także z nieudaną dezaktywacją workflow) jest dopisywane do komunikatu błędu (`test_deployment_cleanup_errors.py`). Informacja trafia tylko do odpowiedzi API: bez pola w rejestrze wdrożeń i bez wpisu audytu. Pozostałe ścieżki recovery nie były ponownie audytowane. |
| QUAL-03 | P3 | 4/5 | **Częściowo:** nadal inicjalizuje tabelę logów przy list_runs; sprzątać przy okazji zmian workflow. |
| PERF-03 | P3 | 5/10 | **Pierwotny finding częściowo superseded:** kolejka/outbox Etapu 10 przenosi obsługiwane zdarzenia do trwałego wykonania poza ścieżką zapisu. Nie ma aktualnego pomiaru wydajności na Pi ani pełnej ponownej walidacji wszystkich wywołań synchronicznych; przed zamknięciem sprawdzić kod i pomiary. |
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
