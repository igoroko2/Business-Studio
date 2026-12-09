# Etap 10 — Integrations Hub & Automation

## Stan

Etap jest w toku. Stan `main` na 2026-12-09 to `9cbb68a` (PR #61). Na `origin` pozostają gałęzie `codex/stage-10-integration-registry`, `codex/stage-10-connection-manager`, `codex/stage-10-rest-connector`, `codex/stage-10-rest-runtime`, `codex/stage-10-webhooks`, `codex/stage-10-workflow-queue` i `codex/stage-10-email-connector`. Zawierają od 2 do 8 commitów poza `main`; nie było dla nich otwartych PR-ów przy ostatnim sprawdzeniu. Dopóki zmiany nie przejdą CI i nie zostaną scalone ręcznie, nie są częścią wydania.

Aktualny kandydat 10.7 pracuje na `codex/stage-10-data-transfer`, bazując bezpośrednio na `origin/main`. Obejmuje wymianę CSV/JSON w Runtime.

## Zakres kandydata 10.7 — CSV/JSON

- Runtime eksportuje CSV i JSON wyłącznie w zakresie READ bieżącej roli; zakres `own` filtruje dane po stronie API.
- Import wymaga jawnego mapowania kolumn, podglądu walidacji i osobnego potwierdzenia zapisu.
- Obsługiwane są maksymalnie 2 MiB i 500 rekordów w jednym imporcie oraz 10 000 w eksporcie. Eksport jest strumieniowany i pomija wewnętrzne pola właściciela oraz znaczniki czasu.
- Import odrzuca zduplikowane nagłówki/klucze, błędne typy, niedostępne rekordy relacji, naruszenia unikalności i niepoprawne mapowania. Dodanie całej paczki i wpisów audytu jest atomowe; konflikt bazy wycofuje całą transakcję.
- Podgląd wiąże plik i mapowanie skrótem SHA-256. Commit odmawia zapisu, gdy zawartość różni się od podglądu. Możliwe jest jawne, osobno potwierdzane uruchomienie workflow po imporcie; tryb licencji tylko do odczytu blokuje commit.
- CSV zabezpiecza eksportowane pola tekstowe przed formułami arkusza. Zmiana tekstu może być widoczna jako apostrof w surowym pliku CSV; to celowa ochrona eksportu.
- XLSX nie jest jeszcze obsługiwany. Nie ma też trwałego rejestru importów ani gwarancji idempotencji między osobnymi importami; powtórne dodanie rekordu bez unikalnego ograniczenia może utworzyć kolejny rekord.

## Weryfikacja lokalna

- Backend: **341 passed, 6 skipped**. Pięć testów wymaga lokalnej bazy PostgreSQL przez `TEST_DATABASE_URL`; jeden test backup/restore wymaga `pg_dump`/`pg_restore` albo `TEST_POSTGRES_DOCKER_CONTAINER`.
- Vitest: **260 passed** w 37 plikach.
- TypeScript: cztery projekty (`runtime-ui`, `builder`, `renderer`, `components`) zaliczone.
- Produkcyjne buildy Vite: Builder i Runtime UI zaliczone.
- Ruff i `git diff --check` zaliczone.
- Ostrzeżenia: deprecacje OpenTelemetry oraz Starlette/httpx.
- CI GitHub dla tego kandydata jeszcze nie uruchomiono. Nie wykonano ręcznego odbioru w przeglądarce ani testu na Raspberry Pi.

## Pozostałe prace etapu

1. Utworzyć PR CSV/JSON ręcznie i sprawdzić pełny GitHub Actions CI; nie scalać automatycznie.
2. Dodać XLSX z limitami pamięci, walidacją i testami bezpieczeństwa pliku.
3. Przejrzeć i zintegrować istniejące gałęzie rejestru integracji, Connection Managera, REST, webhooków, kolejki workflow i bezpiecznego sinka e-mail; testy muszą chronić sekrety i nie wysyłać prawdziwych wiadomości.
4. Dodać kalendarze tylko z dostępnym bezpiecznym środowiskiem testowym i uzasadnionym priorytetem.
5. Zbudować trwały scheduler z blokadami, retry/backoff, idempotency keys, timeoutem, heartbeatem, odzyskiwaniem zadań po awarii i dead-letter handling. Nie deklarować niezawodności opartej jedynie na obecnym wykonaniu workflow.
6. Dodać monitoring, logi z maskowaniem danych, widok historii i kontrolowane ponawianie.
7. Zweryfikować scenariusze importu/eksportu i integracji w syntetycznym Live Preview oraz ręcznie w UI.

## Kryteria zakończenia

- Rejestr i połączenia integracji mają stabilne, wersjonowane kontrakty, a sekrety nie trafiają do Blueprintu ani logów.
- REST i webhooki mają limity, timeouty, retry/idempotencję oraz ochronę SSRF/replay tam, gdzie dotyczy.
- CSV/XLSX/JSON mają podgląd, mapowanie, walidację, wykrywanie duplikatów, raport błędów i bezpieczny eksport.
- Scheduler przeżywa restart i chroni operacje biznesowe przed wielokrotnym wykonaniem.
- Testy CI, bezpieczeństwa i interfejsu przechodzą; ograniczenia, niewykonane testy na fizycznym Raspberry Pi i zależności środowiskowe są jawnie opisane.
- Działanie jest sprawdzone na danych syntetycznych. Żadne CCRM, Smart Home Registry, produkcyjne środowisko ani dane klientów nie są modyfikowane.
