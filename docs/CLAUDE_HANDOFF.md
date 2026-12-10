# Przekazanie do Claude — Business Studio (stan 2026-12-10)

Ten plik jest bieżącym punktem wejścia do pracy w repozytorium. Zawsze najpierw sprawdź świeży stan gałęzi main i GitHub; dokumenty historyczne mogły nie zostać jeszcze w całości zsynchronizowane z PR #117–#122.

## Zasady pracy

- Repozytorium: igoroko2/Business-Studio. Pracuj na nowych, izolowanych gałęziach opartych o aktualny main.
- Nie zmieniaj CCRM ani Smart Home Registry, ich baz, konfiguracji lub działających instalacji. Nie dodawaj zależności runtime.
- Nie używaj produkcyjnych danych. Do testów stosuj syntetyczne rekordy i izolowane bazy.
- Nie wdrażaj produkcyjnie, nie wykonuj nieodwracalnych migracji i nie scalaj PR. Twórz małe PR-y, domyślnie draft; Igor scala ręcznie.
- Nie używaj interaktywnej przeglądarki ani nie klikaj za użytkownika. Testy automatyczne headless są dozwolone, gdy są potrzebne.
- Uruchamiaj testy właściwe dla zmiany lokalnie; wymagane CI i PostgreSQL CI muszą przejść. Nie ukrywaj niepowodzeń ani skanerów.
- Przed kodem przeczytaj MASTER_ROADMAP.md, właściwy docs/stages/STAGE_NN.md, PROJECT_STATUS.md i odpowiednie pliki audytu. Oddziel wynik z kodu, testów, CI i odbioru ręcznego.
- SEC-02 (indywidualne konta, unikalny user_id, poprawny zakres own, cykl sesji/tokenów i audyt osoby) jest zarezerwowany dla Codex. Nie implementuj go równolegle. Ma być ukończony najpóźniej w etapie 12 i przed pierwszym wdrożeniem produkcyjnym.
- Nie uznawaj etapu za ukończony tylko dlatego, że istnieje endpoint, przycisk albo test pojedynczej ścieżki.

## Potwierdzony punkt bazowy

Stan po scaleniu PR #122, commit main 6c6a6857b43e20f603f8a474258aefe10c44c528:

- PR #117 oddzielił API Buildera od aplikacji Runtime/Preview.
- PR #118 dodał wykresy lejkowe.
- PR #119 poprawił bramki bezpieczeństwa dla ścieżki routowanej z root_path.
- PR #120 dodał headless E2E mini-CRM w Builderze i Live Preview.
- PR #121 poprawił dostępność klawiaturową i czytników ekranu App Shell/Inspectora.
- PR #122 sprawdził zaszyfrowany backup/restore na PostgreSQL 16 przez prawdziwy BackupManager i poprawił sprzątanie błędnych prób.
- PR-y #117–#122 są scalone. Wymagane kontrole GitHub Actions i PostgreSQL CI dla tych zmian przeszły. PR #122 nie potwierdza jeszcze backupu całego BUSINESS_STUDIO_DATA_ROOT, kopii poza urządzeniem, odzyskania klucza age ani fizycznego Raspberry Pi. Jego opis dokumentuje 4 błędy pełnego lokalnego suite na Linux/root, występujące również na bazowym main; nie utożsamiać ich z porażką CI.
- Nie ma podstaw, aby ogłosić ukończenie etapów 8–12 jako całości. Ostatnie PR-y są przyrostami z kilku etapów.

## Stan etapów — interpretuj z kodem i najnowszym CI

