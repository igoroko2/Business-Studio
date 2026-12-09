# Etap 10 — Integrations Hub & Automation

**Stan:** etap 10 w toku; `origin/main` to `e893b19` po PR #63 (kolejka) i #64 (rejestr integracji). PR #68 (webhooki) jest scalony do REST Runtime, a CI i PostgreSQL integration przeszły. PR #69 (sink e-mail) został lokalnie przebazowany po poprawce fixture; nowy CI oczekuje po wypchnięciu. PR #70 (scheduler) ma zielone CI; #71 (monitoring) bazuje na #70 i ma zielone CI; #72 (XLSX) nadal wymaga rebase na aktualny `main`. PR-y scala użytkownik.

PR 10.4 należy utworzyć ręcznie z bazą `codex/stage-10-connection-manager`: [porównaj 10.3 → 10.4](https://github.com/igoroko2/Business-Studio/compare/codex/stage-10-connection-manager...codex/stage-10-rest-connector?expand=1).

Rozszerzenie wdrożeniowego Runtime jest przebazowane i wypchnięte na `codex/stage-10-rest-runtime` (commit `98c991a`); [porównaj 10.4 → wdrożeniowy Runtime](https://github.com/igoroko2/Business-Studio/compare/codex/stage-10-rest-connector...codex/stage-10-rest-runtime?expand=1). Użytkownik tworzy PR ręcznie po scaleniu bazowego konektora REST.

## Kolejność

## 10.1 — trwała kolejka workflow

`codex/stage-10-workflow-queue` dodaje kolejkę/outbox w bazie Runtime bez dodatkowego brokera:

- Zdarzenia CRUD są zapisywane w tej samej transakcji co zmiana danych. Głębokość łańcucha zdarzeń jest ograniczona do 100.
- Stany zadań: `pending`, `running`, `completed`, `failed`. Dzierżawa trwa 120 sekund i odnawia się co około 40 sekund.
- Retry ma exponential backoff z jitterem, maksymalnie 5 prób, bazowe opóźnienie 5 sekund i limit 1 godziny. Błędy trwałe trafiają do terminalnego `failed` z datą dead-letter.
- Przegapione sloty harmonogramu są scalane do pojedynczego uruchomienia dla najnowszego terminu.
- Zapisy Runtime korzystają z klucza idempotencji związanego z jobem, workflow i krokiem; utworzone zdarzenia są outboxem tej samej transakcji. Zewnętrzny provider musi honorować przekazany klucz; Runtime nie gwarantuje exactly-once poza własną bazą.
- Limit wykonania workflow wynosi 300 sekund i jest sprawdzany przed każdym krokiem. Hostowy provider musi egzekwować otrzymany timeout, bo Runtime nie może bezpiecznie przerwać dowolnego synchronicznego callable Pythona.
- Payload jest przechowywany do wznowienia pracy i czyszczony po sukcesie. Terminalne joby są usuwane po 30 dniach lub po przekroczeniu 10 000 wierszy; aktywne joby nie są usuwane.
- Admin API umożliwia odczyt ograniczonej listy jobów oraz jednorazowe ponowienie terminalnego `failed` zadania dla bieżącego Blueprintu. Historia wykonania workflow zawiera `job_id`.

Rebase na `origin/main` po PR #62 połączył zmiany kodu automatycznie; konflikty dokumentacji zostały ręcznie uzgodnione. PR #63 jest scalony do `main`; lokalna regresja kolejki przed scaleniem: backend **353 passed, 6 skipped**, Ruff i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`.

Ograniczenia: brak UI monitorowania kolejki. Retry API nie rejestruje oddzielnego audytu operatora; pełna tożsamość użytkownika zależy od SEC-02. Nie wykonano testów na fizycznym Raspberry Pi.

## 10.2 — wersjonowany rejestr integracji

Gałąź `codex/stage-10-integration-registry` dodaje deklaratywne manifesty oraz katalog API. Manifest opisuje identyfikator, wersję, kompatybilność, limity, metody uwierzytelniania, metadane poświadczeń, triggery, akcje i typowane wejścia/wyjścia. Rejestr odrzuca zduplikowane klucze JSON/wersje, nieznane pola i deklaracje punktów wejścia; nie importuje ani nie uruchamia kodu.

Builder zapisuje pin manifestu SHA-256, wersję i akcję w Blueprint. Walidator sprawdza dokładny pin, dostępność akcji, wymagane i nieznane pola, typy wartości oraz referencje. Deployment Manager ponawia walidację podczas tworzenia i publikacji wydania. Runtime porównuje pin z lokalnym rejestrem bezpośrednio przed wywołaniem wersjonowanej akcji i odrzuca brakujący albo zmieniony kontrakt. Wersjonowane akcje są wykonywane wyłącznie przez zaufaną mapę `RuntimeConfig.integration_actions` hosta. Stare, nieprzypięte akcje zachowują `RuntimeConfig.integrations`. Sekrety i ich wartości nie trafiają do Blueprintu. Katalog obecnie nie zawiera dostarczonych providerów; manifest sam w sobie nie zapewnia połączenia.

Pole `required_permissions` w manifeście jest obecnie deklaracją dla providera, a nie egzekwowanym uprawnieniem Runtime. Provider musi samodzielnie sprawdzić `RuntimePrincipal`; spójne mapowanie tych deklaracji do RBAC pozostaje otwarte. Nie należy traktować tego rejestru jako działającego konektora: w obrazie wdrożeniowym nie ma jeszcze providerów ani Connection Managera.

Rejestr został przebazowany na kolejkę 10.1; rebase połączył zmiany kodu i wymagał ręcznego uzgodnienia dokumentacji. Po zmianach kontroli pinów pełny backend: **364 passed, 6 skipped** (pominięte testy wymagają PostgreSQL). Ruff i `git diff --check` zaliczone. Vitest (**262 passed**), cztery projekty TypeScript, oba buildy produkcyjne UI i `pip check` zaliczyły się po rebase przed tą zmianą backendu; frontend i zależności nie były zmieniane później. Pozostały dwa ostrzeżenia deprecacyjne: OpenTelemetry i Starlette/httpx. Nie wykonano GitHub CI, odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

## 10.3 — Connection Manager

Istniejąca gałąź `codex/stage-10-connection-manager` dodaje połączenia przypisane do projektu i oddzielone według środowiska `test`/`production`. Sekrety są szyfrowane Fernet w oddzielnej bazie Studio; panel i API zwracają tylko metadane. Zapis audytu jest transakcyjny, rotacja poświadczeń nie włącza wyłączonego połączenia, a rotacja kluczy używa `MultiFernet`.

Test adapter może być jawnie zarejestrowany wyłącznie dla środowiska testowego. Połączenie produkcyjne nie może trafić do testera. Usunięcie/rotacja lokalna nie unieważnia tokenu u dostawcy. Wspólny administracyjny klucz Studio nie daje indywidualnego RBAC ani actor ID; to ograniczenie pozostaje otwarte do SEC-02 i blokuje użycie produkcyjne. Nie dodano jeszcze providerów ani testerów usług zewnętrznych.

Po przebazowaniu na zaktualizowaną 10.2 dodano limit 64 KiB dla żądań konfiguracji połączeń; nadmiarowe body jest odrzucane przed parsowaniem JSON-u. Lokalna regresja: backend **375 passed, 6 skipped**, Vitest **266 passed**, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff, `git diff --check` i `pip check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL. Pozostały dwa ostrzeżenia deprecacyjne: OpenTelemetry i Starlette/httpx. GitHub CI, przeglądarkowy odbiór UI i test fizycznego Raspberry Pi nie zostały wykonane.

## 10.4–10.6 — konektory

Gałęzie `codex/stage-10-connection-manager`, `codex/stage-10-rest-connector`, `codex/stage-10-rest-runtime`, `codex/stage-10-webhooks` i `codex/stage-10-email-connector` tworzą stos, bo zmieniają część tych samych plików Runtime/Workflow. Porównanie i PR każdego podetapu należy robić do bezpośredniej gałęzi bazowej wskazanej w kroku powyżej, a po scaleniu bazowego PR-a aktualizować kolejną gałąź.

- **10.4 REST:** lista dozwolonych hostów, ochrona SSRF, timeouty, limity, paginacja i maskowanie sekretów.
- **10.5 Webhooki:** podpisy, ochrona przed replay, idempotencja, retry i historia.
- **10.6 Email:** bieżąca implementacja to wyłącznie testowy sink Live Preview; żadne testy ani podgląd nie mogą wysyłać prawdziwych wiadomości. Wysłanie SMTP poza sinkiem pozostaje niewdrożone.
- Kalendarze nie są rozpoczęte; wymagają bezpiecznego środowiska testowego i uzasadnionego priorytetu.

### REST 10.4 — granice wykonania

- Runtime wykonuje wyłącznie wersjonowaną akcję z manifestu przypiętego w Blueprincie; przed wywołaniem ponownie sprawdza jego SHA-256 i identyfikator akcji.
- Live Preview przekazuje do osobnego workera tylko poświadczenia połączeń `test` bieżącego projektu. Lokalny rejestr workera waliduje piny; sekrety nie są przekazywane w Blueprint ani logach.
- REST provider przyjmuje klucz idempotencji i pozostały czas wykonania z trwałej kolejki. Dla mutacji klucz jest przekazywany przez nagłówek `Idempotency-Key`; usługodawca zewnętrzny musi go honorować, aby bezpiecznie deduplikować żądania po retry.
- Zmiana licencji zachowuje wyjątek dla endpointu podglądu importu, który wyłącznie waliduje dane.
- Po rebase lokalna regresja: backend **397 passed, 6 skipped**, Vitest **266 passed**, TypeScript czterech projektów, oba buildy UI, Ruff, `pip check` i diff check zaliczone. Pominięte testy wymagają PostgreSQL. GitHub CI, ręczny odbiór UI i fizyczne Raspberry Pi nie są jeszcze zweryfikowane dla tej gałęzi.

### REST 10.4 — Runtime wdrożeń

- Gałąź `codex/stage-10-rest-runtime` przygotowuje dokładnie używane połączenia `production` projektu podczas wdrożenia. Runtime dostaje niezmienne manifesty/originy w konfiguracji i poświadczenia w osobnym pliku hosta podłączonym read-only; odpowiedzi API i Blueprint nie zawierają wartości sekretów.
- Snapshot jest osobny dla każdego deploymentu, by zachować możliwość rollbacku. Rotacja/wyłączenie w Studio nie zmienia działającej instalacji do kolejnego wdrożenia. Po wycieku należy unieważnić dane u zewnętrznego providera. Snapshoty przechowywane na hoście zawierają jawne sekrety i wymagają ochrony systemu plików oraz retencji przy usuwaniu starych wdrożeń.
- Po rebase lokalna regresja: backend **400 passed, 6 skipped**, Vitest **266 passed**, TypeScript czterech projektów, oba buildy UI, Ruff, `pip check` i diff check zaliczone. Pominięte testy wymagają PostgreSQL. GitHub CI, prawdziwy build i start Docker Runtime, odbiór UI oraz fizyczne Raspberry Pi pozostają do sprawdzenia.
- `required_permissions` nie są egzekwowane przez RBAC. Dopóki nie zostanie ukończone SEC-02 i nie ma rzeczywistych providerów, produkcyjne użycie konektora przez klientów pozostaje zablokowane.

### Webhooki 10.5 — przychodzące

- Blueprint i Builder definiują trigger webhooka z unikalnym `webhook_id`, typowanymi parametrami i rolą `run_as_role`. Sekrety pozostają poza Blueprintem i są ładowane z hostowego pliku konfiguracyjnego.
- Runtime przyjmuje `POST /api/runtime/webhooks/{webhook_id}` jako jedyny publiczny endpoint Runtime. Podpis HMAC-SHA256 obejmuje timestamp, `Idempotency-Key` i surowe bajty JSON; dopuszczalne odchylenie czasu jest konfigurowalne w zakresie 30–3600 s.
- Treść jest ograniczona do 1 MiB. Runtime odrzuca zduplikowane klucze JSON, niepoprawne parametry i nieprawidłowe podpisy. Klucz dostarczenia jest haszowany; ten sam klucz z tym samym body zwraca poprzedni job, a użycie klucza z innym body zwraca konflikt.
- Receipt dostarczenia i job kolejki powstają atomowo. Limity per webhook i historia dostarczeń administratora są przechowywane w Runtime DB; historia nie ujawnia body, sekretu ani surowego klucza. Ograniczanie ruchu według IP nadal należy skonfigurować na reverse proxy.
- Wdrożony Runtime ładuje sekrety tylko z regularnego pliku `0640` o prywatnej grupie; loader odrzuca symlink, plik poza `/config` oraz konfigurację większą niż 64 KiB. Docker montuje plik read-only i przekazuje wyłącznie wymagane GID-y.
- Workflow jest odrzucany, gdy licencja jest read-only albo workflow są wyłączone. Wywołanie działa jako skonfigurowana rola systemowa, bez `user_id`; pełna identyfikacja i audyt osoby wywołującej czekają na SEC-02. Nie ma jeszcze interfejsu do rotacji sekretów ani webhooków wychodzących.
- PR #68 został przebazowany na poprawiony REST Runtime z #67, po czym użytkownik go scalił. Po rebase `test_rest_integrations.py` + `test_webhooks.py`: **31 passed**, Ruff, CI i PostgreSQL integration zaliczone.

### E-mail 10.6 — bezpieczny sink Live Preview

- Manifest `business-studio.email-preview` deklaruje akcję wyłącznie dla Preview. Rejestr odrzuca tę akcję przy publikacji wydania/instalacji produkcyjnej.
- Provider wymaga jawnie wybranego, aktywnego połączenia testowego bieżącego projektu. Sprawdza odbiorcę, temat, treść, długości i niedozwolone znaki; odrzuca nieznane pola.
- Sink nie otwiera połączeń sieciowych, nie odczytuje poświadczeń i nie zapisuje treści. Zwraca wyłącznie `accepted`, syntetyczny identyfikator testowy oraz `delivery_mode=test_sink`.
- Provider przyjmuje `idempotency_key` i `timeout_seconds` z trwałej kolejki. Ponieważ sink nie wykonuje zewnętrznego efektu, oba parametry nie zmieniają jego zachowania. Test integracyjny wykonuje `record.created` przez pełny worker kolejki.
- Workflow Engine zapisuje w historii tylko typ i status kroku integracji, nie payload ani wynik providera. Test Live Preview używa znacznika syntetycznej treści i potwierdza, że nie trafia on do odpowiedzi ani historii.
- PR #69 został przebazowany na zaktualizowany branch webhooków #68. Po rebase REST + webhook + email tests: **40 passed**, `WorkflowPanel`: **12 passed**, TypeScript Buildera i Ruff zaliczone. GitHub CI musi ponownie przejść przed scaleniem.
- Nie uruchomiono GitHub CI, testów SMTP, odbioru w przeglądarce, builda/startu Docker ani fizycznego Raspberry Pi. Brak rzeczywistej dostawy wiadomości oznacza, że 10.6 nie jest kompletnym konektorem e-mail.

## 10.7 — Import/Export Center

CSV/JSON zostało scalone przez PR #62. Runtime wymaga uprawnień, filtruje zakres `own`, pokazuje mapowanie i walidację, wiąże podgląd ze skrótem pliku, wykonuje zapis i audyt atomowo oraz ogranicza rozmiar i liczbę rekordów. Eksport jest strumieniowany i pomija wewnętrzne pola. CSV zabezpiecza przed formułami arkusza.

PR #72 z gałęzi `codex/stage-10-xlsx-transfer` jest otwarty do `main` (`e893b19`) i wymaga rebase po konflikcie dokumentacji. Import czyta pierwszy arkusz z nagłówkami w pierwszym wierszu, do 2 MiB, 500 rekordów i 100 kolumn. Kontrola archiwum ogranicza liczbę i rozmiary części oraz współczynnik kompresji; odrzuca niebezpieczne ścieżki, szyfrowanie, DTD/encje, formuły, makra, łącza zewnętrzne i osadzone pliki. Wymaga `defusedxml`; eksport używa trybu strumieniowego i zapisuje wartości jako tekst.

Lokalna regresja przed rebase: backend **344 passed, 6 skipped**, Vitest **260 passed** w 37 plikach, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check` i diff check zaliczone. Po rebase trzeba ponowić testy i CI.

Importy nie mają trwałego rejestru ani gwarancji idempotencji między osobnymi żądaniami; ponowny import może utworzyć kolejny rekord, jeśli model nie ma ograniczenia unikalności.

## 10.8 — harmonogram kalendarzowy

PR #70 dodaje harmonogram dzienny według lokalnej godziny i jawnej strefy IANA, zachowując istniejące interwały. Terminy są liczone według lokalnej daty i przechowywane jako UTC; zaległe uruchomienia scalają się do jednego najnowszego terminu. Godzina nieistniejąca przy rozpoczęciu czasu letniego jest pomijana; powtórzona przy jego końcu uruchamia się raz przy pierwszym wystąpieniu. Migracja dodaje nullable kolumny `daily_time` i `timezone`; `tzdata` zapewnia IANA w systemach bez niej. Lokalnie po rebase: backend `test_blueprint.py` + `test_runtime.py` **184 passed**, Builder **11 passed**, TypeScript czterech projektów, Ruff, GitHub CI i PostgreSQL integration zaliczone.

## 10.9 — integracje w Workflow Designer

Skumulowana gałąź e-maila wybiera aktywny, wersjonowany manifest i jego akcję w kroku workflow. Builder pokazuje typowane pola wejściowe manifestu, wiąże je z referencjami workflow i wybiera połączenie testowe bieżącego projektu dla REST/e-mail. Blueprint przypina wersję i SHA-256 manifestu; nie zapisuje sekretów ani dowolnego URL. Zmiana treści przypiętego manifestu wymaga jawnego potwierdzenia aktualizacji. Lokalna weryfikacja gałęzi #69: backend **40 passed**, `WorkflowPanel` **12 passed**, TypeScript Buildera i Ruff zaliczone; CI po rebase oczekuje na wynik.

## 10.10 — monitoring workflow

PR #71 dodaje podgląd do 50 ostatnich trwałych zadań Live Preview, statusów, retry, historii, heartbeat oraz maskowanie typowych sekretów. Retry dotyczy tylko zadań `failed` i jest ponownie weryfikowane przez Runtime. Po rebase na scheduler #70: backend **90 passed**, `WorkflowPanel` + prezentacja wykonania **14 passed**, TypeScript Buildera, Ruff, GitHub CI i PostgreSQL integration zaliczone. Po scaleniu #70 bazę #71 należy przenieść na `main` i potwierdzić CI ponownie.

## Kolejność dalszej pracy

1. Poczekać na nowe zielone CI dla #68, scalić go do gałęzi REST Runtime i dopiero potem scalić #69 po zielonym CI.
2. Poczekać na zielone CI #70 i scalić scheduler do `main`.
3. Po #70 zmienić bazę #71 na `main`, ponownie sprawdzić CI i scalić monitoring.
4. Przebazować #72 XLSX na najnowsze `main`, uruchomić testy i CI, a potem scalić osobno.
5. Zweryfikować syntetyczne scenariusze Preview, PostgreSQL i ręczny odbiór interfejsu; testy lokalne nie zastępują CI ani testu fizycznego Raspberry Pi.

Żadna z tych prac nie modyfikuje CCRM, Smart Home Registry, produkcyjnych środowisk ani danych klientów.
