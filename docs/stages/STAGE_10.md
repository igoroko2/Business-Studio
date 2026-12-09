# Etap 10 — Integrations Hub & Automation

**Stan:** etap w toku. Najnowszy `origin/main` to `c84d1e2` po scaleniu PR #62. Zmiany pozostają podzielone na małe PR-y; nie wykonuję automatycznego merge.

## 10.1 — trwała kolejka workflow

Gałąź `codex/stage-10-workflow-queue` dodaje kolejkę/outbox w bazie Runtime, bez dodatkowego brokera:

- Zdarzenia CRUD są zapisywane w tej samej transakcji co zmiana danych. Głębokość łańcucha zdarzeń jest ograniczona do 100.
- Stany zadań: `pending`, `running`, `completed`, `failed`. Dzierżawa trwa 120 sekund i odnawia się co około 40 sekund, co pozwala odzyskać zadanie po awarii procesu.
- Retry ma exponential backoff z jitterem, maksymalnie 5 prób, bazowe opóźnienie 5 sekund i limit 1 godziny. Błędy trwałe trafiają do terminalnego `failed` z datą dead-letter.
- Przegapione sloty harmonogramu są scalane do pojedynczego uruchomienia dla najnowszego terminu.
- Zapis w Runtime korzysta z klucza idempotencji związanego z jobem, workflow i krokiem; utworzone zdarzenia są outboxem tej samej transakcji. Zewnętrzny provider musi honorować przekazany klucz idempotencji; Runtime nie gwarantuje exactly-once poza własną bazą.
- Limit wykonania workflow wynosi 300 sekund i jest sprawdzany przed każdym krokiem. Hostowy provider musi egzekwować otrzymany timeout, bo Runtime nie może bezpiecznie przerwać dowolnego synchronicznego callable Pythona.
- Payload jest przechowywany do wznowienia pracy, czyszczony po sukcesie; terminalne joby są usuwane po 30 dniach lub po przekroczeniu 10 000 wierszy. Aktywne joby nie są usuwane.
- Admin API umożliwia odczyt ograniczonej listy jobów oraz jednorazowe ponowienie terminalnego `failed` zadania dla bieżącego Blueprintu. Historia wykonania workflow zawiera `job_id`.

Rebase na `origin/main` po PR #62 automatycznie połączył zmiany kodu. Konflikty dokumentacji zostały ręcznie uzgodnione. Po rebase trzeba ponownie uruchomić pełną regresję. Wynik sprzed rebase: backend **342 passed, 6 skipped**, Ruff oraz diff check zaliczone; pominięte testy wymagają PostgreSQL przez `TEST_DATABASE_URL`.

Ograniczenia: brak UI monitorowania kolejki. Retry API nie rejestruje jeszcze oddzielnego audytu operatora; pełna tożsamość użytkownika zależy od SEC-02. Nie wykonano testów na fizycznym Raspberry Pi.

## 10.2–10.6 — katalog i konektory

Istnieją osobne gałęzie `codex/stage-10-integration-registry`, `codex/stage-10-connection-manager`, `codex/stage-10-rest-connector`, `codex/stage-10-rest-runtime`, `codex/stage-10-webhooks` i `codex/stage-10-email-connector`. Gałęzie są stosowane kolejno i modyfikują część tych samych plików Runtime/Workflow. Najpierw należy przejrzeć i scalić 10.1, potem przebazować 10.2 na aktualną bazę.

- **10.2 Rejestr:** wersjonowane manifesty i typowane kontrakty, bez dynamicznego importu kodu ani sekretów w Blueprint. Aktualny katalog providerów nie wykonuje jeszcze kodu konektora.
- **10.3 Connection Manager:** oddzielne połączenia testowe/produkcyjne, przechowywanie i rotacja sekretów, testowanie połączeń oraz audyt.
- **10.4 REST:** lista dozwolonych hostów, ochrona SSRF, timeouty, limity, paginacja i maskowanie sekretów.
- **10.5 Webhooki:** podpisy, ochrona przed replay, idempotencja, retry i historia.
- **10.6 Email:** testowy sink; żadne testy nie mogą wysyłać prawdziwych wiadomości.
- **Kalendarze:** nie są rozpoczęte; wymagają bezpiecznego środowiska testowego i uzasadnionego priorytetu.

## 10.7 — Import/Export Center

CSV/JSON zostało scalone przez PR #62 (`c84d1e2`). Runtime wymaga uprawnień, filtruje zakres `own`, pokazuje mapowanie i walidację, wiąże podgląd ze skrótem pliku, wykonuje zapis i audyt atomowo oraz ogranicza rozmiar i liczbę rekordów. Eksport jest strumieniowany i pomija wewnętrzne pola. CSV zabezpiecza przed formułami arkusza.

XLSX jest na `codex/stage-10-xlsx-transfer` jako pojedynczy commit `601c58b` nad bieżącym `main`. Import czyta pierwszy arkusz z nagłówkami w pierwszym wierszu, do 2 MiB, 500 rekordów i 100 kolumn. Kontrola archiwum ogranicza liczbę i rozmiary części oraz współczynnik kompresji; odrzuca niebezpieczne ścieżki, szyfrowanie, DTD/encje, formuły, makra, łącza zewnętrzne i osadzone pliki. Wymaga `defusedxml`; eksport używa trybu strumieniowego i zapisuje wartości jako tekst.

Lokalna regresja gałęzi XLSX przed zmianą samego commita bazowego: backend **344 passed, 6 skipped**, Vitest **260 passed** w 37 plikach, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check` i diff check zaliczone. GitHub CI, audyt pip-audit dla kandydata i odbiór UI nie zostały jeszcze wykonane. Gałąź należy zgłosić osobnym PR po scaleniu zależnej podstawy.

Importy nie mają trwałego rejestru ani gwarancji idempotencji między osobnymi żądaniami; ponowny import może utworzyć kolejny rekord, jeśli model nie ma ograniczenia unikalności.

## 10.8–10.9 — scheduler i monitoring

Kolejka 10.1 stanowi podstawę do schedulerów. Pozostaje obsłużyć strefy czasowe, blokady współbieżności, zaległe uruchomienia i historię ponowień. Monitoring ma pokazywać status, czas, błędy i retry, z maskowaniem danych poufnych. Operacje zewnętrzne nie mogą być deklarowane jako exactly-once bez idempotentnego kontraktu danego providera.

## Kolejność dalszej pracy

1. Dokończyć rebase 10.1, powtórzyć backend/Ruff i udostępnić gałąź do draft PR.
2. Po aktualizacji 10.1 przebazować 10.2, zweryfikować i udostępnić do osobnego PR.
3. Przechodzić kolejno przez Connection Manager, REST, webhooki i e-mail, uruchamiając testy i CI dla każdego PR.
4. Dodać scheduler/monitoring oraz testy odporności i PostgreSQL.
5. Zweryfikować przepływy w syntetycznym Preview i ręcznie w interfejsie.

Żadna z tych prac nie modyfikuje CCRM, Smart Home Registry, produkcyjnych środowisk ani danych klientów.
