# Etap 10 — Integrations Hub & Automation

**Stan:** etap 10 w toku. `origin/main` to `43c6470` po PR #70 (scheduler). PR #63 i #64 również są w `main`. PR #68–#69 zostały scalone w gałęziach stosu, a PR #71 w gałęzi schedulera; nie oznacza to automatycznego włączenia ich zmian do `main`. PR #72 jest jedynym otwartym PR-em i jest przebazowywany na aktualny `main`.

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

PR #63 scala kolejkę do `main`. GitHub CI run #189 i PostgreSQL run #84 zaliczone. Poprawka `claim_workflow_effect` używa `RETURNING`; trzy lokalne testy regresyjne, Ruff i diff check zaliczone. Pełny lokalny backend suite po poprawce nie został ukończony.

Ograniczenia: brak UI monitorowania kolejki. Retry API nie rejestruje oddzielnego audytu operatora; pełna tożsamość użytkownika zależy od SEC-02. Nie wykonano testów na fizycznym Raspberry Pi.

## 10.2 — wersjonowany rejestr integracji

Gałąź `codex/stage-10-integration-registry` dodaje deklaratywne manifesty oraz katalog API. Manifest opisuje identyfikator, wersję, kompatybilność, limity, metody uwierzytelniania, metadane poświadczeń, triggery, akcje i typowane wejścia/wyjścia. Rejestr odrzuca zduplikowane klucze JSON/wersje, nieznane pola i deklaracje punktów wejścia; nie importuje ani nie uruchamia kodu.

Builder zapisuje pin manifestu SHA-256, wersję i akcję w Blueprint. Walidator sprawdza dokładny pin, dostępność akcji, wymagane i nieznane pola, typy wartości oraz referencje. Deployment Manager ponawia walidację podczas tworzenia i publikacji wydania. Runtime porównuje pin z lokalnym rejestrem bezpośrednio przed wywołaniem wersjonowanej akcji i odrzuca brakujący albo zmieniony kontrakt. Wersjonowane akcje są wykonywane wyłącznie przez zaufaną mapę `RuntimeConfig.integration_actions` hosta. Stare, nieprzypięte akcje zachowują `RuntimeConfig.integrations`. Sekrety i ich wartości nie trafiają do Blueprintu. Katalog obecnie nie zawiera dostarczonych providerów; manifest sam w sobie nie zapewnia połączenia.

Pole `required_permissions` w manifeście jest obecnie deklaracją dla providera, a nie egzekwowanym uprawnieniem Runtime. Provider musi samodzielnie sprawdzić `RuntimePrincipal`; spójne mapowanie tych deklaracji do RBAC pozostaje otwarte. Nie należy traktować tego rejestru jako działającego konektora: w obrazie wdrożeniowym nie ma jeszcze providerów ani Connection Managera.

Rejestr został przebazowany na kolejkę 10.1; rebase połączył zmiany kodu i wymagał ręcznego uzgodnienia dokumentacji. Po zmianach kontroli pinów pełny backend: **364 passed, 6 skipped** (pominięte testy wymagają PostgreSQL). Ruff i `git diff --check` zaliczone. Vitest (**262 passed**), cztery projekty TypeScript, oba buildy produkcyjne UI i `pip check` zaliczyły się po rebase przed tą zmianą backendu; frontend i zależności nie były zmieniane później. Pozostały dwa ostrzeżenia deprecacyjne: OpenTelemetry i Starlette/httpx. Nie wykonano GitHub CI, odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

PR #64 włączył rejestr do `main` (`e893b19`). Nie zawiera on jeszcze dostarczonych providerów; te powstają w dalszych podetapach.

## 10.3–10.6 — konektory

Gałęzie są stosowane kolejno i modyfikują część tych samych plików Runtime/Workflow. PR #65 Connection Manager scalono do gałęzi rejestru, a #66 REST Connector do gałęzi Connection Manager; PR #67 REST Runtime scalono do gałęzi REST Connector. PR #68 Webhooks scalono do Runtime, a PR #69 email do Webhooks. Są to merge do bazowych gałęzi stosu, nie do `main`.

- **10.3 Connection Manager:** oddzielne połączenia testowe/produkcyjne, bezpieczne przechowywanie i rotacja sekretów, testowanie połączeń oraz audyt.
- **10.4 REST:** lista dozwolonych hostów, ochrona SSRF, timeouty, limity, paginacja i maskowanie sekretów.
- **10.5 Webhooki:** podpisy, ochrona przed replay, idempotencja, retry i historia.
- **10.6 Email:** testowy sink; żadne testy nie mogą wysyłać prawdziwych wiadomości.
- Kalendarze nie są rozpoczęte; wymagają bezpiecznego środowiska testowego i uzasadnionego priorytetu.

