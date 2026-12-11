# Status Business Studio

## Stan bieżący — po PR #272 (2026-12-11)

- **Bieżący `main`:** `42fb564` (scalenie PR #272), sprawdzone 2026-12-11 20:43 UTC przez GitHub API. Wszystkie PR-y do #237 włącznie oraz #271 i #272 są scalone do `main`; numery #238–#270 to issues. PR #205 (provider SMTP) trafił najpierw tylko do gałęzi stosu `codex/eng-04-external-effect-in-flight`; ten sam kod wszedł do `main` przez PR #223, a poprawki z przeglądu (#213) przez PR #225. Ten dokument nie prowadzi listy otwartych PR-ów: stan PR-ów i checków sprawdzaj bezpośrednio na GitHubie.
- **Żaden etap 8–15 nie jest formalnie ukończony.** Testy automatyczne (pytest, Vitest, headless Playwright) nie zastępują ręcznego odbioru UI ani testu na fizycznym Raspberry Pi 5. Nie wykonano wdrożenia produkcyjnego. Igor wykonał pierwsze ręczne kontrole Studio na fizycznym Pi (sekcja „Ręczne wyniki z fizycznego Raspberry Pi” niżej); nie obejmują one wdrożenia, rollbacku ani pełnego Live Preview na ARM64.
- **SEC-02 nadal blokuje produkcję** (szczegóły w tabeli Etapu 12 i w `docs/audit/FINDINGS_REGISTER.md`).
- **Etapy 8–15 są zatwierdzone do realizacji** (decyzja Igora). Osobna zgoda jest potrzebna tylko dla produkcji, prawdziwych danych, operacji destrukcyjnych, nowych kosztów i dużych decyzji architektonicznych.

### Status etapów

Legenda kolumn:
- **Kod w `main`** — funkcje scalone do `main`.
- **Testy automatyczne** — testy uruchamiane w CI (backend, PostgreSQL 16, Vitest, E2E headless).
- **Odbiór ręczny** — klikanie przez człowieka w przeglądarce.
- **Sprzęt** — fizyczny Raspberry Pi 5.

| Etap | Kod w `main` | Testy automatyczne | Odbiór ręczny | Sprzęt | Status |
| --- | --- | --- | --- | --- | --- |
| 8 — Builder i UI/UX | Strony i menu, Canvas, Inspector, bindingi formularzy i relacji z workflow (#154, #171, #184), Workflow Designer z historią i krokiem, który zawiódł (#174–#175), role, motyw i układ responsywny, walidacja przed publikacją, wydania oraz UI wdrożenia testowego, health checku i rollbacku (#142–#143); znacznik niepotwierdzonej kontroli zdrowia po nieudanej operacji (#206), od #220 wyświetlany jako „Niepotwierdzone” zamiast „Zdrowe”; po nieudanym wdrożeniu lub rollbacku Studio zapisuje kontrolę zdrowia przywróconego Runtime (#215) | E2E headless: mini-CRM CRUD (#120), role w Preview (#124, #132), workflow z przycisku, wyniki i domyślne wartości (#126, #128, #133, #153), historia błędu (#173, #178), walidacja przed publikacją (#135), publikacja wydania (#136), wdrożenie, health i rollback w symulowanym Deployment Managerze (#145), menu, motyw i telefon (#158), ładowanie projektów (#140, #164), pełny scenariusz mini-CRM z ponownym otwarciem (#204), stany błędu wdrożenia i rollbacku (#206, #220) | Częściowy (Igor, fizyczny Pi): Builder, tworzenie projektu, autosave, przełączanie projektów | Helper katalogu danych 8.7 i instrukcja są scalone (#151, #152); od #272 (issue #239) helper naprawia też istniejące katalogi do `10001:10001` i `0750`. Smoke ARM64 przez QEMU (#168) w CI. Na fizycznym Pi: `/healthz` i `/api/projects` HTTP 200, zmiana szkicu przetrwała restart kontenera; tryby katalogów sprzed #272 odbiegały od instrukcji (niżej), po #272 niesprawdzone | W toku. Do zrobienia: ręczny odbiór pozostałych kryteriów 1–8, ponowne sprawdzenie trybów po #272, wdrożenie i rollback na bezpiecznym celu testowym, ocena wizualna (celowo na koniec) |
| 9 — Moduły i szablony | Rejestr manifestów, instalacja, CRM referencyjny, szablony, import/eksport, cykl życia modułów (#53–#61, #125), szablony w oknie „Nowy projekt” (#159), rola Administrator jako pierwsza i domyślna w projekcie z szablonu CRM (#236; istniejących projektów nie migruje) | Backend i Vitest; E2E szablonu CRM (#159); E2E dezaktywacji i ponownej aktywacji modułu oraz izolacji stanu między projektami (#207); E2E projektu z szablonu CRM z rolą Administrator (#236, #233) | Częściowy (Igor, fizyczny Pi): projekt z szablonu CRM po #236 domyślnie pokazał Administratora, dodanie i zapis kontaktu oraz przyciski działały | Ten sam test ręczny na fizycznym Pi | W toku. Brak E2E konfiguracji modułu (manifesty CRM mają puste `configuration`), aktualizacji modułu i wdrożenia projektu z szablonu |
| 10 — Integracje i automatyzacja | Trwała kolejka workflow, REST, webhooki, harmonogramy; e-mail: testowy sink Live Preview (`backend/runtime/email_integrations.py`) i provider SMTP z allowlistą serwerów i weryfikowanym TLS, wywoływany co najwyżej raz (#205 przez #223); poprawki niezawodności ENG-04 i REST: #155, #163, #174, #177, #179, #181; skutki zewnętrzne o nieznanym wyniku wymagają potwierdzenia ponowienia (#203), także po odpowiedzi HTTP błędu po wysłaniu (#222); nieznany skutek omija `try_catch`, a spóźniony worker nie nadpisuje wyniku (#224); SMTP: ponawianie błędów przed dostarczeniem, wspólny deadline i poświadczenia ASCII (#225), instrukcja instalacji w `deploy/studio/README.md` (#227), semantyka w rejestrze ENG-04 (#234) | Backend, SQLite i PostgreSQL 16; SMTP tylko z lokalnym sinkiem TLS na loopbacku | Niewykonany | — | W toku. ENG-04 częściowe: bez exactly-once i bez audytu operatora (SEC-02). SMTP: brak testu z prawdziwym serwerem i na Pi; issue #230 (otwarte): limit czasu całej transakcji przy wielu operacjach i 4xx na `DATA` |
| 11 — BI i raporty | Agregacje po stronie serwera, porównanie okresów, wykresy (w tym lejkowy i kombinowany #147), metryki wyliczane (#187, #190), przedziały miesiąc/kwartał/rok w wykresach, raportach i eksporcie (#189, #191, #195, #197, #200), filtry globalne: zakres dat, enum, relacja i Tak/Nie (#201), raport grupowany, CSV, XLSX, druk z nagłówkiem, stopką i numeracją stron (#137), PDF po stronie serwera dla raportu i migawki przez API (#208, ADR-0008), dzienne harmonogramy z migawkami (#185) | E2E headless: pulpit, filtr i eksport (#156), zakres dat i porównanie (#180), harmonogram z migawką na prawdziwym schedulerze (#182), filtr relacji (#186), metryki wyliczane (#190), układ wykresu słupkowego (#194), przedziały dat w wykresach i raportach (#195, #197, #200), filtr Tak/Nie (#201), raport kwartalny z serią, sortowaniem i migawką (#209) | Niewykonany | Brak pomiaru wydajności na Pi | W toku. Przyciski „Pobierz PDF” raportu i migawki w Runtime UI są w `main` (#216, kontrakt w `docs/stages/STAGE_11.md` §11.6n; issues #214 i #218 zamknięte). Brakuje dostarczania raportów do odbiorców, szablonów raportów dziedzinowych i cache wyników |
| 12 — Hardening, bezpieczeństwo, operacje | Separacja API Runtime (#117), bramki ścieżek (#119), limity żądań (#134), SEC-03 (#138, #183, #196), SEC-05 (#139), backup i DR katalogu danych (#141, #165, #193), atomowe odtworzenie DATA_ROOT i kontrola odzyskania klucza age (#211), Compose i digesty obrazów (#146, #192, #198), najmniejsze uprawnienia PostgreSQL i kontenera Studio (#210), `/healthz` z bazą (#172), zgłaszanie błędów sprzątania wdrożenia (#188), tryb pliku przed końcowym fsync przy odtwarzaniu (#226), zdrowie Runtime po nieudanym wdrożeniu lub rollbacku (#215), odzyskiwanie wdrożeń i rollbacków przerwanych restartem Studio (#232, #235), dokumentacja DR i odzyskiwania (#228, #237), naprawa uprawnień istniejącego katalogu danych (#272) | Backend, PostgreSQL 16, smoke Docker i ARM64 przez QEMU, testy auth w przeglądarce (#170) | Niewykonany | Brak | W toku. **SEC-02 częściowe i blokuje produkcję:** konta, sesje, rotacja tokenów i audyt są w kodzie (#148, #150, #157, #160, #162, #166, #169), a #271 dodaje wyjątki uprawnień per konto i ponowną autoryzację trwałych workflow i raportów; nie zamyka SEC-02. Do zrobienia: inwentaryzacja konsumentów legacy tokenów, decyzja o rekordach historycznych, ręczny odbiór i pełne ćwiczenie rollout/rollback |
| 13–15 — Pilot, Client Management Center, dojrzałość | Lista zadań i kryteriów w `STAGE_13.md`–`STAGE_15.md` (#219); rozpoczęto 13.1 | E2E pierwszego wycinka pilotażu z szablonu CRM (#233); reszta nie rozpoczęta | — | — | Zatwierdzone do realizacji; start zależy od spełnienia zależności technicznych z Etapów 8–12 (m.in. SEC-02 przed pracą z prawdziwymi użytkownikami) |

### Ręczne wyniki z fizycznego Raspberry Pi (Igor, 2026-12-11)

Źródło: komentarze Igora w issue #238. Zapis obejmuje tylko zgłoszone kontrole.

- Potwierdzone: `GET /healthz` i `GET /api/projects` zwróciły HTTP 200; Builder się uruchamia; szablon startowego CRM jest dostępny; można utworzyć projekt; autosave działa; przełączanie projektów zachowuje zmiany.
- Po usunięciu przycisku i restarcie kontenera Studio zmiana pozostała zapisana. Nie dotyczy to restartu hosta, kopii i odtwarzania ani wdrożenia i rollbacku.
- Projekt utworzony z szablonu CRM po #236 domyślnie pokazał Administratora; dodanie i zapis kontaktu oraz przyciski działały. Nie dotyczy to wszystkich ról ani workflow.
- Istniejąca konfiguracja Live Preview działa; nie regenerować klucza ani nie zmieniać `.env` i Tailscale. Pełny przepływ workflow/CRUD w Live Preview na ARM64 nie został zgłoszony.
- Uprawnienia: właścicielem obu katalogów jest `10001:10001`, ale w chwili sprawdzenia (przed #272) `/var/lib/business-studio` miał tryb `0700`, a `previews` `0755`, podczas gdy instrukcja opisuje `0750` dla obu. Usługi odpowiadały poprawnie. Issue #239 zamknął PR #272 (helper naprawia istniejące katalogi); na Pi nie sprawdzono ponownie trybów po #272.
- Niepotwierdzone: rzeczywiste wdrożenie i rollback przez Deployment Manager na bezpiecznym celu testowym. Ocena wizualna frontendu jest celowo odłożona na koniec i nie jest bieżącym blokerem.

### PR-y scalone po #224 (2026-12-11)

- #215 — zdrowie Runtime po nieudanym wdrożeniu lub rollbacku (Etap 12);
- #216 — przyciski „Pobierz PDF” raportu i migawki w Runtime UI (Etap 11);
- #225 — SMTP (#213): ponawianie przed dostarczeniem, wspólny deadline, poświadczenia ASCII (Etap 10);
- #226 — tryb pliku przed końcowym fsync przy odtwarzaniu DATA_ROOT (Etap 12);
- #227 — poprzednia wersja tego dokumentu i instrukcja SMTP;
- #228 — dokumentacja odtwarzania DATA_ROOT i odzyskania klucza (Etap 12);
- #232 i #235 — odzyskiwanie wdrożeń i rollbacków przerwanych restartem Studio (Etap 12);
- #233 — E2E pierwszego wycinka pilotażu z szablonu CRM (Etap 13.1);
- #234 — semantyka ponowień SMTP w wierszu ENG-04 rejestru ustaleń;
- #236 — rola Administrator jako pierwsza i domyślna w projekcie z szablonu (Etap 9);
- #237 — dokumentacja odzyskiwania po przerwanym wdrożeniu (Etap 12);
- #271 — SEC-02: wyjątki uprawnień per konto (Codex; SEC-02 pozostaje otwarte);
- #272 — naprawa uprawnień istniejącego katalogu danych (Etap 8.7, issue #239).

### PR-y scalone po #209 (2026-12-11)

Numery #212–#214, #218 i #221 to issues, nie PR-y. #215, #216, #225 i #226 były otwarte w chwili tej aktualizacji.

- #210 — SEC-06: najmniejsze uprawnienia PostgreSQL i kontenera Studio (Etap 12);
- #211 — DR: atomowe odtworzenie DATA_ROOT i kontrola odzyskania klucza age (Etap 12);
- #217 — statusy kryteriów etapów 8, 9 i 11 oraz poprzednia wersja tego dokumentu;
- #219 — plan etapów 13–15 (bez implementacji);
- #220 — „Niepotwierdzone” zamiast „Zdrowe” po nieudanej operacji (Etap 8, poprawka do #206);
- #222 — ENG-04: odpowiedź HTTP błędu po wysłaniu (także 4xx) oznacza wynik nieznany;
- #223 — provider SMTP w `main` (ten sam kod co #205);
- #224 — ENG-04 (#212): nieznany skutek omija `try_catch`, spóźniony worker nie nadpisuje wyniku.

### PR-y #201–#209 (2026-12-11)

- #201 — filtr globalny Tak/Nie (Etap 11);
- #202 — poprzednia wersja tego dokumentu;
- #203 — ENG-04: skutki zewnętrzne o nieznanym wyniku (Etap 10);
- #204 — E2E pełnego scenariusza mini-CRM (Etap 8);
- #205 — SMTP: scalony do gałęzi stosu, nie do `main`; do `main` trafił przez #223;
- #206 — stany błędu wdrożenia testowego i rollbacku (Etap 8);
- #207 — E2E cyklu życia modułu i izolacji projektów (Etap 9);
- #208 — PDF po stronie serwera (Etap 11, ADR-0008);
- #209 — E2E raportu kwartalnego z serią, sortowaniem i migawką (Etap 11).

### PR-y #176–#200 (wszystkie scalone 2026-12-11)

- **Etap 8:**
  - #178 E2E kroku, który zawiódł;
  - #184 wartości domyślne relacji z wyników workflow;
  - #194 naprawa wykresu słupkowego, który zasłaniał stronę, i nowego wykresu, który blokował start Live Preview.
- **Etap 10 / ENG-04:**
  - #177 kroki odrzucone przed wykonaniem nie są oznaczane jako `failed`;
  - #179 worker bez dzierżawy nie wywołuje kolejnych integracji;
  - #181 ponawianie jobów REST przy nieosiągalnym providerze.
- **Etap 11:**
  - #180, #182, #186 — E2E zakresu dat, harmonogramu i filtra relacji;
  - #185 `lost_lease` raportów zaplanowanych;
  - #187 i #190 — metryki wyliczane (API i UI);
  - #189, #191, #195, #197, #200 — przedziały miesiąc/kwartał/rok z polskimi etykietami.
- **Etap 12:**
  - #183 i #196 — SEC-03: limit regex i domyślny limit `long_text`;
  - #188 — QUAL-02: zgłaszanie niezatrzymanego Runtime;
  - #192 i #198 — SEC-06: digesty obrazów i Dependabot;
  - #193 — retencja kopii nie usuwa plików spoza katalogu kopii.
- **Dokumentacja:** #176 (poprzednia wersja tego dokumentu) i #199 (SEC-03 i SEC-06 w rejestrze ustaleń oraz `STAGE_12.md`).

Szczegóły etapów: `docs/stages/STAGE_08.md`–`STAGE_12.md`. Kontekst SEC-02 i przekazania prac: `docs/audit/CODEX_HANDOFF.md`, `docs/audit/SEC-02_RUNTIME_AUTH.md`, `docs/CLAUDE_HANDOFF.md`. Ankieta startowa klienta: `docs/PRODUCT_INTAKE_PROPOSAL.md`.

## Historyczny dziennik postępu (wpisy poniżej mogą poprzedzać scalone PR)

Wpisy w dzienniku są zapisem stanu z chwili ich sporządzenia, nie aktualnym statusem. Przy rozbieżności obowiązuje sekcja „Stan bieżący” powyżej oraz świeży `origin/main`.

- **Stan na:** 2026-12-10.
- **Etap:** 11 — Business Intelligence & Reporting (w toku; bez deklarowania ukończenia Etapu 10).
- **Podetap:** 11.4g — wykres lejkowy zaimplementowany i wypchnięty na `codex/stage-11-funnel-chart`; lokalne testy, typechecki i buildy przeszły. PR trzeba utworzyć ręcznie; Etap 11 pozostaje w toku.
- **Ostatni PR promujący zmiany do `main`:** #116 — globalne filtry raportów i dashboardów po relacjach.
- **`origin/main`:** `8a67494f64f8377520ca6596cb59ee5119c7b927` po scaleniu PR #116.
- **PR #75–#78:** scalone kolejno do gałęzi bazowych stosu; później promowane do `main` przez PR #79–#82.
- **PR #79–#82:** scalone kolejno do `main` (REST Connector, REST Runtime, Webhooks, Email), każdy z GitHub Actions **5/5**.
- **PR #83:** scalony do `main`; agregacje server-side, autoryzacja `own`, poprawne KPI/wykresy i ograniczenie pobieranych danych. GitHub CI **5/5**.
- **PR #84:** scalony do `main`; dodaje wielokrotne typowane filtry analityczne bez SQL w Blueprint/API. GitHub CI **5/5**.
- **PR #85:** scalony do `main`; dodaje wizualny Inspector filtrów dla KPI/wykresów oraz walidację Blueprint. GitHub CI **5/5**.
- **PR #86 / 11.3a:** scalony do `main` przed #87; porównuje metryki w jednym zapytaniu SQL z filtrami, `own`, strefą IANA i dokładnym wynikiem dziesiętnym. CI/PostgreSQL CI przeszły **5/5**.
- **PR #87 / 11.3b:** [PR](https://github.com/igoroko2/Business-Studio/pull/87) scalony do `main` (merge commit `44335ad`); dodaje konfigurację porównania w Inspectorze i renderowanie trendu KPI. GitHub CI i PostgreSQL CI przeszły **5/5** na commicie `f86ff07`. Lokalna weryfikacja historyczna: backend **453 passed, 6 skipped**, Vitest **281 passed**, TypeScript czterech projektów, buildy UI, Ruff i `git diff --check` zaliczone. Lokalne Vite/Vitest nie odpowiadały wtedy lockfile; CI użyło wersji z lockfile.
- **PR #107–#108:** scalone do `main` 2026-12-10; #107 promuje wcześniejszy stos zmian raportowych, a #108 zapisuje i waliduje globalny filtr enum dla harmonogramu.
- **Weryfikacja 11.1 (lokalna, po aktualizacji z `main` przez PR #82):** backend **427 passed, 6 skipped**, Vitest **271 passed**, TypeScript wszystkich czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check` i `git diff --check` zaliczone. PostgreSQL CI dla PR #83 przeszło; ostrzeżenia: OpenTelemetry i Starlette/httpx.
- **PR #71:** został scalony do gałęzi harmonogramu; monitoring trafił do `main` przez PR #73.
- **PR #72:** scalony do `main` merge commitem `c859345`; lokalnie backend XLSX **14 passed**, Runtime UI **5 passed**, TypeScript Runtime UI, Ruff i `pip check` zaliczone.
- **PR #73:** monitoring #71 scalony do `main` (merge commit `155c0e9`); pełny backend **371 passed, 6 skipped**, Vitest **263 passed**, TypeScript czterech projektów, Ruff i GitHub Actions **5/5** zaliczone.
- **PR #74:** scalony do `main`; późniejsze zmiany konektorów trafiły przez promocje #79–#82.
- **PR #75:** REST Connector na bazie #74; testy connection/REST/integration **41 passed**, Builder **14 passed**, GitHub Actions **5/5**.
- **PR #76:** REST Runtime na bazie #75; testy connection/REST/runtime **118 passed**, GitHub Actions **5/5**.
- **PR #77:** Webhooks na bazie #76; pełny backend **415 passed, 6 skipped**, Vitest **268 passed**, oba buildy UI i GitHub Actions **5/5**.
- **PR #78:** Email na bazie #77; pełny backend **425 passed, 6 skipped**, Vitest **269 passed**, oba buildy UI i GitHub Actions **5/5**; pominięte PostgreSQL testy przeszły w CI.
- **Weryfikacja lokalna stosu 10:** rejestr **12 backend + 10 Builder**, Connection Manager **11 backend + 12 Builder**, REST Connector **36 backend + 12 Builder**, REST Runtime **47 backend**, webhooki **19 backend + 15 Builder**, e-mail **10 backend + 12 Builder**, scheduler **4 testy harmonogramu + 9 Builder**; Ruff zaliczony na każdej gałęzi.
- **Etap 10.7:** PR #72 jest w `main`; testy transferu XLSX: backend **14 passed**, Runtime UI **5 passed**, TypeScript Runtime UI, Ruff i `pip check` zaliczone.
- **Etap 9:** kod do PR #61 jest w `main`. Pozostają ręczny odbiór Buildera/Runtime Preview i sprawdzenie urządzeń docelowych. SEC-02 nadal wymaga indywidualnych kont, `user_id`, cyklu życia sesji/tokenów i audytu per użytkownik przed produkcją.
- **Etap 8:** PR #28–#52 są scalone. Odbiór formalny pozostaje otwarty: syntetyczny scenariusz mini-CRM, Runtime Preview, kontrolowane wydanie/wdrożenie/rollback, odbiór UI i test na fizycznym Raspberry Pi.
- **Gałąź 9.5:** `codex/stage-9-template-library`, wypchnięta do `origin`; commit implementacji `330b1f2`.
- **Weryfikacja 9.5:** backend **268 passed, 5 skipped** (pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL); Vitest **210 passed**; TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff i `git diff --check` — zaliczone. Pozostają ostrzeżenia OpenTelemetry, Starlette/httpx i Vite CJS API. Nie było CI ani wizualnego odbioru przeglądarkowego.
- **Weryfikacja 9.6:** backend **282 passed, 5 skipped** (pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL); Vitest **214 passed**; TypeScript wszystkich czterech projektów, produkcyjne buildy Buildera i Runtime UI, Ruff oraz `git diff --check` — zaliczone. Pozostają ostrzeżenia deprecacyjne OpenTelemetry, Starlette/httpx i Vite CJS API. To testy lokalne; nie było CI ani ręcznego odbioru przeglądarkowego.
- **Weryfikacja 9.7 + poprawka Dot:** backend **317 passed, 5 skipped**; pominięte testy wymagają PostgreSQL. Vitest **248 passed** w 36 plikach; TypeScript Buildera; buildy Buildera i Runtime UI — zaliczone. GitHub CI nie uruchomiono dla stosu.
- **Weryfikacja 9.8 po polach tagów (lokalna):** `pytest backend/tests -q` — **315 passed, 5 skipped**; pominięte testy wymagają PostgreSQL przez `TEST_DATABASE_URL`. Vitest **226 passed** w 30 plikach; TypeScript wszystkich czterech projektów; buildy Buildera i Runtime UI; `ruff check backend` oraz `git diff --check` — zaliczone. Ostrzeżenia: OpenTelemetry i Starlette/httpx deprecations, Vite CJS API. PostgreSQL CI i ręczny odbiór UI pozostają niewykonane.
- **9.8 — audyt zmian:** Runtime zapisuje `created`/`updated`/`deleted` atomowo z CRUD, także dla zmian workflow; historia wymaga READ dla encji i respektuje `own`, w tym po usunięciu rekordu. Tabele Runtime pokazują panel historii. Migawki większe łącznie niż 64 KiB są jawnie oznaczane jako niekompletne. `user_id` pozostaje bieżącym identyfikatorem principal z ograniczeniami SEC-02; to nie jest pełna identyfikacja osoby ani audyt odporny na modyfikację. Retencja nadal nie jest określona.
- **9.7 — stan scalony:** aktywacja/dezaktywacja i bezpieczne odłączenie modułów są w `main` przez PR #60. Zapisany szkic nadal chroni dostosowane strony, pola, etykiety, właściwości encji, kolejność i wkłady ról/workflow; odłączenie i dezaktywacja nie usuwają tabel ani danych. Ustawienia modułów bez mapowania komponentu pozostają nieskuteczną konfiguracją i Builder pokazuje to ograniczenie.
- **Ownership wkładów 9.7:** nowe instalacje i projekty z szablonu zapisują identyfikatory encji, stron, ról i workflow z manifestu; aktualizacja addytywna odświeża inwentarz. Stare piny zachowują `contributions: null`, co blokuje zmianę stanu modułu.
- **PR #58 (9.6 + część 9.7):** scalony do `main`. PR opisywał import/eksport szablonów i cykl życia modułów w szkicu; Runtime activation/deactivation pozostaje osobną zmianą.
- **PR-y 9.7–9.8:** PR #59 (fix Dot), #60 (aktywacja Runtime), #61 (CRM/audyt) scalone w tej kolejności do `main`.
- **CRM — tagi 9.8:** commit `b28a940` dodaje dokładny, niewrażliwy na wielkość liter filtr członkostwa w tagach w Blueprint, Runtime (SQLite/PostgreSQL), Inspectorze Buildera i dokumentacji; sortowanie po tagach pozostaje wyłączone. Pełny backend: **330 passed, 6 skipped**; pominięte testy wymagają `TEST_DATABASE_URL` dla PostgreSQL. Pełny Vitest: **255 passed** w 36 plikach; TypeScript czterech projektów, buildy Buildera/Runtime UI i Ruff — zaliczone. Pełny suite wymaga lokalnych socketów TestClient na Windows, więc uruchomiono go poza sandboxem. Nie ma jeszcze CI ani ręcznego odbioru.
- **CRM — oś aktywności i pola własne 9.8 (lokalnie zweryfikowane):** nowy manifest `1.3.0` dodaje na stronie kontaktów oś opartą o `crm_activity`; wybór kontaktu jest wymagany, rekordy są filtrowane po stronie Runtime i sortowane malejąco po `due_at`. Wspólna właściwość `filter_required` blokuje nieprzefiltrowane wyniki i jest walidowana w Blueprint. Test syntetycznego Preview sprawdza własne pole `industry_segment` od zapisu i ponownego odczytu szkicu po CRUD Runtime. Po synchronizacji z gałęzią 9.7 backend: **329 passed, 5 skipped**, Vitest **253 passed**, TypeScript czterech projektów, buildy obu UI, Ruff i `git diff --check` zaliczone. Pięć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`; PostgreSQL CI i ręczny odbiór UI pozostają otwarte.
- **Poprawka Dot — stan panelu Moduły:** PR #59 jest scalony. Stan formularzy i planów resetuje się po zmianie projektu przez klucz projektu; test sprawdza różne klucze dla projektów A/B i braku projektu.
- **PR-y 9.3–9.6:** PR #53–#56 zostały scalone do `main`; PR #58 połączył sprawdzone prace 9.6 i część 9.7. Wcześniejsze próby tworzenia PR przez connector zwracały 403, ale ten problem nie blokuje już tych scalonych zmian.
- **Weryfikacja lokalna Etapu 9.4:** backend **264 passed, 5 skipped** (PostgreSQL wymaga `TEST_DATABASE_URL`); Vitest **207 passed**; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff i `git diff --check` — zaliczone. Test CRM uruchomił prawdziwy worker Preview i użył syntetycznych rekordów. Zostały ostrzeżenia OpenTelemetry, Starlette/httpx i Vite CJS API. Ręczny odbiór przeglądarkowy pozostaje niewykonany zgodnie z Twoją prośbą.
- **GitHub:** PR #53 (rejestr modułów/instalacja), #54 (CRM referencyjny), #55 (biblioteka szablonów), #56 (import/eksport) i #57–#58 (cykl życia/integrowanie zmian) są scalone. Connector GitHub nie ma uprawnień do tworzenia PR; lokalne `gh` z dostępem repozytorium umożliwia ich obsługę.
- **Etap 8:** PR #28–#52 są scalone do `main`. Kod głównego zakresu jest w repozytorium, ale etap nie jest formalnie ukończony: pozostają pełne testy użytkowe przepływu budowy aplikacji CRM, test kontrolowanego wydania/wdrożenia/rollbacku, ręczny odbiór UI i weryfikacja na fizycznym Raspberry Pi. Nie deklarować ich jako wykonanych bez dowodów.
- **PR #43:** scalony do `main` merge commitem `11008df`; dodaje agregacje wykresów i renderowanie liniowe/kołowe we wspólnym rendererze.
- **PR #44:** scalony do `main` merge commitem `13ac34c`; dodaje kontrolę referencji przed usuwaniem encji i pól. Gałąź `codex/stage-8-schema-deletion-guard` może nadal pokazywać własne commity, bo scalony PR pochodził z gałęzi `...-pr`; porównaj zawartość przed usunięciem starej gałęzi.
- **PR #45:** scalony do `main` merge commitem `68bfc52`; dodaje wiązanie wyników rekordowych workflow z tabelami i wykresami.
- **PR #46–#48:** scalone do `main`; PR #49–#51 zostały włączone przez scalony PR #52.
- **PR #49–#52:** PR #52 scala gałąź `stage8/workflow-finish` do `main`, obejmując ukończone poprawki historii workflow i sterowania krokami.
- **PR #42:** scalony do `main` merge commitem `e4bbff1`; obsługuje daty ISO jako wyniki workflow i wartości początkowe pól formularza.
- **PR #41:** scalony do `main`; GitHub Actions CI `48168099603` oraz PostgreSQL integration `48168099650` zakończyły się sukcesem.
- **PR #41:** scalony do `main`; GitHub Actions CI `48168099603` oraz PostgreSQL integration `48168099650` zakończyły się sukcesem.
- **PR #37:** scalony 2026-12-08. CI #132 oraz PostgreSQL integration #27 przeszły.
- **PR #38:** scalony 2026-12-08; commit `813c42d` jest przodkiem `origin/main`. CI run `48109534088` oraz PostgreSQL integration run `48109534147` przeszły.
- **PR #39:** scalony 2026-12-08 do `c6dbc59`. CI run `48112753427` oraz PostgreSQL integration run `48112753418` przeszły; 5/5 kontroli zakończonych sukcesem.
- **PR #40:** scalony do `origin/main` commitem `99b3d61`. CI run `48163369265` (backend, frontend, runtime-image, security-scan) oraz PostgreSQL 16 run `48163369258` zakończyły się powodzeniem.
- **PR #36:** zamknięty przez użytkownika 2026-12-08; SEC-08 jest już w scalonym PR #35. PR #36 zawierał wyłącznie nieaktualne dokumenty i miał konflikt w `docs/PROJECT_STATUS.md`; nie scalać.
- **Roadmap źródłowy:** [MASTER_ROADMAP.md](MASTER_ROADMAP.md) — śledzona w repozytorium kopia zatwierdzonego planu etapów 8–15.
- **Zakres zatwierdzony przez użytkownika:** realizacja etapów 8–15 etapami.

Etapy 1–7 są wskazane jako ukończone w nadrzędnym planie użytkownika. Audyt potwierdził działanie podstawowego Runtime, Blueprintu, workflow backendowego, licencji, Live Preview i API Deployment Managera w zakresie objętym istniejącymi testami. Nie oznacza to jeszcze, że wszystkie te możliwości mają kompletny interfejs Buildera ani że wszystkie scenariusze produkcyjne zostały odebrane.

## Potwierdzone działanie

- Live Preview uruchamia rzeczywisty Runtime z odizolowaną bazą testową; zrzut użytkownika pokazuje wybór roli `admin` i komunikat o izolowanych danych.
- Tailscale na Raspberry Pi kieruje port `8444` do Buildera (`8770`), a `8445` do Preview (`8790`).
- Builder, Runtime i backend korzystają z App Blueprint; ten sam renderer obsługuje Canvas i Runtime.
- Backend ma testy modeli danych, workflow, licencjonowania, Preview i Deployment Managera.
- CI i PostgreSQL integration PR #35 zakończyły się powodzeniem (runy GitHub #129 i #24).

## Wyniki audytu bazowego

- Backend: `pytest -q` — **93 passed**.
- Frontend: Vitest — **57 passed** w 5 plikach.
- Typy TypeScript: komponenty, renderer, Builder i Runtime UI — wszystkie cztery komendy zakończone kodem 0.
- Ruff: `ruff check backend` — bez uwag.
- Lokalny TestClient: zbudowany Builder `200`, `/healthz` `200`, `/api/components` `200` i 9 definicji komponentów.
- GitHub Actions dla PR #10: backend, frontend i budowa obu obrazów Docker — zielone.
- Testy lokalne wykonano w Windows, Python 3.15.2. CI korzysta z Pythona 3.12.
- `act` i Docker CLI nie są dostępne w bieżącym środowisku PC. Nie uruchomiono testów Act ani testów na fizycznym Raspberry Pi w ramach tego audytu.
- Przeglądarki nie użyto zgodnie z wcześniejszą prośbą użytkownika. Ocenę wizualną oparto na przesłanych zrzutach oraz kodzie.

## Wyniki po wdrożeniu 8.1

- Backend: **102 passed**; pełny zestaw, w tym testy Preview i nowe testy API projektów.
- Frontend: **62 passed** w 6 plikach.
- TypeScript: wszystkie cztery pakiety zakończone kodem 0.
- Ruff: wszystkie kontrole przeszły.
- Vite: produkcyjne buildy Buildera i Runtime UI zakończone powodzeniem.
- Docker CLI i `act` nie są dostępne, dlatego nie zbudowano lokalnych obrazów i nie uruchomiono workflow przez Act.
- Testy backendu wymagają lokalnych loopback socketów; sandbox blokował `TestClient`, więc pełny `pytest` uruchomiono z dostępem do loopback. Próba w sandboxie wykazała dodatkowo brak katalogu domowego w okrojonym środowisku Preview; ścieżka rejestru jest teraz rozwiązywana leniwie, a testy Preview przechodzą.

## Wyniki po wdrożeniu 8.2

- Frontend: **65 testów passed** w 7 plikach.
- TypeScript: komponenty, renderer, Builder i Runtime UI — wszystkie cztery komendy zakończone kodem 0.
- Vite: produkcyjne buildy Buildera i Runtime UI — zakończone powodzeniem.
- Dodano tokeny Design Systemu, motyw Buildera, nawigację trzech działających narzędzi, skalowalne/zwijane panele, układ mobilny App Shell i puste widoki prowadzące do następnego kroku.
- Nie wykonano ręcznej kontroli wizualnej w przeglądarce zgodnie z wcześniejszą prośbą użytkownika.

## Weryfikacja bieżąca — podetapy 8.1–8.6

- Backend: **185 passed, 5 skipped** w `pytest backend/tests`. Pięć pominiętych testów wymagają `TEST_DATABASE_URL` wskazującego PostgreSQL; Preview i TestClient uruchomiono lokalnie z dostępem do loopback.
- Frontend: **104 passed** w Vitest po zmianach Workflow Designer.
- TypeScript: cztery projekty (components, renderer, Builder, Runtime UI) — bez diagnostyk.
- Buildy Vite Buildera i Runtime UI — zaliczone.
- Ruff: `ruff check backend` — wszystkie kontrole przeszły.
- Wykryte ostrzeżenia deprecacyjne: OpenTelemetry oraz integracja Starlette/httpx; nie powodują błędów testów.
- `npm` nie jest zainstalowany. Testy, typecheck i buildy frontendu uruchomiono bezpośrednio z `node_modules/.bin`; `pnpm` nie wykonał testów z powodu EPERM podczas próby utworzenia symlinka workspace w sandboxie.
- Nie wykonano ręcznego odbioru Buildera, testów E2E ani testu na Raspberry Pi; użytkownik prosił, by nie używać przeglądarki.

## Weryfikacja po scaleniu PR #28–#31 oraz zmianach Inspectora

- PR #28–#31 scalono do `main`; aktualna baza to commit `90f708cdd1a0c8dc40a91bc4119c39caceafa0b8`. Wszystkie checki PR #31 zakończyły się powodzeniem.
- Commit PR #30: backend **194 passed, 5 skipped**; frontend **108 passed**; TypeScript dla components, renderer, Buildera i Runtime UI; oba buildy Vite; Ruff — zaliczone.
- PR #31 wprowadził zakładki Inspectora i zamaskowane pole klucza Preview działające wyłącznie w pamięci bieżącej sesji.
- Testy obejmują etykiety i typy pól, domyślne powiązania przy zmianie encji, czyszczenie starych powiązań, błędne metadane katalogu, walidację wykresów/agregatów i mapowanie właściwości do sekcji Inspectora.
- Ręczny odbiór UI, E2E oraz test wdrożenia pozostają niewykonane. Nie użyto przeglądarki.

## Historia PR #32–#34 — projektant stron i menu

- Gałąź `codex/stage-8-page-navigation` opiera się na scalonym PR #31.
- Builder pozwala zmieniać etykietę strony w menu, ukryć ją w menu oraz przesuwać strony wyżej i niżej. Kolejność Blueprintu jest zachowywana przez Runtime.
- Widoczność w menu nie zmienia uprawnień. API Runtime nadal filtruje Blueprint według roli; narzędzie Uprawnienia pozostaje miejscem konfiguracji dostępu.
- Usunięcie strony czyści jej ID z jawnych list stron ról, by nie zostawić błędnego odwołania w Blueprint.
- Lokalnie: Vitest **114 passed**; TypeScript czterech projektów oraz buildy Vite Buildera i Runtime UI — zaliczone. Testy wykonano bezpośrednio przez Node z istniejącego `node_modules`, ponieważ `npm` nie jest zainstalowany, a `pnpm` blokuje się na utworzeniu symlinka workspace.
- Routing i obsługa menu zostały później scalone przez PR #32–#34. Nie wykonano ręcznego odbioru wizualnego zgodnie z instrukcją użytkownika.

## Postęp 8.3

- Biblioteka komponentów ma wyszukiwanie, kategorie, ikony, opisy i szybkie dodawanie. Działa na 9 wpisach aktywnego katalogu (w tym węzeł strony).
- Canvas pozwala przeciągać komponenty do dozwolonych kontenerów, zmieniać ich rozmiar, używać siatki i prowadnic resize oraz ustawiać zoom 50–150%.
- Drzewo ma zwijanie gałęzi, czytelne nazwy z właściwości, przenoszenie w górę/dół, drag/drop do kontenerów oraz zagnieżdżanie/wyjmowanie.
- Warstwy można ukrywać i blokować. Ustawienia są zapisywane lokalnie per projekt/strona i nie trafiają do Blueprintu; ukrywanie nie wpływa na Runtime, a blokada ogranicza edycję i operacje na zablokowanym poddrzewie.
- Shift zaznacza wiele elementów. Rodzeństwo można grupować w kontener; wiele elementów można kopiować, wklejać, duplikować i usuwać. Schowek zachowuje całe poddrzewa i dostaje nowe identyfikatory.
- Menu kontekstowe i skróty obsługują kopiowanie, wklejanie, duplikowanie, usuwanie i Undo/Redo. Zmiany układu są pojedynczymi operacjami historii.
- Blueprint v1 rozszerzono kompatybilnie o ograniczone właściwości układu Flex/Grid i wymiarów. Backend waliduje zakresy; wspólny Renderer zachowuje wygląd istniejących projektów bez tych właściwości.
- Siatka i prowadnice dotyczą układu Flex/Grid oraz resize; Canvas nie ma swobodnego pozycjonowania na współrzędnych.
- Backend: **109 passed**; frontend: **89 passed**; Ruff, cztery komendy TypeScript i buildy Vite obu aplikacji — zaliczone po zmianach opisanych niżej.
- Ręczna weryfikacja przeglądarkowa pozostaje niewykonana na prośbę użytkownika.

## Postęp 8.4

- Inspector grupuje właściwości według metadanych wspólnego katalogu; istniejące Blueprints bez metadanych zachowują domyślne grupowanie.
- Tabela obsługuje konfigurowalne pole i warunek filtra (`contains`/`equals`), wyszukiwanie, sortowanie i stronicowanie na danych pobranych przez Runtime.
- Przycisk może uruchomić aktywny workflow ręczny. Wybór workflow jest ograniczony do aktywnych wyzwalaczy ręcznych, walidowany przy publikacji i wykonywany przez Runtime API.
- Endpoint ręcznego workflow już wymaga roli administratora; Runtime przekazuje rolę, pokazuje błąd HTTP i odświeża dane po wykonaniu.
- Ograniczenia: wykonanie z przycisku jest admin-only i nie przekazuje parametrów. Pełny wizualny projektant źródeł danych i zdarzeń pozostaje do realizacji.
- Weryfikacja kodu z tamtej zmiany: backend 109 testów, frontend 89 testów, Ruff, TypeScript i buildy Vite zaliczone.

## Postęp 8.5 — ERD i przegląd zmian modelu

- Model danych pokazuje diagram encji i relacji oraz listę relacji. Wybór encji na diagramie przełącza formularz edycji.
- Builder porównuje model z wersją Blueprintu załadowaną przy otwarciu projektu i ostrzega o usuniętych encjach/polach oraz zmianach wymagających migracji.
- Panel jawnie mówi, że przegląd dotyczy Blueprintu i nie odczytuje bieżącej bazy. Runtime nadal wykonuje własne sprawdzenie i blokuje niebezpieczne automatyczne migracje.
- Typowe warunki i kroki workflow mają pola formularza. `for_each` i `try_catch` udostępniają formularze oraz zagnieżdżone podprzepływy. Wywołania integracji pozostają jawnie oznaczone jako zaawansowany JSON, bo konfigurator wymaga rejestru providerów z Etapu 10.
- Testy ręcznego workflow oraz historia wykonania używają chronionego API Studio, które przekazuje do Runtime wyłącznie stałe ścieżki i administratora Preview. UI wymaga aktywnej instancji z aktualnym Blueprintem.

## Postęp 8.6 — role, motyw i widoki responsywne

- Dodano widok edycji ról: administrator, widoczne strony, uprawnienia odczytu/tworzenia/zmiany/usuwania dla encji oraz zakres „wszystkie/własne rekordy”.
- Edycje trafiają do wersjonowanego Blueprintu, obsługują Undo/Redo i walidację po stronie backendu. Runtime nadal egzekwuje uprawnienia na API.
- Ostatniego administratora nie można usunąć ani wyłączyć; roli używanej przez workflow harmonogramu nie można usunąć bez wcześniejszego odłączenia.
- Theme Designer edytuje opcjonalny, wersjonowany obiekt Blueprintu; backend ogranicza kolor do HEX, a typografię/nawigację/zaokrąglenia do jawnych wartości. Runtime i Builder Canvas dostają bezpieczne zmienne stylów, bez arbitralnego CSS i z kontrastowym tekstem akcji.
- Nadpisania Tablet/Mobile przechowują ograniczone wymiary i układ w opcjonalnym polu `responsive` węzła Blueprintu. Renderer używa tych samych reguł w Canvas i Runtime; Builder pozwala przełączać szerokość urządzenia i edytować nadpisania w Inspectorze.
- Weryfikacja bieżącej gałęzi obejmuje backend 194 passed/5 skipped, frontend 108 passed, TypeScript czterech pakietów, buildy Vite obu aplikacji i Ruff. Pięć testów wymaga PostgreSQL przez `TEST_DATABASE_URL`.

## Wyniki i zakres 8.1

- **Implementacja ukończona; ręczny odbiór wizualny oczekuje na kliknięcie użytkownika.**
- Dodano API projektów Buildera oparte o SQLite: utworzenie, lista, odczyt, autosave z kontrolą rewizji, historia, przywracanie i archiwizacja bez usuwania danych.
- Dodano testy serwera dla walidacji formatu Blueprint, niezmiennej historii rewizji, konfliktów zapisów i archiwizacji oraz testy klienta API i ochrony dirty state.
- Interfejs otwiera ostatni projekt, pozwala utworzyć i przełączyć projekt, pokazuje status zapisu, wykonuje autosave, zgłasza konflikty i umożliwia wczytanie wersji serwera lub zapisanie lokalnego stanu jako osobnego projektu.
- Rejestr projektów używa `BUSINESS_STUDIO_DATA_ROOT` albo domyślnego `~/.business-studio`; instalacja Studio zapisuje go w `/var/lib/business-studio/projects.sqlite3`.
- Studio używa trwałego montowania `/var/lib/business-studio`. Backup tej bazy pozostaje zadaniem Etapu 12.

## Pozostałe braki do Etapu 8 (wpis historyczny z podetapów 8.1–8.6)

1. Canvas nie ma współrzędnego freeform. Ustawienia lock/hide są lokalne dla przeglądarki, nie synchronizują się między urządzeniami.
2. Przycisk uruchamia ręczne workflow tylko jako administrator. Workflow przyjmują teraz jawnie zadeklarowane parametry wejściowe; powiązanie z innymi zdarzeniami formularzy i pozostałe akcje pozostają do zaprojektowania.
3. Workflow Designer pokazuje wyzwalacz, sekwencję kroków i rozgałęzienia IF/ELSE w układzie zgodnym z drzewiastym Blueprintem; kroki można przesuwać góra/dół, a ich konfigurację zwijać. Nie ma dowolnego łączenia węzłów ani osobnego modelu krawędzi. `for_each` i `try_catch` mają formularze; integracje nadal wymagają zaawansowanego JSON. Test i historia w UI są ograniczone do aktywnych workflow ręcznych w bieżącym Preview.
4. Motyw klienta i responsywne nadpisania są już dostępne; wymagają jeszcze ręcznego sprawdzenia wizualnego po stronie użytkownika.
5. ERD jest podglądem relacji, a nie edytorem ich kierunku/kardynalności. Ostrzeżenia schematu są Blueprint diffem, nie planem względem konkretnej bazy wdrożenia.
6. Brakuje rejestru modułów i biblioteki szablonów. To zakres Etapu 9, nie bieżącej implementacji Etapu 8.
7. (Historyczne, nieaktualne) W chwili tego wpisu nie było testów E2E przeglądarki. Od PR #120 repozytorium ma headless Playwright w `e2e/`. Aktualne pokrycie opisuje tabela w sekcji „Stan bieżący”.

## Historia PR #32–#34 — nawigacja i routing stron

- PR #32 został scalony przez użytkownika do `main` (merge commit `919f123330bad62a53966fa8e456e7ab9050413e`). Pięć kontroli GitHub Actions — `backend-postgres`, `frontend`, `backend`, `security-scan` i `runtime-image` — przeszło.
- Gałąź, z której powstały PR #33–#34 (`codex/stage-8-menu-routing`), dodała do Blueprintu opcjonalne `menu_parent_id` i ograniczone `menu_icon`. Starsze Blueprinty zachowują dotychczasowe zachowanie.
- Builder pozwala konfigurować ścieżkę strony, rodzica menu, ikonę i widoczność pozycji. Ścieżki są unikalne, statyczne i ograniczone do bezpiecznego formatu; edycja zapobiega cyklom menu.
- Trasy nie mogą kolidować z endpointami `/api`, `/healthz`, `/docs` ani `/redoc`; Builder blokuje je przed zapisem, a backend ponownie waliduje Blueprint.
- Ukrycie strony nadrzędnej w Builderze odłącza jej bezpośrednie dzieci od menu nadrzędnego jako jedna operacja historii; dla odziedziczonego lub ręcznie zmienionego Blueprintu walidator nadal pokazuje ostrzeżenie.
- Walidator odrzuca brakujących rodziców, samoodwołania i cykle. Ukryty rodzic daje ostrzeżenie, a Runtime pokazuje jego dozwolone dzieci na poziomie głównym.
- Runtime filtruje strony według roli przed wysłaniem Blueprintu. Jeśli rola nie widzi rodzica, dziecko jest zwracane jako pozycja główna; dostęp do strony nie zastępuje uprawnień API.
- Runtime Preview i wdrożony Runtime zwracają aplikację SPA dla bezpośrednio otwartych ścieżek stron. Brakujący plik statyczny z rozszerzeniem nadal zwraca 404.
- Izolowany test procesu Live Preview sprawdza także tworzenie, odczyt, aktualizację i usunięcie syntetycznego rekordu CRM przez chronione API Runtime.
- Lokalne wyniki bieżącej gałęzi: backend **205 passed, 5 skipped**; frontend **124 passed**; TypeScript czterech projektów, buildy Vite Buildera i Runtime UI oraz Ruff — zaliczone. Pięć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`.
- Dwie pozostałe uwagi testów to ostrzeżenia deprecacyjne z OpenTelemetry i Starlette/httpx.
- PR #33–#34 scaliły routing i test izolowanego CRUD. Ręcznego odbioru w przeglądarce nie wykonano zgodnie z prośbą użytkownika. Symbole ikon są obecnie ograniczonym zestawem znaków; dopracowanie ich wizualnej spójności i testy użytkowe pozostają otwarte.
- Ograniczenie: ścieżki są statyczne; parametryzowane trasy stron nie są jeszcze obsługiwane.

## Postęp po scaleniu PR #35 i PR #37

- PR #35 scalił SEC-08: walidacja widoczności celów relacji działa wspólnie w `RecordStore.create/update`, więc obejmuje API CRUD i kroki workflow. Dwa testy regresji chronią create/update workflow; lokalna pełna regresja tej gałęzi przeszła.
- PR #37 scalił serwerową paginację Runtime tabel, wyszukiwanie, filtr, sortowanie i `X-Total-Count` przy zachowaniu odpowiedzi API jako tablicy. CI run #132 i PostgreSQL integration run #27 przeszły.
- Kandydat `codex/stage-8-table-ux` dodaje sortowanie tabeli po kliknięciu nagłówka, debouncing wyszukiwania 250 ms i limit 200 znaków zgodny z API.
- Uzupełnienie lokalne: tabela pokazuje teraz zakres widocznych wierszy i całkowitą liczbę wyników, także stan „0 rekordów”; status jest ogłaszany technologiom asystującym. Vitest **129 passed**, TypeScript czterech projektów i buildy Vite Buildera/Runtime UI — zaliczone. Zmiany są wypchnięte na gałąź; ręczny odbiór UI pozostaje otwarty.
- Formularz relacyjny w Runtime wyszukuje po polu wyświetlanym i stronicuje rekordy przez `DataSource.queryPage` (25 na stronę); role i zakres `own` nadal egzekwuje Runtime API. Lokalna regresja frontendu po zmianie: Vitest **132 passed**, TypeScript czterech projektów i oba buildy Vite — zaliczone. Odbiór UI pozostaje otwarty.
- PR #39 włączył akcje edycji i usuwania rekordów do `main`; backend egzekwuje uprawnienia, a błędy są pokazywane przy rekordzie. CI: 5/5 kontroli zaliczonych. Kandydat `codex/stage-8-field-picker` dodaje wyszukiwanie pól, jawny porządek, ostrzeżenia, obsługę klawiatury Inspectora, czytelny stan przycisków bez akcji oraz dialog historii z bezpiecznym, paginowanym przywracaniem rewizji przez istniejące API. Weryfikacja lokalna: backend **213 passed, 5 skipped** (PostgreSQL tests require `TEST_DATABASE_URL`), Vitest **148 passed**, TypeScript czterech projektów, buildy obu UI i Ruff. Test API endpointu potwierdza kursor `before_revision`, limit i `has_more`. TestClient działa poza sandboxem. CI PR pozostaje wymagane. Odbiór UI w przeglądarce czeka na użytkownika.
- Weryfikacja PR #37: backend **211 passed, 5 skipped**; Vitest **126 passed**; Ruff, cztery TypeScript projekty, buildy Vite Buildera/Runtime UI i `git diff --check` — zaliczone. Pięć testów lokalnych pominięto, a PostgreSQL CI potwierdził testy na bazie produkcyjnej.
- Kandydat UI: Vitest **129 passed**; TypeScript wszystkich czterech projektów, buildy Vite obu aplikacji, Ruff i `git diff --check` — zaliczone po zmianie podsumowania tabeli. Push nie wyzwolił CI; wymagany jest draft PR.
- Nie wykonano testu wizualnego w przeglądarce ani na Raspberry Pi. Użytkownik wykonuje ręczny odbiór UI.

## Ryzyka i ograniczenia

- Backup rejestru projektów Studio nie jest jeszcze automatyzowany; zostanie pokryty w audycie backupu Etapu 12.
- Ręczne workflow wywołane z przycisku wymaga uprawnień administratora według istniejącej polityki endpointu.
- Builder nie ma własnego logowania. Dostęp administracyjny opiera się obecnie na ograniczeniu sieciowym; nie należy wystawiać go publicznie bez dodatkowego zabezpieczenia.
- Preview uruchamia proces podrzędny z tym samym kontem systemowym co Studio. Dane i środowisko są izolowane, ale nie ma granicy izolacji kontenera.
- Otrzymane makiety są referencją koncepcyjną, nie dowodem, że pokazane moduły i ekrany już działają.

## Następne zadanie (wpis historyczny z 2026-12-10)

Ten wpis jest nieaktualny i zostaje jako historia. Oba zadania zostały zrealizowane: UI kont Runtime trafiło do `main` w #150, a helper katalogu danych Studio 8.7 i instrukcja w #151 i #152 (smoke ARM64 przez QEMU w #168). Dla 8.7 pozostaje ręczny odbiór i test na fizycznym Raspberry Pi, nie nowy PR. Bieżące zadania: sekcja „Stan bieżący” oraz otwarte issues na GitHubie.
## Postęp 9.1 — deklaratywny Module Registry (2026-12-09)

- Dodano manifest `manifest_version: 1` z namespaced ID, SemVer, zgodnością Runtime, dokładnymi zależnościami, polami konfiguracji bez sekretów, zasobami API opartymi na encjach oraz wkładami do Blueprintu.
- Rejestr sprawdza duplikaty, brakujące zależności, cykle, konflikty wersji, capabilities oraz zgodność Runtime. Plan instalacji waliduje wszystkie złączone wkłady istniejącym walidatorem Blueprintu.
- Studio udostępnia `GET /api/modules`, dokładny podgląd manifestu i odczytowy plan kolejności instalacji. Brak manifestów oznacza pusty katalog; nie dodano atrapy CRM.
- Builder ma ekran katalogu z kategoriami, wyszukiwaniem, kompatybilnością, zależnościami i planem instalacji.
- Instalacja jest opisana w następnym wpisie 9.3. Brak aktywacji, aktualizacji, odinstalowania, szablonów i rzeczywistego modułu CRM.
- Decyzja architektoniczna: [ADR-0006](adr/0006-deklaratywny-rejestr-modulow.md).

## Postęp 9.3 — instalacja do szkicu

- Blueprint przechowuje unikalne piny modułów (ID, dokładny SemVer, SHA-256 manifestu i konfigurację bez sekretów); Runtime nadal konsumuje zwykłe encje, strony, role i workflow. Nie ładuje kodu modułu.
- Endpoint instalacji wymaga bieżącej rewizji, sprawdza graf zależności, wersje, kompatybilność, konfigurację i kolizje; istniejących elementów nie nadpisuje. Wkład i piny zapisuje jako jedną niezmienną rewizję szkicu. Ponowienie dla już przypiętych wersji jest idempotentne.
- Builder najpierw opróżnia kolejkę zapisu bieżących zmian, potem instaluje i wczytuje zwrócony Blueprint. Użytkownik widzi zakres instalacji oraz formularze pól manifestu. Instalacja nie uruchamia SQL, nie dotyka wdrożeń ani danych klientów.
- Weryfikacja: backend **263 passed, 5 skipped**; Vitest **207 passed**; TypeScript wszystkich czterech projektów; buildy Buildera i Runtime UI; Ruff; `git diff --check` zaliczone. CI czeka na PR. Nie wykonano kontroli w przeglądarce ani na Raspberry Pi.
- W tamtym momencie otwarte były: konfiguracja już zainstalowanego modułu, aktualizacja, aktywacja/dezaktywacja, usunięcie, przypięcie modułu do wydania, moduły CRM i szablony. Bieżący stan opisuje sekcja 9.7 powyżej; Etap 9 pozostaje nieukończony.

## Postęp po scaleniu PR #39 — Inspector i spójność modelu

- PR #39 znajduje się na `origin/main` (`c6dbc59`). Bieżąca gałąź `codex/stage-8-field-picker` jest oparta o tę bazę i zawiera wyszukiwany wybór pól, porządek kolumn, ostrzeżenia Inspectora, dostępne klawiaturą zakładki, bezpieczną historię rewizji projektu oraz wyłączanie przycisków Runtime bez akcji.
- Zmiana identyfikatora encji lub pola aktualizuje teraz również Blueprint workflow: wyzwalacze i cele kroków CRUD/query, klucze pól w zapisie, warunki oraz referencje `trigger.record.<pole>`. Rekurencja obejmuje `branch`, `for_each` i `try_catch`; refy w payloadach integracji są aktualizowane bez zmiany nazw ich kluczy. Zmiana pozostaje jedną operacją Undo/Redo.
- Test regresyjny sprawdza też relacje, role, widoki, odwołania zagnieżdżone i cofnięcie całej edycji.
- Weryfikacja bieżącego kodu: Vitest **148 passed**; TypeScript: wszystkie cztery projekty bez diagnostyk; produkcyjne buildy Buildera i Runtime UI zaliczone; `git diff --check` zaliczone. Backend i Ruff nie były ponownie uruchamiane, ponieważ ta zmiana dotyczy wyłącznie frontendu.
- Build Vite uruchomiony początkowo z katalogu repozytorium zakończył się błędem braku `index.html`; po uruchomieniu z katalogów obu aplikacji buildy przeszły. Nie jest to błąd produktu.
- Nie uruchomiono CI, nie utworzono PR i nie wykonano odbioru w przeglądarce. Następny krok GitHub wykonuje użytkownik.
- Zmiana jest zgodna z bazowymi TXT: Business Studio pozostaje niezależną platformą, używa wspólnego wersjonowanego Blueprintu, a żadna zmiana nie dotyczy CCRM, Smart Home Registry, produkcyjnych danych ani infrastruktury.

## Postęp Data Binding Designer — parametry workflow

- PR #39 znajduje się na bazie `main` (`c6dbc59`); bieżące poprawki są na `codex/stage-8-field-picker`.
- Manualny trigger może deklarować do 25 parametrów typu tekst, liczba, boolean lub data. Builder pokazuje formularz wejściowy przy teście Live Preview, a przycisk Runtime wyświetla pola przed uruchomieniem.
- Runtime ogranicza treść żądania do 32 KiB i tekst do 5000 znaków, sprawdza wymagane i zadeklarowane parametry oraz ich typy. Odwołania `trigger.params.<name>` są walidowane względem schematu wyzwalacza w warunkach i zagnieżdżonych krokach.
- Preview przekazuje wejście do izolowanego Runtime. Historia nie zapisuje payloadu parametrów, a wartości są maskowane w komunikacie błędu, gdy provider zwróci je bezpośrednio. Inne, przekształcone szczegóły zwrócone przez zewnętrzny provider nie są pod kontrolą tego maskowania. Ograniczenie manualnego uruchomienia do administratora pozostaje bez zmian.
- Pełna lokalna weryfikacja: backend **215 passed, 5 skipped**, Vitest **157 passed** w 22 plikach, TypeScript czterech projektów, buildy obu UI, Ruff i `git diff --check` — zaliczone. Testy API/Preview wymagają lokalnych socketów, a pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`.
- Bieżące zmiany nie mają PR ani CI, a ręczny odbiór UI nie został wykonany. Wizualny projektant źródeł encji/relacji, wiązanie komponentów UI z rekordami i wynikami workflow oraz selektor rekordu relacji pozostają otwarte; Etap 8.8 jest częściowy.

## Postęp 8.8 — ochrona przed usuwaniem używanych pól i encji

- Gałąź `codex/stage-8-schema-deletion-guard-pr` przenosi ochronę z nieopublikowanej gałęzi na aktualny `origin/main`, zachowując oryginalną gałąź.
- Dialog wymienia zależności Blueprintu i blokuje usunięcie encji użytej przez relacje, strony, role lub workflow. Usuwanie pola blokuje listy pól i referencje workflow, a komponenty sprawdza według `field`/`field_list` w katalogu zamiast utrzymywać ręczną listę nazw właściwości.
- Rozpoznaje pola filtrów i sortowania tabel. Analiza workflow śledzi referencje `trigger.record.*` i zmienne rekordów przekazywane przez `query_records`, `set_variable` oraz `for_each`; gałęzie i try/catch uwzględniają przepływ zmiennych.
- Usunięcie definicji nie kasuje danych z bazy. Ostatniego pola nie można usunąć, a po usunięciu pola wyświetlania wybierane jest prawidłowe pole zastępcze. Migrację nadal waliduje Runtime.
- Weryfikacja po poprawce: Vitest **197 passed** w 26 plikach, TypeScript czterech projektów, buildy Vite Buildera/Runtime UI i `git diff --check` zaliczone. Brak zmian backendu; nie uruchamiano testów backendowych ani Ruff. Push/PR/CI oraz odbiór wizualny pozostają do wykonania.