- Etap 8: kod obejmuje m.in. PR #120 (E2E mini-CRM) i #121 (dostępność). Nadal potrzebny jest odbiór ręczny przez Igora, pełny proces budowy CRM, Preview, zapis/ponowne otwarcie, role/workflow, wersjonowane wydanie, testowe wdrożenie i rollback oraz test na fizycznym Raspberry Pi. Automatyczny E2E nie zastępuje ręcznego odbioru.
- Etap 9: rejestr modułów, cykl życia, CRM i szablony są rozwijane przez wcześniejsze PR-y do #61. Zdalna gałąź codex/stage-9-template-pin-integrity ma 3 commity unikalne i jest 17 commitów za main (stan sprawdzenia 2026-12-10); nie scalaj jej wprost. Porównaj każdy commit z obecnym main, sprawdź czy nie jest już zastąpiony, przenieś tylko potrzebne zmiany na świeżą gałąź i uruchom testy.
- Etap 10: w main są kolejka workflow (PR #63), integracje i transfer plików z wcześniejszych PR-ów. Kolejka ma trwałe stany/retry/klucze idempotencji, lecz efekty zewnętrzne zależą od providera i nie ma gwarancji exactly-once. E-mail jest testowym sinkiem Live Preview, nie produkcyjnym SMTP. Kalendarze i część operacyjnego odbioru pozostają do oceny. ENG-04 jest częściowo rozwiązany, nie zamknięty tylko przez dokumentację.
- Etap 11: rozbudowany raportowanie i analityka jest w toku; PR #118 z wykresami lejkowymi jest w main. Starsze wpisy STAGE_11.md zawierają historyczne statusy otwartych PR-ów. Zaktualizuj status przez rzeczywisty main, sprawdź zakres raportów/eksportów/harmonogramów i wymagane CI; nie zakładaj, że historyczny numer podetapu nadal jest bieżący.
- Etap 12: rozpoczęto częściowy hardening; PR #117, #119 i #122 są w main. Wciąż potrzebne są audyt całego produktu, SEC-02, kopia stanu sterującego i sekretów, kopia poza urządzeniem, odzyskanie klucza, odtwarzanie całego wdrożenia, analiza uprawnień, monitoring i test na urządzeniu. Backup jednej bazy nie spełnia pełnych kryteriów DR.
- Etapy 13–15 są przyszłą roadmapą. Pilot ma używać danych syntetycznych; żadnego rzeczywistego wdrożenia lub importu danych klienta bez osobnej zgody Igora.
- Przekazana ankieta Netlify jest tylko statycznym formularzem w index.html; stan zapisuje w localStorage, nie ma API ani ścieżki importu. Szczegóły bezpiecznego pomysłu są w docs/PRODUCT_INTAKE_PROPOSAL.md.

## Najbliższe, niezależne zadania dla dwóch agentów Claude

### Agent A — kandydat 9.x: integralność przypięć szablonów/modułów

Sprawdź zdalną gałąź codex/stage-9-template-pin-integrity w porównaniu z aktualnym main. Nie rebase’uj ani nie force-pushuj oryginalnej gałęzi. Oceń każdy z 3 unikalnych commitów i 6 zmienionych plików pod kątem tego, co już wprowadzono w PR #59–#61 i późniejszych zmianach. Jeśli nadal istnieje luka, utwórz świeżą gałąź od main, przenieś tylko niezbędny minimalny patch, dodaj test regresyjny, uruchom testy pakietów szablonów/cyklu życia, Ruff, frontend/typecheck jeśli dotyczy, i otwórz mały draft PR. Jeśli patch jest już zbędny albo niebezpieczny, zwróć raport bez PR.

### Agent B — Etap 8: zamknięcie brakującego pokrycia E2E

Przeczytaj kryteria Etapu 8 oraz aktualny test Playwright z PR #120. Wybierz jeden istotny przepływ z akceptacji, którego ten test faktycznie jeszcze nie sprawdza; nie duplikuj istniejącego CRUD. Najpierw zmapuj brak do endpointów i UI. Dodaj jeden syntetyczny, izolowany scenariusz E2E przez rzeczywisty Builder/Live Preview, najlepiej zapis szkicu i ponowne otwarcie lub inne potwierdzone kryterium brakujące w obecnym teście. Nie twórz fikcyjnych kont ani obchodzenia SEC-02. Uruchom E2E, typecheck, frontend suite i build; otwórz mały draft PR. Jeśli brak bezpiecznego niezależnego scenariusza, zgłoś dowody zamiast zmieniać kod.

### Gotowe polecenia

Agent A:

> Pracujesz wyłącznie w repozytorium Business-Studio. Wykonaj zadanie „kandydat 9.x” z docs/CLAUDE_HANDOFF.md. Najpierw pobierz aktualny main, porównaj zdalną gałąź codex/stage-9-template-pin-integrity commit po commicie i sprawdź, czy zmiany nie są już zastąpione. Nie modyfikuj oryginalnej gałęzi; tylko jeśli patch pozostaje potrzebny, utwórz świeżą gałąź, dodaj test, uruchom adekwatne testy lokalne i otwórz draft PR. Nie scalaj. Przestrzegaj wszystkich zasad handoffu; SEC-02 jest zarezerwowany dla Codex.

Agent B:

> Pracujesz wyłącznie w repozytorium Business-Studio. Wykonaj zadanie „Etap 8” z docs/CLAUDE_HANDOFF.md. Porównaj aktualne kryteria STAGE_08.md z headless testem Playwright dodanym w PR #120. Dodaj najwyżej jeden nowy, syntetyczny E2E dla potwierdzonej luki; nie duplikuj CRUD i nie obchodź SEC-02. Uruchom E2E, typecheck, testy frontendowe i build, otwórz mały draft PR i nie scalaj. Jeśli kryteria wymagają ręcznego kliknięcia, pozostaw je Igorowi.

## Wymagania przed przekazaniem pracy

Każdy agent podaje: gałąź i PR, dokładny zakres, pliki, komendy i wyniki testów, wyniki CI, ograniczenia i następny krok. Nie scalać PR-ów automatycznie.