## 10.7 — Import/Export Center

CSV/JSON zostało scalone przez PR #62 (`c84d1e2`). Runtime wymaga uprawnień, filtruje zakres `own`, pokazuje mapowanie i walidację, wiąże podgląd ze skrótem pliku, wykonuje zapis i audyt atomowo oraz ogranicza rozmiar i liczbę rekordów. Eksport jest strumieniowany i pomija wewnętrzne pola. CSV zabezpiecza przed formułami arkusza.

PR #72 z gałęzi `codex/stage-10-xlsx-transfer` jest przebazowywany na `main` `43c6470`. Import czyta pierwszy arkusz z nagłówkami w pierwszym wierszu, do 2 MiB, 500 rekordów i 100 kolumn. Kontrola archiwum ogranicza liczbę i rozmiary części oraz współczynnik kompresji; odrzuca niebezpieczne ścieżki, szyfrowanie, DTD/encje, formuły, makra, łącza zewnętrzne i osadzone pliki. Wymaga `defusedxml`; eksport jest strumieniowy, ograniczony do 10 000 wierszy i zapisuje wartości jako tekst.

Po rebase na `43c6470` testy transferu XLSX: backend **14 passed**, Runtime UI **5 passed**, TypeScript Runtime UI, Ruff i `pip check` zaliczone. Nowe GitHub CI uruchomi się po wypchnięciu; odbiór UI pozostaje niewykonany.

Importy nie mają trwałego rejestru ani gwarancji idempotencji między osobnymi żądaniami; ponowny import może utworzyć kolejny rekord, jeśli model nie ma ograniczenia unikalności.

## 10.8 — harmonogram kalendarzowy

PR #70 dodaje codzienną godzinę lokalną z jawną strefą IANA, zachowując istniejące interwały. Terminy są liczone według lokalnej daty, zapisywane jako UTC, a zaległe uruchomienia są scalane do najnowszego należnego terminu. Nieistniejąca godzina przy rozpoczęciu czasu letniego jest pomijana; przy zakończeniu czasu letniego powtórzona godzina uruchamia się raz przy pierwszym wystąpieniu. Migracja dodaje nullable kolumny `daily_time` i `timezone`; `tzdata` zapewnia bazę IANA w systemach bez niej.

PR #70 jest scalony do `main` (`43c6470`); CI i PostgreSQL integration przeszły. Po rebase lokalne `test_blueprint.py` + `test_runtime.py`: **184 passed**, Builder **11 passed**, TypeScript wszystkich czterech projektów i Ruff zaliczone.

## 10.9 — integracje w Workflow Designer

Skumulowana gałąź e-maila dodaje wybór aktywnego, wersjonowanego manifestu i jego akcji w kroku workflow. Builder pokazuje typowane pola wejściowe, pozwala wiązać wartości z referencjami workflow i wybiera połączenie testowe bieżącego projektu dla REST/e-mail. Blueprint przypina wersję i SHA-256 manifestu; nie zapisuje sekretów ani dowolnego URL. PR #69 został scalony do gałęzi Webhooks, a nie do `main`.

## 10.10 — monitoring workflow

PR #71 jest scalony do gałęzi `codex/stage-10-scheduler` (`f1620c7`), ale `main` zawiera obecnie tylko schedulera z #70. Monitoring pokazuje historię i status wykonania z maskowaniem danych poufnych oraz kontrolowane ponawianie. Po rebase lokalnie: backend **90 passed**, `WorkflowPanel` + prezentacja wykonania **14 passed**, TypeScript Buildera i Ruff zaliczone; CI i PostgreSQL integration również przeszły na PR #71. Aby włączyć monitoring do `main`, potrzebna będzie aktualizacja/PR z gałęzią schedulera.

## Kolejność dalszej pracy

1. Dokończyć rebase #72 na `43c6470`, uruchomić testy i CI, a następnie scalić XLSX.
2. Przygotować PR z gałęzi stosu konektorów do `main`, jeżeli mają zostać dostarczone do głównej gałęzi.
3. Przygotować PR zawierający monitoring #71 do `main`; obecne scalenie #71 jest tylko do gałęzi schedulera.
4. Zweryfikować przepływy w syntetycznym Preview, ręcznie w UI i na PostgreSQL; nie deklarować testu fizycznego Raspberry Pi bez wykonania.

Żadna z tych prac nie modyfikuje CCRM, Smart Home Registry, produkcyjnych środowisk ani danych klientów.
