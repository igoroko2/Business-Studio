# Status Business Studio

## Aktualny etap

- **Etap:** 8 — Professional Builder & UI/UX.
- **Podetap:** 8.8 — Data Binding Designer, częściowo wdrożony. PR #28–#44 są scalone; odbiór 8.7 i cały Etap 8 pozostają otwarte.
- **Baza audytu:** `origin/main` na `13ac34c2e7fe42e7ddeb7e2925f3d7ca1852a998` (merge PR #44).
- **Bieżąca gałąź:** `codex/stage-8-workflow-collapse-all` jest stacked na `codex/stage-8-workflow-history-ux`, dalej na `codex/stage-8-command-palette` i `codex/stage-8-form-workflow-bindings`. Dodaje zbiorcze zwijanie/rozwijanie konfiguracji kroków. Vitest **207 passed**, Builder TypeScript i build — zaliczone.
- **Gałąź `codex/stage-8-workflow-history-ux`:** poprawia prezentację historii uruchomień (status, wyzwalacz, czas i polskie nazwy kroków); Vitest **207 passed**, Builder TypeScript i build — zaliczone.
- **Gałąź `codex/stage-8-command-palette`:** dodaje wyszukiwarkę stron, projektów, narzędzi i poleceń pod `Ctrl/⌘K`. Lokalnie: Vitest **204 passed**; TypeScript czterech projektów, build Buildera i `git diff --check` — zaliczone. Pełny backend **237 passed, 5 skipped** został zaliczony na poprzedniej gałęzi (kod backendu nie zmienił się).
- **Gałąź `codex/stage-8-form-workflow-bindings`:** wypchnięta do `origin` z commitami `d61ef69` i `3b58a14`. GitHub connector odmówił otwarcia draft PR (403 `Resource not accessible by integration`); lokalny `gh` ma nieprawidłowy token. Wymaga ręcznego utworzenia PR oraz CI.
- Draft PR-y dla gałęzi etapów 8.5/8.8 nie zostały utworzone: integracja GitHub zwraca 403, a lokalny `gh` ma nieprawidłowy token. CI tych zmian pozostaje niewykonane.
- **PR #44:** scalony do `main` merge commitem `13ac34c`; blokuje usuwanie używanych encji i pól.
- **PR #43:** scalony do `main` merge commitem `11008df`; dodaje agregacje wykresów i renderowanie liniowe/kołowe we wspólnym rendererze.
- **PR #42:** scalony do `main` merge commitem `e4bbff1`; obsługuje daty ISO jako wyniki workflow i wartości początkowe pól formularza.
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
- Ograniczenia: wykonanie z przycisku jest admin-only. Kandydat `codex/stage-8-form-workflow-bindings` dodaje wiązanie parametrów z pól formularza na tej samej stronie; niewiązane wartości nadal podaje się przy uruchomieniu. Funkcja wymaga PR/CI.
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

## Pozostałe braki do Etapu 8

1. Canvas nie ma współrzędnego freeform. Ustawienia lock/hide są lokalne dla przeglądarki, nie synchronizują się między urządzeniami.
2. Na gałęzi `codex/stage-8-form-workflow-bindings` parametry manualnego workflow można wiązać z kompatybilnymi polami formularzy na tej samej stronie; niewiązane parametry nadal są podawane przy uruchomieniu. Funkcja wymaga ręcznego PR/CI i pozostaje ograniczona do administratora. Inne akcje przycisku nie są jeszcze dostępne.
3. Workflow Designer pokazuje wyzwalacz, sekwencję kroków i rozgałęzienia IF/ELSE w układzie zgodnym z drzewiastym Blueprintem; kroki można przesuwać góra/dół, zwijać pojedynczo i zbiorczo. Nie ma dowolnego łączenia węzłów ani osobnego modelu krawędzi. `for_each` i `try_catch` mają formularze; integracje nadal wymagają zaawansowanego JSON. Kandydat `codex/stage-8-workflow-history-ux` dodaje czytelne statusy, wyzwalacze i czas wykonania. Test i historia w UI są ograniczone do aktywnych workflow ręcznych w bieżącym Preview.
4. Motyw klienta i responsywne nadpisania są już dostępne; wymagają jeszcze ręcznego sprawdzenia wizualnego po stronie użytkownika.
5. ERD jest podglądem relacji, a nie edytorem ich kierunku/kardynalności. Ostrzeżenia schematu są Blueprint diffem, nie planem względem konkretnej bazy wdrożenia.
6. Brakuje rejestru modułów i biblioteki szablonów. To zakres Etapu 9, nie bieżącej implementacji Etapu 8.
7. Nie ma testów E2E przeglądarki ani konfiguracji Playwright/Cypress. Istnieją testy jednostkowe i integracyjne.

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

## Następne zadanie

Gałęzie `codex/stage-8-form-workflow-bindings`, `codex/stage-8-command-palette`, `codex/stage-8-workflow-history-ux` i `codex/stage-8-workflow-collapse-all` wymagają odrębnych, stacked draft PR-ów i CI; integracja GitHub aktualnie odmawia utworzenia PR (403), a lokalny token `gh` jest nieważny. Kontynuować brakujące wiązania 8.8 oraz automatyczny odbiór 8.7 na danych syntetycznych. Przygotować checklistę publikacji i testowego wdrożenia. Deployment Manager nie jest włączony w Compose urządzenia testowego; nie montować Docker socketu jako obejścia. Ręczny odbiór w przeglądarce i test na fizycznym Raspberry Pi pozostają niewykonane.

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

## Kontynuacja 8.8 — parametry workflow z bieżącego formularza

- Bieżąca gałąź `codex/stage-8-form-workflow-bindings` dodaje Inspector do wiązania parametrów aktywnego manualnego workflow z typowanymi polami formularza z tej samej strony.
- Runtime zbiera wartości bieżącej sesji bez ich utrwalania; stan resetuje się po zmianie strony albo testowanej roli, by nie przenosić wartości między formularzami Preview. Brak wymaganej wartości blokuje uruchomienie; pozostałe niewiązane parametry nadal są podawane przy uruchomieniu. Backend nadal ogranicza wywołanie do administratora.
- Blueprint waliduje akcję, workflow, deklarację parametru, stronę i formularz, obecność pola w formularzu oraz zgodność typów. Ochrona zmian schematu uwzględnia referencje z tych powiązań.
- Lokalnie: backend **237 passed, 5 skipped**; Vitest **201 passed** w 26 plikach; Ruff, cztery projekty TypeScript, produkcyjne buildy Vite obu UI i `git diff --check` — zaliczone. Pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`; pozostały dwa ostrzeżenia deprecacyjne.
- Push i GitHub Actions dla tej gałęzi pozostają do wykonania. Nie wykonano odbioru w przeglądarce ani testu fizycznego Raspberry Pi. Etap 8.8 jest częściowy; 8.7 i cały Etap 8 pozostają otwarte.

## Kontynuacja 8.14 — wyszukiwarka poleceń Buildera

- Bieżąca gałąź `codex/stage-8-command-palette` jest oparta o `codex/stage-8-form-workflow-bindings` i dodaje widoczne polecenie wyszukiwania oraz skrót `Ctrl+K`/`⌘K`.
- Paleta przeszukuje strony, projekty, narzędzia i aktywne akcje Buildera. Obsługuje wyszukiwanie bez polskich znaków diakrytycznych, nawigację strzałkami, Enter, Escape oraz pułapkę fokusu. Niedostępne akcje są wyłączone i mają wyjaśnienie.
- Nie uruchomiono przeglądarki zgodnie z instrukcją użytkownika; interfejs wymaga ręcznego odbioru.
- Lokalnie: Vitest **204 passed** w 27 plikach, TypeScript czterech projektów, produkcyjny build Buildera i `git diff --check` — zaliczone. Ta gałąź nie zawiera zmian backendu.
- Gałąź nie została jeszcze wypchnięta. PR wymaga najpierw utworzenia/scalenia bazowego PR wiązań formularzy albo ustawienia bazy jako `codex/stage-8-form-workflow-bindings`.
