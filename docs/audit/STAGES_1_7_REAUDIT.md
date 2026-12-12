# Audyt ponowny Business Studio — etapy 1–7

> **Punkt bazowy, nie pełny audyt bieżącego `main`:** wnioski poniżej dotyczą commita po PR #27 (2026-12-08). Kolejne PR-y zmieniły wiele z wymienionych obszarów. Nie używaj starych statystyk, list braków ani rekomendacji jako bieżących; sprawdź [`FINDINGS_REGISTER.md`](FINDINGS_REGISTER.md) i [`PROJECT_STATUS.md`](../PROJECT_STATUS.md), a przed zamknięciem findingu ponownie zbadaj kod/testy na świeżym `main`.

**Data:** 2026-12-08
**Zakres kodu:** main po scaleniu PR #27, commit 45327e6b397e6d773f8076d47be77b55fc888b64.
**Zakres:** backend, Blueprint, Builder, Runtime UI, Live Preview, licencjonowanie, deployment, backup/restore, dokumentacja, testy i CI.
**Poza zakresem:** nie scalone zmiany z innych gałęzi, CCRM, Smart Home Registry, produkcyjne wdrożenia i dane klientów.

## Wniosek ogólny

Etapy 1–7 dostarczyły działający fundament techniczny: wersjonowany Blueprint, podstawowy edytor, dynamiczny model danych, Runtime z RBAC, deklaratywne workflow, odizolowany Live Preview, licencje offline i API Deployment Managera.

Repozytorium nie spełnia jeszcze obietnicy kompletnej, komercyjnej platformy Low-Code/No-Code. Builder nie zapisuje ani nie otwiera projektu, publikowanie i wdrażanie nie są podłączone do jego interfejsu, interakcje Canvas są ograniczone, a Runtime obsługuje głównie listowanie i tworzenie rekordów. Zabezpieczenia użytkowników pozostają oparte o wspólny token na rolę. Workflow nie mają trwałej kolejki ani ponawiania.

Nie stwierdziłem krytycznej podatności P0 w sprawdzonym zakresie. Są jednak otwarte problemy blokujące bezpieczne wdrożenie u pierwszego klienta, w tym luka w egzekwowaniu reguł relacji w workflow.

## Co rzeczywiście działa

| Obszar | Stan potwierdzony w kodzie |
|---|---|
| Fundament i architektura | FastAPI, React/TypeScript, PostgreSQL, Docker i App Blueprint jako deklaratywny format. Kontrakty backendu waliduje Pydantic. |
| Blueprint i komponenty | Blueprint v1, ścisła walidacja, wspólny katalog komponentów dla Buildera i renderera, walidacja referencji oraz rejestr komponentów. |
| Builder | Dodawanie stron i komponentów, drzewo, zmiana kolejności strzałkami, podstawowe właściwości, model encji/pól, formularzowe definiowanie workflow, Undo/Redo (do 100 zmian), walidacja Blueprintu oraz start/odświeżanie/zatrzymanie Live Preview. |
| Model danych i Runtime | Dynamiczne tabele SQLAlchemy, PostgreSQL jako docelowa baza, migracje addytywne, ograniczenia i indeksy, CRUD API, walidacja wartości, RBAC po stronie backendu i zakres own przez created_by. |
| Workflow | Deklaratywne kroki, warunki, pętle, obsługa błędów, limity wykonania i historia uruchomień. Kroki danych przechodzą przez RecordStore. Integracje wywoływane są wyłącznie przez providery hosta. |
| Licencje | Podpisy offline Ed25519 v2, magazyn kluczy publicznych z kontrolowaną rotacją, identyfikacja aplikacji i instalacji, 14 dni przypomnień po wygaśnięciu, po tym read-only egzekwowane przez backend. Dane nie są usuwane. |
| Live Preview | Osobny proces Runtime, osobny plik SQLite i katalog roboczy na podgląd, losowy token, limity rozmiaru Blueprintu, liczby instancji i czasu bezczynności. Runtime UI korzysta z rzeczywistego API. |
| Deployment Manager | API tworzenia aplikacji, niezmienne wydania, budowa obrazu Runtime, osobna baza PostgreSQL dla aplikacji, przełączenie side-by-side, health check, rollback i zaszyfrowane kopie age z próbą odtworzenia. |
| CI | Workflow GitHub Actions dla backendu, frontendowego typecheck/test/build, obrazów i PostgreSQL 16. Budowanie ARM64 oraz QEMU smoke testy są dostępne. PR #27 poprawił lockfile npm i raportujące skany zależności. |

