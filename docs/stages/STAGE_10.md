# Etap 10 — Integrations Hub & Automation

Etap 10 pozostaje w toku. Runtime obsługuje trwałą kolejkę, REST, webhooki i SMTP. ENG-04 zapewnia dzierżawy, ponowienia, idempotencję i ochronę przed automatycznym powtórzeniem wywołania o nieznanym skutku. Zakres idempotencji zależy od możliwości dostawcy. Importowe workflow odzyskują zlecenia po awarii (#310). Do wykonania pozostaje wizualna konfiguracja akcji (#265), audyt operatora ponowienia (#321) oraz ręczny odbiór (#319). Odbiór tożsamości i pracy na urządzeniu pozostaje w SEC-02 oraz w scenariuszach ręcznych. Bieżącą kolejkę śledzi tracker #229.

## 10.1 — trwała kolejka workflow

`codex/stage-10-workflow-queue` dodaje kolejkę/outbox w bazie Runtime bez dodatkowego brokera:

- Zdarzenia CRUD są zapisywane w tej samej transakcji co zmiana danych. Głębokość łańcucha zdarzeń jest ograniczona do 100.
- Stany zadań: `pending`, `running`, `completed`, `failed`. Dzierżawa trwa 120 sekund i odnawia się co około 40 sekund.
- Retry ma exponential backoff z jitterem, maksymalnie 5 prób, bazowe opóźnienie 5 sekund i limit 1 godziny. Błędy trwałe trafiają do terminalnego `failed` z datą dead-letter.
- Przegapione sloty harmonogramu są scalane do pojedynczego uruchomienia dla najnowszego terminu.
- Zapisy Runtime korzystają z klucza idempotencji związanego z jobem, workflow i krokiem; utworzone zdarzenia są outboxem tej samej transakcji. Zewnętrzny provider musi honorować przekazany klucz; Runtime nie gwarantuje exactly-once poza własną bazą.
- Limit wykonania workflow wynosi 300 sekund i jest sprawdzany przed każdym krokiem. Hostowy provider musi egzekwować otrzymany timeout, bo Runtime nie może bezpiecznie przerwać dowolnego synchronicznego callable Pythona.
- Payload jest przechowywany do wznowienia pracy i czyszczony po sukcesie. Terminalne joby są usuwane po 30 dniach lub po przekroczeniu 10 000 wierszy; aktywne joby nie są usuwane.
- Admin API umożliwia stronicowany odczyt zadań (#256, #300) oraz jednorazowe ponowienie zadania z końcowym statusem `failed` dla bieżącego Blueprintu.

PR #63 scala kolejkę do `main`. GitHub CI run #189 i PostgreSQL run #84 zaliczone. Poprawka `claim_workflow_effect` używa `RETURNING`; trzy lokalne testy regresyjne, Ruff i diff check zaliczone. Pełny lokalny backend suite po poprawce nie został ukończony.

### Podgląd kolejki we wdrożonym Runtime (#264)

Administrator otwiera „Kolejkę workflow” w nagłówku Runtime. Widok tylko do odczytu pokazuje status, czasy, liczbę prób i zredagowany ostatni błąd. Filtr czasu utworzenia korzysta z lokalnej strefy przeglądarki. Runtime pobiera do 20 zadań na stronę i korzysta z kursora API.

Zadanie z nieznanym skutkiem integracji ma osobny komunikat. Stan `0 wywołań o nieznanym skutku` oznacza brak takiego znacznika w kolejce. Uprawnienie administratora jest egzekwowane przez API przy każdym odczycie.

Playwright w `e2e/runtime-workflow-monitor.spec.ts` sprawdza widok w odizolowanym Runtime z sesjami administratora i czytelnika. Scenariusz pokrywa filtrowanie, obie strony paginacji, błąd ładowania i redakcję komunikatu kolejki. Ręczny odbiór pozostaje w #319.

### 10.1a — weryfikacja awarii i odzyskiwania (ENG-04, częściowe)

`backend/tests/test_workflow_crash_recovery.py` symuluje śmierć workera wyjątkiem `BaseException`, którego executor nie obsługuje. Job zostaje wtedy w stanie `running` z dzierżawą, bez `complete`/`fail_or_retry`, tak jak po zabiciu procesu. Każdy scenariusz działa na SQLite i na PostgreSQL 16 (`TEST_DATABASE_URL`, w CI `ci-postgres.yml`):

- awaria po zakolejkowaniu terminu: nowy worker wykonuje job, ponowne `run_due_schedules` dla tego samego slotu nie tworzy duplikatu;
- awaria w transakcji harmonogramu przed commitem: przesunięcie `next_run_at` jest wycofane razem z nieudanym `enqueue`, slot pozostaje należny i wykonuje się po wznowieniu;
- awaria w trakcie joba po zapisie rekordu i wywołaniu providera: dopóki trwa dzierżawa, nikt nie przejmuje joba; po jej wygaśnięciu drugi worker kończy go (`attempts == 2`). Rekord jest utworzony raz (efekt odtworzony z tabeli efektów), a provider dostaje drugie wywołanie z tym samym kluczem idempotencji.

Semantyka po tej weryfikacji: zapisy Runtime są wykonywane raz, wywołania zewnętrzne co najmniej raz. Provider, który ignoruje klucz idempotencji, może dostać duplikat; Runtime nie gwarantuje exactly-once poza własną bazą. Kontrola mutacyjna: po wyłączeniu `claim_workflow_effect` test awarii w trakcie joba wykrywa zduplikowany rekord.

Pozostaje otwarte: audyt operatora dla ręcznego ponowienia (zależy od SEC-02), deduplikacja po stronie konkretnych providerów, odbiór end-to-end i test na Raspberry Pi.

### 10.1b — kontrakt nieznanego skutku zewnętrznego (ENG-04, częściowe)

Stan w `main` po PR #203 i poprawce 4xx (ten PR). Opis „wywołania zewnętrzne co najmniej raz” z 10.1a jest historyczny: dotyczy stanu sprzed #203.

- Przed wywołaniem providera Runtime zapisuje w tabeli efektów znacznik „w toku”. Po sukcesie zapisuje wynik. Ponowienie z zapisanym wynikiem odtwarza go bez nowego wywołania.
- Provider oznaczony `workflow_retry_safe` może zostać wywołany ponownie z tym samym `idempotency_key`. Dotyczy to REST `GET` oraz akcji REST z `rest.deduplicates_idempotency_key: true` w manifeście. Tę flagę ustawia się tylko wtedy, gdy zewnętrzne API rzeczywiście deduplikuje żądania z nagłówkiem `Idempotency-Key`; manifest `GET` nie może jej deklarować.
- Każdy inny provider (domyślnie akcje REST zmieniające dane i SMTP) jest wywoływany co najwyżej raz. Gdy wynik jest nieznany (timeout, błąd sieci po wysłaniu, odpowiedź HTTP błędu po wysłaniu, awaria workera po wywołaniu), job kończy się `failed` z `unknown_effects` > 0. Kolejka nie ponawia go automatycznie.
- Ręczne ponowienie takiego joba (`POST /api/runtime/workflows/jobs/{id}/retry`) wymaga `{"confirm_unknown_effects": true}`; bez tego API zwraca 409. Potwierdzenie oznacza decyzję operatora, że ewentualny duplikat skutku jest akceptowalny.
- **Odpowiedzi HTTP po wysłaniu żądania (także 4xx) domyślnie oznaczają wynik nieznany.** Sam status nie gwarantuje, że provider nic nie zrobił przed odpowiedzią. Manifest może zadeklarować w `rest.not_performed_statuses` (różne statusy 400–499, maks. 20) statusy, które dane API dokumentuje jako odrzucenie bez skutku. Tylko one zwalniają znacznik i zachowują zwykłą obsługę błędu. Pusta lista nie zmienia odcisku (fingerprint) istniejących manifestów.
- Błędy przed wysłaniem żądania (brak połączenia z aliasem, odmowa połączenia, walidacja, rozwiązywanie adresu) zawsze oznaczają brak skutku i mogą być ponawiane.

Czego kolejka nie gwarantuje: exactly-once poza własną bazą Runtime; deduplikacji po stronie providera, który nie obsługuje `Idempotency-Key`; ochrony przed skutkiem wykonanym przez providera mimo odpowiedzi błędu niezadeklarowanej w manifeście (dlatego taki wynik jest nieznany, a nie ponawiany).

Testy: `backend/tests/test_workflow_unknown_effects.py` (SQLite i PostgreSQL 16). Domyślnie 4xx i 5xx po wysłaniu nie zwalniają znacznika. Zadeklarowane statusy zwalniają go, a niezadeklarowane nie. Walidacja listy statusów, stabilny odcisk manifestu, w workflow niezadeklarowane 409 daje `unknown_effects = 1` bez ponowienia.

Uzupełnienie (#212, PR #224):
- Nieznany skutek (`UnknownExternalEffectError`) nie jest obsługiwany przez `try_catch`: kroki `catch` (np. kompensacja) się nie wykonują, a job kończy się `failed` z `unknown_effects` do decyzji operatora. Zwykłe błędy, w tym błędy z pewnym brakiem skutku, nadal obsługuje `catch`.
- `complete_workflow_effect` zapisuje wynik tylko dla efektu jeszcze niezakończonego. Spóźniony worker, którego dzierżawę przejął inny, nie nadpisuje zapisanego wyniku: zwraca wynik zapisany przez następcę, więc kolejne kroki i odtworzenia widzą tę samą odpowiedź.
- Testy: `backend/tests/test_workflow_unknown_effect_handling.py` (SQLite i PostgreSQL 16).

Pozostaje otwarte: audyt operatora (SEC-02), odbiór end-to-end i test na Raspberry Pi. ENG-04 nie jest zamknięte i nie gwarantuje exactly-once.

## 10.2 — wersjonowany rejestr integracji

Gałąź `codex/stage-10-integration-registry` dodaje deklaratywne manifesty oraz katalog API. Manifest opisuje identyfikator, wersję, kompatybilność, limity, metody uwierzytelniania, metadane poświadczeń, triggery, akcje i typowane wejścia/wyjścia. Rejestr odrzuca zduplikowane klucze JSON/wersje, nieznane pola i deklaracje punktów wejścia; nie importuje ani nie uruchamia kodu.

Builder zapisuje pin manifestu SHA-256, wersję i akcję w Blueprint. Walidator sprawdza dokładny pin, dostępność akcji, wymagane i nieznane pola, typy wartości oraz referencje. Deployment Manager ponawia walidację podczas tworzenia i publikacji wydania. Runtime porównuje pin z lokalnym rejestrem bezpośrednio przed wywołaniem wersjonowanej akcji i odrzuca brakujący albo zmieniony kontrakt. Wersjonowane akcje są wykonywane wyłącznie przez zaufaną mapę `RuntimeConfig.integration_actions` hosta. Stare, nieprzypięte akcje zachowują `RuntimeConfig.integrations`. Sekrety i ich wartości nie trafiają do Blueprintu. Katalog obecnie nie zawiera dostarczonych providerów; manifest sam w sobie nie zapewnia połączenia.

Pole `required_permissions` (manifestu i akcji) jest od #246 egzekwowane w zaufanej warstwie wywołania integracji, przed wywołaniem providera i bez znacznika efektu. Runtime obsługuje zamknięty zbiór uprawnień mapowanych na istniejący `RuntimePrincipal`: `runtime_admin` (rola administratora Blueprintu) i `individual_account` (indywidualne konto z SEC-02, nie wspólny token). Każda inna nazwa jest odrzucana (fail-closed): publikacja Blueprintu zgłasza błąd w rejestrze wspólnym dla Live Preview i wdrożenia, a Runtime odmawia wywołania z `PermissionDenied` bez ponawiania. Brak principal i licencja tylko do odczytu zatrzymują zadanie przed integracją. To nie rozszerza tożsamości ani nie zastępuje SEC-02. Testy: `backend/tests/test_integration_permissions.py`. Nie należy traktować tego rejestru jako działającego konektora: w obrazie wdrożeniowym nie ma jeszcze providerów ani Connection Managera.

Rejestr został przebazowany na kolejkę 10.1; rebase połączył zmiany kodu i wymagał ręcznego uzgodnienia dokumentacji. Po zmianach kontroli pinów pełny backend: **364 passed, 6 skipped** (pominięte testy wymagają PostgreSQL). Ruff i `git diff --check` zaliczone. Vitest (**262 passed**), cztery projekty TypeScript, oba buildy produkcyjne UI i `pip check` zaliczyły się po rebase przed tą zmianą backendu; frontend i zależności nie były zmieniane później. Pozostały dwa ostrzeżenia deprecacyjne: OpenTelemetry i Starlette/httpx. Nie wykonano GitHub CI, odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

PR #64 włączył rejestr do `main` (`e893b19`). Nie zawiera on jeszcze dostarczonych providerów; te powstają w dalszych podetapach.

## 10.3–10.6 — konektory

Gałęzie są stosowane kolejno i modyfikują część tych samych plików Runtime/Workflow. PR #65 Connection Manager scalono do gałęzi rejestru, a #66 REST Connector do gałęzi Connection Manager; PR #67 REST Runtime scalono do gałęzi REST Connector. PR #68 Webhooks scalono do Runtime, a PR #69 email do Webhooks. Te scalenia nie włączyły zmian do `main`. PR #74 promuje Connection Manager; PR #75 promuje REST Connector na bazie #74, a PR #76 REST Runtime na bazie #75. Kolejne PR-y będą bazować na gałęzi poprzedniego PR.

Po aktualizacji PR #74 do `main` lokalna weryfikacja: pełny backend **382 passed, 6 skipped**, Vitest **267 passed**, TypeScript wszystkich czterech projektów, Ruff i `git diff --check` zaliczone; GitHub Actions **5/5**. PR #75 na bazie #74: testy connection/REST/integration **41 passed**, Builder **14 passed**, TypeScript czterech projektów, Ruff, diff check oraz GitHub Actions **5/5** zaliczone. PR #76 na bazie #75: testy connection/REST/runtime **118 passed**, Vitest **267 passed**, TypeScript czterech projektów, Ruff, diff check oraz GitHub Actions **5/5** zaliczone; PR gotowy do przeglądu. PR #77 na bazie #76: pełny backend **415 passed, 6 skipped**, Vitest **268 passed**, TypeScript czterech projektów, oba buildy UI, Ruff, `pip check`, diff check oraz GitHub Actions **5/5** zaliczone; PR gotowy do przeglądu. PR #78 (Email) bazuje na #77; pełna lokalna regresja: backend **425 passed, 6 skipped**, Vitest **269 passed**, TypeScript czterech projektów, oba buildy UI, Ruff, `pip check` i diff check zaliczone. GitHub Actions **5/5** w tym PostgreSQL integration przeszły na zintegrowanym kodzie; po nich zmieniła się wyłącznie dokumentacja statusu. Ostrzeżenia: deprecacje OpenTelemetry, Starlette/httpx i Vite CJS API.

- **10.3 Connection Manager:** oddzielne połączenia testowe/produkcyjne, bezpieczne przechowywanie i rotacja sekretów, testowanie połączeń oraz audyt.
- **10.4 REST i webhooki wychodzące (#250):** lista dozwolonych hostów, ochrona SSRF, timeouty, limity, paginacja i maskowanie sekretów. Webhook jest deklaratywną akcją POST/PUT/PATCH z mapowaniem JSON i HMAC-SHA256, wysyłaną wyłącznie przez nazwane połączenie hostowe; Blueprint nie zawiera URL ani klucza. Odbiorca liczy HMAC-SHA256 z `timestamp + "." + Idempotency-Key + "." + surowe bajty JSON`; nagłówek podpisu ma format `sha256=<hex>`, a timestamp to sekundy Unix. `Idempotency-Key` jest przekazywany do odbiorcy; automatyczne powtórzenie po nieznanym wyniku wymaga jawnego kontraktu deduplikacji. Błąd potwierdzający, że nic nie wysłano, pozostaje bezpieczny do ponowienia. Utwardzenie SSRF (#257): formy IPv6 z osadzonym IPv4 (zmapowane, NAT64, zgodne, 6to4) są oceniane po adresie IPv4, multicast jest blokowany, adresy z każdego resolvera są sprawdzane ponownie przed połączeniem, a usługi self-hosted w sieci prywatnej dopuszcza tylko dokładna, hostowa lista adresów IP przypięta do originu (`private_addresses`, bez loopback, link-local i metadanych). Przekierowania i proxy ze środowiska pozostają nieobsługiwane. Testy: `backend/tests/test_rest_ssrf.py` i `backend/tests/test_rest_integrations.py`.
- **10.5 Webhooki przychodzące:** Blueprint i Builder definiują trigger webhooka z unikalnym `webhook_id`, typowanymi parametrami i rolą `run_as_role`; sekrety pozostają poza Blueprintem i są ładowane z hostowego pliku konfiguracyjnego. Runtime przyjmuje `POST /api/runtime/webhooks/{webhook_id}` jako jedyny publiczny endpoint Runtime. Podpis HMAC-SHA256 obejmuje timestamp, `Idempotency-Key` i surowe bajty JSON; dopuszczalne odchylenie czasu jest konfigurowalne w zakresie 30–3600 s. Treść jest ograniczona do 1 MiB; odrzucane są zduplikowane klucze JSON, niepoprawne parametry i nieprawidłowe podpisy. Klucz dostarczenia jest haszowany: ten sam klucz z tym samym body zwraca poprzedni job, a użycie klucza z innym body zwraca konflikt. Receipt i job kolejki powstają atomowo. Limity per webhook i historia dostarczeń administratora są przechowywane w Runtime DB; historia nie ujawnia body, sekretu ani surowego klucza. Ograniczanie ruchu według IP należy skonfigurować na reverse proxy. Runtime wdrożeniowy ładuje sekrety tylko z regularnego pliku `0640` o prywatnej grupie; loader odrzuca symlink, plik poza `/config` i konfigurację większą niż 64 KiB. Docker montuje plik read-only i przekazuje wyłącznie wymagane GID-y. Workflow jest odrzucany, gdy licencja jest read-only albo workflow są wyłączone. Wywołanie działa jako skonfigurowana rola systemowa, bez `user_id`; pełna identyfikacja i audyt osoby wywołującej czekają na SEC-02. Kontrolowana rotacja sekretu (#247) używa wersjonowanego formatu pliku (`format_version: 2`) z polami `previous_secret` i `previous_secret_expires_at`: do terminu (najwyżej 7 dni od wczytania) Runtime przyjmuje podpis nowym albo poprzednim sekretem, a po terminie odrzuca poprzedni. Stary format działa bez zmian. Procedura operatora jest w `deploy/README.md`.
- **10.6 Email:** bieżąca implementacja to wyłącznie testowy sink Live Preview; żadne testy ani podgląd nie mogą wysyłać prawdziwych wiadomości. Wysłanie SMTP poza sinkiem pozostaje niewdrożone.
- Kalendarze nie są rozpoczęte; wymagają bezpiecznego środowiska testowego i uzasadnionego priorytetu.

### E-mail 10.6 — bezpieczny sink Live Preview

- Manifest `business-studio.email-preview` deklaruje akcję wyłącznie dla Preview. Rejestr odrzuca tę akcję przy publikacji wydania lub instalacji produkcyjnej.
- Provider wymaga jawnie wybranego, aktywnego połączenia testowego bieżącego projektu. Sprawdza odbiorcę, temat, treść, długości i niedozwolone znaki; odrzuca nieznane pola.
- Sink nie otwiera połączeń sieciowych, nie odczytuje poświadczeń i nie zapisuje treści. Zwraca wyłącznie `accepted`, syntetyczny identyfikator testowy oraz `delivery_mode=test_sink`.
- Provider przyjmuje `idempotency_key` i `timeout_seconds` z trwałej kolejki. Ponieważ sink nie wykonuje zewnętrznego efektu, oba parametry nie zmieniają jego zachowania. Test integracyjny wykonuje `record.created` przez pełny worker kolejki.
- Workflow Engine zapisuje w historii tylko typ i status kroku integracji, nie payload ani wynik providera. Test Live Preview używa znacznika syntetycznej treści i potwierdza, że nie trafia on do odpowiedzi ani historii.
- Ograniczenie (stan sprzed #223): sam sink nie jest produkcyjnym konektorem SMTP. Produkcyjny provider opisuje sekcja niżej.

### E-mail 10.6 — produkcyjny provider SMTP (częściowe)

Kod z PR #205 trafił do `main` dopiero przez #223: #205 scalono do gałęzi #203, a nie do `main`. Poprawki z #213 są w tym PR.

- `backend/runtime/smtp_integrations.py` i manifest `business-studio.email-smtp`: serwer tylko z allowlisty administratora `BUSINESS_STUDIO_SMTP_SERVER_ALLOWLIST` (`smtps://` lub `smtp+starttls://`), weryfikowane TLS, deterministyczny `Message-ID` z klucza idempotencji, treść tekstowa UTF-8, limit wysyłek na minutę. Instrukcja instalacji: `deploy/studio/README.md`, sekcja „Poczta SMTP”.
- Live Preview i środowisko testowe zawsze kierują akcję do sinka.
- Provider jest co najwyżej jednokrotny (`workflow_retry_safe = False`), zgodnie z kontraktem ENG-04.
- Błąd przed wysłaniem treści wiadomości (odmowa połączenia, timeout, błąd TLS, rozłączenie, odpowiedź 4xx, także 4xx na samo polecenie `DATA`) daje `SmtpTransientError`. Ten wyjątek oznacza brak skutku i jest ponawiany przez kolejkę z backoffem. Odmowy 5xx (także na polecenie `DATA`), błąd logowania i niepoprawna konfiguracja oznaczają brak skutku, ale nie są ponawiane.
- Po rozpoczęciu wysyłania treści (po odpowiedzi `354`) timeout lub rozłączenie dają wynik nieznany (`unknown_effects`). Wtedy potrzebne jest ręczne ponowienie z `confirm_unknown_effects`.
- Jeden bezwzględny deadline obejmuje całą wymianę (DNS, połączenie, powitanie, EHLO, TLS/STARTTLS, logowanie, MAIL, RCPT, DATA). Każda operacja dostaje tylko pozostały czas, a niezależny strażnik zamyka socket w chwili upływu terminu, więc wieloetapowe operacje (np. wieloliniowe odpowiedzi, AUTH) też go nie przekraczają. Treść wiadomości nie jest wysyłana po upływie terminu (#230).
- Login i hasło spoza ASCII są odrzucane przy walidacji połączenia bezpiecznym komunikatem. `UnicodeEncodeError` nie może już dać fałszywego „wyniku nieznanego”.

Testy: `backend/tests/test_smtp_integrations.py` (lokalny sink TLS, tylko loopback): odmowa połączenia, timeout przed `DATA`, wspólny deadline (żadne `DATA` nie zostaje wysłane), timeout po `DATA` (wynik nieznany, wiadomość dotarła), tymczasowa odmowa 450, poświadczenia spoza ASCII. Od #230 także, dla TLS od początku i STARTTLS: kilka kolejno opóźnionych faz (powitanie, EHLO, AUTH, MAIL), z których każda mieści się w limicie, a razem go przekraczają (czas całości ograniczony, brak `DATA`); spóźnione `354` po terminie (zero bajtów treści u sinka); 451 na `DATA` (ponawialne, brak skutku); 554 na `DATA` (brak skutku, bez ponawiania). `backend/tests/test_smtp_queue_retry.py` (SQLite i PostgreSQL 16): błąd przejściowy jest ponawiany, trwała odmowa przed treścią kończy job bez ponawiania i bez `unknown_effects`, błąd po `DATA` daje `unknown_effects` bez ponawiania.

Ograniczenia: brak testu z prawdziwym serwerem SMTP i na Raspberry Pi; brak załączników, HTML i szablonów; brak polityki egress. ENG-04 i 10.6 nie są zamknięte.

## 10.7 — Import/Export Center

CSV/JSON zostało scalone przez PR #62 (`c84d1e2`). Runtime wymaga uprawnień, filtruje zakres `own`, pokazuje mapowanie i walidację, wiąże podgląd ze skrótem pliku, wykonuje zapis i audyt atomowo oraz ogranicza rozmiar i liczbę rekordów. Eksport jest strumieniowany i pomija wewnętrzne pola. CSV zabezpiecza przed formułami arkusza.

PR #72 z gałęzi `codex/stage-10-xlsx-transfer` został scalony do `main` (merge commit `c859345`). Import czyta pierwszy arkusz z nagłówkami w pierwszym wierszu, do 2 MiB, 500 rekordów i 100 kolumn. Kontrola archiwum ogranicza liczbę i rozmiary części oraz współczynnik kompresji; odrzuca niebezpieczne ścieżki, szyfrowanie, DTD/encje, formuły, makra, łącza zewnętrzne i osadzone pliki. Wymaga `defusedxml`; eksport jest strumieniowy, ograniczony do 10 000 wierszy i zapisuje wartości jako tekst.

Testy transferu XLSX: backend **14 passed**, Runtime UI **5 passed**, TypeScript Runtime UI, Ruff i `pip check` zaliczone. Odbiór UI pozostaje niewykonany.

PR #295 dodał idempotencję żądań zatwierdzenia importu CSV, XLSX i JSON. Jego pierwotny zakres nie odzyskiwał workflow po awarii między zatwierdzeniem danych a zapisaniem wyniku. To ograniczenie później uzupełnił PR #310: dispatch `record.created` po imporcie jest odzyskiwany i nie powinien być implementowany ponownie jako nowe zadanie. Szczegóły idempotencji importu pozostają historycznym opisem #295; aktualny status jest w bloku na początku tego pliku.

## 10.8 — harmonogram kalendarzowy

PR #70 dodaje codzienną godzinę lokalną z jawną strefą IANA, zachowując istniejące interwały. Terminy są liczone według lokalnej daty, zapisywane jako UTC, a zaległe uruchomienia są scalane do najnowszego należnego terminu. Nieistniejąca godzina przy rozpoczęciu czasu letniego jest pomijana; przy zakończeniu czasu letniego powtórzona godzina uruchamia się raz przy pierwszym wystąpieniu. Migracja dodaje nullable kolumny `daily_time` i `timezone`; `tzdata` zapewnia bazę IANA w systemach bez niej.

PR #70 jest scalony do `main` (`43c6470`); CI i PostgreSQL integration przeszły. Po rebase lokalne `test_blueprint.py` + `test_runtime.py`: **184 passed**, Builder **11 passed**, TypeScript wszystkich czterech projektów i Ruff zaliczone.

## 10.9 — integracje w Workflow Designer

Skumulowana gałąź e-maila dodaje wybór aktywnego, wersjonowanego manifestu i jego akcji w kroku workflow. Builder pokazuje typowane pola wejściowe, pozwala wiązać wartości z referencjami workflow i wybiera połączenie testowe bieżącego projektu dla REST/e-mail. Blueprint przypina wersję i SHA-256 manifestu; nie zapisuje sekretów ani dowolnego URL. PR #69 został scalony do gałęzi Webhooks, a nie do `main`.

## 10.10 — monitoring workflow

PR #71 jest scalony do `codex/stage-10-scheduler` (`f1620c7`), nie bezpośrednio do `main`. Monitoring pokazuje historię i status wykonania z maskowaniem danych poufnych oraz kontrolowane ponawianie. PR #73 promuje te zmiany do `main`. Po aktualizacji gałęzi: pełny backend **371 passed, 6 skipped**, Vitest **263 passed**, TypeScript wszystkich czterech projektów, Ruff i `git diff --check` zaliczone; GitHub Actions **5/5** (backend, PostgreSQL, frontend, runtime-image, security-scan). Nie wykonano ręcznego odbioru UI ani testu na fizycznym Raspberry Pi.

- Builder pokazuje do 50 ostatnich trwałych zadań Live Preview ze statusem, identyfikatorem, workflow, zdarzeniem, encją, numerem próby, terminem kolejnej próby, czasem utworzenia i heartbeat.
- Historia workflow i kolejka odświeżają się wspólnie. Retry jest dostępne wyłącznie dla zadania `failed`; Runtime ponownie sprawdza administratora, stan zadania i zgodność odcisku Blueprintu. Builder nie zapisuje bezpośrednio do kolejki.
- Runtime maskuje typowe postacie tokenów Bearer/Basic, haseł, kluczy, tokenów w URL i poświadczeń URL. Komunikaty są limitowane, a Builder wyświetla ich skróconą wersję. Wzorce nie gwarantują usunięcia każdego możliwego sekretu, więc błędy providerów nadal nie powinny zawierać sekretów ani danych klientów.
- Podgląd i retry przechodzą przez Studio Preview API z kluczem Studio oraz kontrolą administratora Preview; Runtime ponownie egzekwuje uprawnienia. Brak osobnego audytu operatora retry pozostaje ograniczeniem SEC-02.

## Kolejność dalszej pracy

1. Użytkownik scala #74–#78 w kolejności stosu.
2. Sprawdzić pozostałe kryteria Etapu 10; przed rozpoczęciem Etapu 11 poczekać na zgodę użytkownika.
3. Zweryfikować przepływy w syntetycznym Preview, ręcznie w UI i na PostgreSQL; nie deklarować testu fizycznego Raspberry Pi bez wykonania.

Żadna z tych prac nie modyfikuje CCRM, Smart Home Registry, produkcyjnych środowisk ani danych klientów.