## Najważniejsze luki funkcjonalne

### Builder i ergonomia

- frontend/apps/builder/src/main.tsx uruchamia Builder bez wczytanego projektu. Builder.tsx nie ma klienta zapisu ani odczytu Blueprintu i nie korzysta z API wydań. Po odświeżeniu lub zamknięciu karty zmiany znikają.
- Brak projektów, listy projektów, automatycznego zapisu, ochrony przed utratą zmian i trwałej historii edycji.
- Canvas nie ma Drag & Drop, resize, snap-to-grid, grupowania, kopiowania/wklejania, wielu zaznaczeń, breakpointów responsywnych ani podglądu urządzeń. Strukturę i kolejność obsługuje się głównie przez paletę i strzałki drzewa.
- Inspector edytuje podstawowe props komponentu; nie ma zakładek danych, zdarzeń, uprawnień, walidacji czy responsywności.
- Nawigacja obejmuje tylko Strony, Model danych i Workflow. Brakuje w interfejsie ról/uprawnień, modułów, integracji, motywu, wydań i wdrożeń.
- Workflow panel jest formularzem z edytorem JSON dla warunków i kroków; nie jest wizualnym grafem i nie zapewnia wygodnego debugowania wykonania.
- Brak E2E obejmujących pełny proces użytkownika oraz brak testu wizualnego w przeglądarce w tym audycie.

### Aplikacja Runtime

- Runtime UI pobiera Blueprint i osobno listę każdej encji z domyślnym limitem 100 rekordów. Nie ma paginacji, filtrowania, wyszukiwania ani sortowania po stronie UI.
- Tabela wyświetla kolumny i dane, ale nie ma edycji ani usuwania rekordów. Formularz obsługuje tworzenie.
- Komponent button renderuje zwykły przycisk bez akcji. Blueprint nie może obecnie przypisać do niego workflow.
- Brak menu mobilnego, widoków responsywnych z konfiguracją per breakpoint, dashboardów/reportów i pełnego data binding.

### Moduły komercyjne

Nie ma Module Registry, modułów CRM/Sales/Projects/Inventory/Documents/Invoices ani Template Library. To zakres etapu 9, a nie funkcje gotowe w etapach 1–7. Nie należy deklarować tych funkcji jako istniejących na podstawie samego modelu encji lub komponentów.

## Bezpieczeństwo i niezawodność

1. **SEC-02 — tożsamość użytkowników (otwarte, blokuje produkcję):** wdrożenie generuje jeden token i jeden user_id na rolę. Nie ma indywidualnych kont, wygaśnięcia/unieważniania tokenów ani sesji. Zakres own oznacza więc w praktyce całą rolę. Wymagania są przekazane w CODEX_HANDOFF.md; implementacja pozostaje wymagana najpóźniej w etapie 12 i przed klientem produkcyjnym.

2. **SEC-03 — walidacja regex (częściowo zabezpieczona):** wykrywanie zagnieżdżonych kwantyfikatorów blokuje m.in. (a+)+$, a wartość wejściowa jest ograniczona do 1000 znaków przy sprawdzaniu wzorca. Heurystyka przepuszcza jednak niejednoznaczne powtórzenia, np. (a|aa)+$. Nadal używane jest re.fullmatch bez limitu czasu; nie traktować ReDoS jako zamkniętego.

3. **SEC-08 — relacje w workflow (potwierdzona luka):** zwykłe API CRUD wywołuje RecordStore.assert_relation_targets, ale kroki CreateRecordStep i UpdateRecordStep w WorkflowExecutor wywołują bezpośrednio RecordStore.create/update. Workflow może zatem zapisać relację do rekordu, którego aktywna rola nie może odczytać. Kontrola dostępu do relacji musi być wspólna dla API i workflow.

4. **SEC-04 — publiczne trasy Studio w Runtime:** /api/info, /api/components, /api/blueprint/schema i /api/blueprint/validate są nadal montowane przez create_app w obrazie wdrożonego Runtime; middleware wymusza token tylko dla /api/runtime. Te trasy nie zwracają danych biznesowych, ale walidacja przyjmuje dowolne ciało żądania i brak wspólnego limitu rozmiaru stwarza niepotrzebną powierzchnię DoS.

5. **SEC-05/SEC-06 — Deployment i kontenery:** jedna statyczna wartość X-Deployment-Key chroni API, które steruje Docker Compose. Dostęp do Dockera daje uprawnienia zbliżone do roota hosta. Brakuje dziennika audytu operacji oraz części utwardzeń generowanego Compose (capabilities, read-only filesystem, no-new-privileges, limity zasobów, digesty obrazów). Dostęp powinien pozostać ograniczony do zaufanej sieci administracyjnej.

6. **Live Preview:** proces jest odrębny, lecz działa na tym samym hoście i koncie systemowym co Studio; nie jest odizolowany kontenerem ani sandboxem OS. Middleware workera aktualizuje plik aktywności przed weryfikacją tokenu, więc anonimowe żądania mogą podtrzymać bezczynny podgląd. Traktować go jako środowisko testowe zaufanego operatora, nie izolację dla niezaufanych Blueprintów.

7. **ENG-04/ENG-01/PERF-03 — wykonanie workflow:** harmonogram przesuwa next_run_at przed wykonaniem. Awaria po przejęciu terminu gubi wykonanie; brak trwałej kolejki, retry, heartbeat i idempotencji. Eventy workflow są wykonywane synchronicznie po zapisie CRUD, a skutki wcześniejszych kroków nie są wycofywane przy błędzie. Wymagania kolejki dla etapu 10 są przekazane, ale dokumentacja nie zamyka tych ustaleń.

8. **Backupy:** kopie PostgreSQL są szyfrowane i weryfikowane przez próbne odtworzenie w CI/Deployment Managerze. Nie zastępuje to kopii poza urządzeniem; katalog Studio zawiera także rejestr, konfigurację i skróty tokenów. Nie przeprowadzono odtworzenia na fizycznym Raspberry Pi ani testu awarii całego urządzenia.

## Ustalenia bazowe, które zmieniły status

- **SEC-01:** walidator Blueprintu blokuje rolom nieadministracyjnym DELETE own na encjach będących celem relacji cascade/set_null. Poprzedni raport opisywał stan przed tą poprawką. Ograniczenie jest zachowawcze (wymaga all albo restrict), ale blokuje opisany scenariusz konfiguracji.
- **SEC-07:** API CRUD ukrywa różnicę między brakującym i niedostępnym celem relacji. Nie obejmuje to ścieżki workflow — patrz SEC-08.
- **DATA-01:** walidator obecnie egzekwuje domyślne długości tekstu oraz zakres integer i decimal zgodne z kolumnami. Testy graniczne istnieją. Lokalne testy PostgreSQL nie były wykonywane; zachowanie specyficzne dla drivera weryfikuje job PostgreSQL.
- **ENG-01:** przekroczenie limitu eventów nie rzuca już wyjątku HTTP po zapisaniu rekordu; zwracany jest wpis failed. Nie zapewnia to atomowości ani odzyskiwania po awarii.
- **ENG-02/ENG-03:** walidator sprawdza encję kroku delete_record, a integracje bez rejestru hosta zgłasza jako ostrzeżenie; prefiks business_studio_ jest zarezerwowany dla tabel wewnętrznych.
- **PERF-01/PERF-02:** tabele generowane mają indeks na created_by i kolumnach relacji; historia workflow ma retencję czasową i limit liczby wierszy.
- **OPS-01/OPS-02:** PostgreSQL CI i obsługa AMD64/ARM64 są dodane. QEMU nie potwierdza jeszcze działania na fizycznym Pi 5.
- **OPS-03:** PR #27 jest scalony. Skanowanie pip/npm działa w trybie raportowania i w aktualnym PR podało zero znalezisk. Skanowanie sekretów oraz obrazów kontenerów nie jest wdrożone; polityka nadal nie blokuje nowych HIGH/CRITICAL.

## Wyniki weryfikacji

- Lokalnie: python -m ruff check backend — **All checks passed**.
- Lokalnie: pytest -q na Pythonie **3.15** — **159 passed, 5 skipped, 2 deprecation warnings**. Pominięte przypadki wymagają lokalnego TEST_DATABASE_URL z PostgreSQL.
- GitHub Actions po scaleniu PR #27 na commicie 45327e6: CI run **48066062193**, PostgreSQL integration **48066062258** i multi-arch build **48066061882** — wszystkie zakończone sukcesem. CI używa Pythona 3.12 i uruchamia frontend typecheck/test/build oraz budowę obrazów.
- Lokalnie brak CLI npm i Docker, więc frontend i kontenery nie były uruchamiane na tym komputerze. Potwierdzeniem są powyższe runy GitHub, nie lokalny test.
- ARM64 weryfikowano emulacją QEMU. Nie wykonano testów na fizycznym Raspberry Pi 5.
- Nie wykonano E2E Playwright ani wizualnej inspekcji przez przeglądarkę. Użytkownik wcześniej zastrzegł, że sam obsługuje przeglądarkę; wnioski UI wynikają z kodu i przekazanych zrzutów.

## Dokumentacja wymagająca uwagi

- docs/LICENCJE.md opisywał już nieaktualny format v1 i API LicenseManager(public_key); bieżący Runtime wymaga formatu v2 oraz TrustStore. Dokument zaktualizowano w tym PR.
- Starsze dokumenty docs/audit/SECURITY_AUDIT.md i FINDINGS_REGISTER.md opisywały przegląd bez frontendu i bez uruchamiania testów. Ten raport zastępuje ich nieaktualne podsumowanie zakresu i statusów.
- README oznacza etapy 1–7 jako „gotowe”; oznacza to historyczne scalenie PR-ów, nie spełnienie komercyjnych kryteriów akceptacji. Dopisano to zastrzeżenie.

## Rekomendowany plan dalszej pracy

1. **Najpierw naprawić SEC-08** wspólną walidacją relacji na ścieżkach CRUD i workflow; dodać test autoryzacji przed użyciem w klienckich wdrożeniach.
2. **Etap 8.1 — trwałość projektu:** model projektu, zapis/odczyt/automatyczny zapis, wykrywanie niezapisanych zmian i odzyskiwanie po błędzie. Nie deklarować Buildera jako używalnego przed ponownym otwarciem projektu bez utraty zmian.
3. **Etap 8.2 — App Shell i Design System:** spójna nawigacja, stany, dostępność, responsywność i panele; zachować oddzielny motyw aplikacji klienta.
4. **Etap 8.3 — Canvas i Inspector:** hierarchia, wybór, dodawanie/przenoszenie elementów, undo/redo i konfiguracja danych bez ręcznej edycji JSON w typowym procesie.
5. **Etap 8.4 — integracja Runtime:** listowanie z paginacją, tworzenie/edycja/usuwanie, akcje przycisków i powiązania z workflow; każda akcja sprawdzana przez backend.
6. **Etap 8.5 — kryteria użytkowe:** scenariusz syntetycznego CRM od nowego projektu przez model, formularz i tabelę do Live Preview, zapis/ponowne otwarcie oraz wdrożenie testowe; dodać E2E dla krytycznej ścieżki.
7. Zachować otwarte przekazania: SEC-02 przed klientem produkcyjnym; ENG-04/PERF-03 w etapie 10; security/container hardening i zewnętrzne backupy przed wdrożeniami.

## Gotowość

- **Rozwój Buildera (etap 8):** można kontynuować na gałęzi roboczej; pierwszym warunkiem powinien być zapis i ponowne otwarcie projektu oraz testy UX całego przepływu.
- **Etap 9:** nie zaczynać deklarowania kompletnych modułów, zanim Builder nie potrafi utrwalić projektu i połączyć danych z Runtime.
- **Pierwszy klient produkcyjny:** **niegotowy** do czasu wdrożenia indywidualnych tożsamości i sesji (SEC-02), ograniczenia tras Studio/Deployment, sprawdzenia backupu poza urządzeniem, utwardzenia kontenerów oraz testu wdrożenia i odtworzenia w docelowym środowisku. SEC-08 zamknięto później w PR #35.

## Aktualizacja po PR #28–#32 i poprawce SEC-08 w toku

Ten dodatek odróżnia pierwotny audyt `main` po PR #27 od późniejszego stanu. PR #28–#32
zostały scalone; PR #32 ma pięć zielonych kontroli GitHub Actions.

- **BUILDER-01:** częściowo rozwiązane. Builder ma trwałe projekty, autosave, rewizje,
  przywracanie i archiwizację. Publikowanie i wdrażanie nie są jeszcze w pełni połączone
  z Builderem; obowiązuje też ręczny odbiór Etapu 8.
- **RUNTIME-01:** częściowo rozwiązane. Tabele mają wyszukiwanie, konfigurowany filtr i
  sortowanie oraz lokalne stronicowanie. Runtime nadal wczytuje domyślnie najwyżej 100
  rekordów; brakuje stronicowania serwerowego i edycji/usuwania w UI. Przycisk potrafi
  uruchomić ręczny workflow, ale ten endpoint jest ograniczony do administratora.
- **DOC-01:** zamknięte dokumentacyjnie; `docs/LICENCJE.md` opisuje format v2 i TrustStore.
- **SEC-08:** poprawka na gałęzi `codex/fix-workflow-relation-security` centralizuje
  kontrolę relacji w `RecordStore.create/update`, dzięki czemu dotyczy API i workflow.
  Dwa testy regresji oraz pełny lokalny backend przechodzą (**207 passed, 5 skipped**,
  2 ostrzeżenia deprecacyjne). Zgłoszenie pozostaje otwarte do PR, zielonego CI i scalenia.
- **Pozostałe blokery produkcji** obejmują SEC-02 (indywidualne konta i sesje), SEC-04/05,
  hardening kontenerów, kopie poza urządzeniem oraz test wdrożenia/odtworzenia na docelowym
  sprzęcie. Emulacja ARM64 nie jest testem fizycznego Raspberry Pi 5.

Nie wykonano ręcznej inspekcji w przeglądarce ani testu użytkowego; użytkownik obsługuje
przeglądarkę samodzielnie. Ta aktualizacja nie zmienia statusu żadnej niezweryfikowanej
funkcji na „zamknięta”.

## Aktualizacja po scaleniu PR #35

- **SEC-08 — zamknięte:** PR #35 przeniósł kontrolę widoczności relacji do `RecordStore.create/update`, wspólnie dla API i workflow. Dwa testy regresji obejmują tworzenie i aktualizację przez workflow. CI oraz PostgreSQL integration PR #35 zakończyły się powodzeniem; merge commit `ecaf3d59347915a94878b9086bf364ddc0491b6e`.
- **RUNTIME-01 — nadal otwarte:** kandydat `codex/stage-8-runtime-table-query` dodaje serwerową paginację, wyszukiwanie, filtrowanie, sortowanie i total z zachowaniem `own`. Zmiana nie jest jeszcze scalona; lokalnie backend 211 passed/5 skipped, frontend 126 passed, TypeScript, Ruff i buildy Vite zaliczone. Pięć testów wymaga PostgreSQL CI.
- **Gotowość produkcyjna:** nadal blokują ją m.in. SEC-02, SEC-04/05, hardening kontenerów, kopia poza urządzeniem oraz test wdrożenia i odtworzenia. Nie wykonano testów na fizycznym Raspberry Pi ani odbioru użytkownika w przeglądarce.
