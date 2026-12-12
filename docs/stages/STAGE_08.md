# Etap 8 — Professional Builder & UI/UX

**Aktualny status (2026-12-12, `main` po PR #311):** Etap 8 pozostaje w toku. Automatyczne E2E pokrywają m.in. edycję i powiązania Blueprintu (#291–#292), obsługę klawiaturą (#304) i układ CRM na szerokości mobilnej (#305). Igor potwierdził na fizycznym Pi uruchomienie Buildera, tworzenie i przełączanie projektów z zachowaniem autosave, trwałość zmiany po restarcie kontenera oraz podstawowe działanie CRM z szablonu. Pełny odbiór 8.15, bezpieczne testowe wdrożenie/rollback i tryby katalogów po #272 nie są potwierdzone. Ocena wizualna frontendu została odłożona na koniec z decyzji Igora. Otwarte powiązane zadanie: #265 (wizualna konfiguracja akcji integracji). Szczegóły kolejki: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) i GitHub #229. Tabela i wpisy po niej zachowują historyczny stan z wcześniejszych PR-ów i nie są aktualną kolejką.

## Stan kryteriów akceptacji po PR #209

Sprawdzono przez GitHub API, że wszystkie wymienione PR-y są scalone do `main`. „E2E” oznacza headless Playwright w CI na danych syntetycznych, nie odbiór przez człowieka.

| Kryterium | Kod w `main` | Testy automatyczne (E2E) | Odbiór ręczny | Sprzęt |
| --- | --- | --- | --- | --- |
| 1. Utworzenie i ponowne otwarcie projektu bez utraty zmian | rejestr szkiców, autosave, przełączanie projektów; zapis bieżących zmian przed nowym projektem (#164); ponowienie przy błędzie listy projektów (#140) | #120, #164, #140; pełny scenariusz z ponownym otwarciem i sprawdzeniem encji, relacji, akcji i roli (#204) | Niewykonany | Smoke ARM64 przez QEMU (#168); brak Pi |
| 2. Menu, strony i komponenty na Canvas | projektant stron i menu, Canvas, warstwy | menu, motyw i telefon (#158); strona zagnieżdżona w menu (#204) | Niewykonany | — |
| 3. Encja klientów, formularz i tabela | model danych, bindingi formularzy i tabel, relacje | CRUD mini-CRM (#120); dwie encje z relacją, formularz, tabela z etykietą relacji (#204) | Niewykonany | — |
| 4. Akcja, workflow, wynik lub historia błędu | Workflow Designer, przycisk → workflow, wyniki jako wartości formularza (#154, #171, #184), krok, który zawiódł (#174, #175) | #126, #128, #133, #153, #173, #178; workflow `create_record` z przycisku (#204) | Niewykonany | — |
| 5. Role, wygląd i układ urządzeń | role i uprawnienia, motyw, układ responsywny | role w Preview (#124, #132); motyw i telefon (#158); rola „Handlowiec” i kontrolki mieszczące się w 390 px (#204) | Niewykonany | — |
| 6. Live Preview z izolowanymi danymi i przełączaniem roli | prawdziwy Runtime w osobnym workerze z izolowaną bazą | #124, #132, #204 | Niewykonany | — |
| 7. Walidacja Blueprintu przed publikacją | „Sprawdź Blueprint” z unieważnianiem wyniku po zmianie | #135 | Niewykonany | — |
| 8. Niezmienne wydanie, testowe wdrożenie, health check i rollback | wydania (#136), UI wdrożeń (#142), API Deployment Managera i tryb symulacji (#143), znacznik niepotwierdzonej kontroli zdrowia po nieudanej operacji (#206) | publikacja (#136); odmowa bez licencji (#142); wdrożenie, health i rollback w symulacji (#145); błędna licencja, nieudane wdrożenie i rollback z zachowaniem aktywnej wersji (#206) | Niewykonany | Symulacja nie uruchamia Runtime ani PostgreSQL. Prawdziwy deploy Dockera jest tylko w smoke CI (#146). Brak testu na Pi |

### Historyczne ograniczenia (snapshot po PR #209; status PR-ów i agentów nie jest bieżący)

- Role w Live Preview mają wspólny `user_id` (`preview-user`), więc zakresu `own` nie da się odróżnić między rolami w E2E podglądu. Pokrywają go testy backendu; pełny test wymaga ukończenia i odbioru SEC-02. Aktualny właściciel kolejki wynika z GitHub #229.
- Jednorazowe linki logowania z odpowiedzi wdrożenia nie są pokazywane w UI (zakres SEC-02).
- Backend: po nieudanym wdrożeniu lub rollbacku aktywne wdrożenie powinno dostać świeżą kontrolę zdrowia; historyczna notatka wskazywała to jako PR #215. Sprawdź bieżący kod/issue przed wznowieniem tego tematu. Do tego czasu UI pokazywało znacznik niepotwierdzonego stanu (#206).
- Wymagany odbiór ręczny: kryteria 1–8 klikane przez człowieka oraz kryterium 8 na fizycznym Raspberry Pi 5 z prawdziwym Dockerem.

## 1. Cel i granice

Usprawnić Business Studio Builder tak, aby integrator mógł bez ręcznej edycji JSON tworzyć, zapisywać, testować i przygotowywać aplikację CRM/ERP. Etap obejmuje ergonomię Buildera, pracę z Canvas, inspektor, powiązania danych, nawigację, role, wygląd aplikacji i testowanie.

Ten etap nie implementuje Module Registry, gotowych modułów CRM/HR/Magazyn, Integration Hub, BI ani Client Management Center. Należą one do późniejszych etapów. Etap 8 może przewidzieć dla nich miejsce w App Shell, ale nie może pokazywać przycisków udających gotową funkcjonalność. Kadry i płace oraz księgowość pozostają w backlogu modułów specjalistycznych; nie są pomijane, ale nie blokują pierwszego rejestru modułów i CRM.

## 2. Metoda audytu

- Sprawdzono dokumentację architektury, Blueprintu, workflow, licencji i Live Preview.
- Przejrzano Builder, Renderer, katalog komponentów, Data Model Panel, Workflow Panel, Runtime UI i backendowe API.
- Uruchomiono pełne lokalne testy backendu, frontendowe testy, typecheck oraz Ruff.
- Lokalny TestClient sprawdził statyczny Builder i podstawowe endpointy.
- Sprawdzono status PR #10 i bieżący `main`; poprawka routingu Preview jest scalona.
- Zrzuty interfejsu załączone przez użytkownika wykorzystano jako docelowy kierunek wizualny. Są makietami koncepcyjnymi, nie potwierdzeniem działania pokazanych modułów. Nie użyto przeglądarki zgodnie z instrukcją użytkownika.

## 3. Stan rzeczywisty w audycie bazowym

Poniższy opis dokumentuje stan repozytorium przed rozpoczęciem implementacji Etapu 8. Bieżący postęp i nowe funkcje są opisane w sekcjach 8.1–8.7.

### Działające elementy

- App Blueprint v1 opisuje metadane, encje, strony, role i workflow. Backend waliduje strukturę oraz powiązania.
- Katalog zawiera dziewięć definicji: stronę, kontener, kartę, tekst, przycisk, tabelę, formularz, wykres i wskaźnik.
- Builder i Runtime korzystają ze wspólnego renderera.
- Builder ma sekcje Strony, Model danych i Workflow, panel stron, paletę, drzewo warstw oraz panel właściwości.
- Model danych obsługuje podstawowe typy pól, wartości domyślne, wymagane i unikalne pola oraz relacje.
- Workflow Engine interpretuje ograniczony zestaw kroków po stronie backendu. W audycie bazowym panel pozwalał dodać kilka typów kroków, ale ich konfiguracja wymagała JSON.
- Live Preview uruchamia prawdziwy Runtime, pozwala wybrać rolę, ma oddzieloną bazę SQLite i można go odświeżyć lub zatrzymać.
- Backend zawiera implementacje licencji, Deployment Managera, backupu i rollbacku; w tym audycie sprawdzono ich testy, nie wykonano rzeczywistego wdrożenia ani odtworzenia PostgreSQL.

### Częściowo ukończone lub niedostępne przez Builder UI

- Role i uprawnienia istnieją w Blueprint/Runtime, ale Builder nie ma osobnego edytora ról.
- Właściwości tabeli, formularza i wykresu pozwalają wybrać encję i pola. Nie ma pełnego projektanta filtrów, sortowania, relacji, parametrów i źródeł wynikowych workflow.
- Runtime ma podstawowe reguły responsywne, ale Builder nie oferuje przełączania Desktop/Tablet/Mobile ani osobnych układów.
- Deployment Manager ma API, ale nie jest zintegrowany z ekranami Buildera.
- W Blueprint nie ma motywu aplikacji, modułów ani integracji jako wersjonowanych sekcji.

### Brakujące lub mylące zachowania

- **Historia szkiców miała tylko API.** Kandydat 8.4 dodaje dialog przeglądu stron po 25 wersji i przywracanie przez istniejący endpoint; niezapisane zmiany najpierw trafiają do historii, a przywrócenie tworzy kolejną niezmienną rewizję z optymistyczną kontrolą wersji.
- **Akcje przycisków są ograniczone.** Runtime uruchamia wskazany aktywny workflow ręczny; Builder nie przekazuje parametrów, a akcja nie skonfigurowana w Runtime była wcześniej widoczna jako aktywny przycisk bez działania. Kandydat 8.4 wyłącza takie przyciski i pokazuje wskazówkę konfiguracji. Canvas pozostaje edytorem i nie uruchamia workflow.
- **Canvas działa częściowo.** Komponenty można dodawać kliknięciem lub przeciągnąć do dozwolonego kontenera. Brakuje bezpośredniego resize, prowadnic/snap, zoomu, wielokrotnego zaznaczania, grupowania i kopiowania.
- **Workflow nie jest wizualny.** Kroki są listą; warunki i konfiguracje kroków edytuje się jako JSON. Brakuje test run i podglądu historii wykonania w Builderze.
- **Paleta i Inspektor są w trakcie poprawy.** Paleta ma wyszukiwarkę, kategorie, ikony i opisy; Inspektor nadal jest płaską listą pól. Drzewo pokazuje nazwę właściwości, jeśli jest dostępna, oraz mniejszy identyfikator techniczny.
- **Panel był sztywny — usprawniono w 8.2.** App Shell pozwala zwijać i zmieniać szerokość paneli, zachowuje preferencje lokalnie i ma układ dla węższych ekranów.
- **Pusta strona dawała mało wskazówek — usprawniono w 8.2.** Puste stany prowadzą do utworzenia strony lub pierwszego kontenera; formularz dodania strony nie używa już okna `prompt`.
- **Design System rozpoczęto w 8.2.** Builder ma tokeny, jawny jasny/ciemny motyw i oddzielenie CSS od Runtime. Wersjonowany motyw aplikacji klienta pozostaje do realizacji w 8.6.

## 4. Ocena zrzutów i główne problemy ergonomii

- Pasek górny łączy zmianę trybu, cofanie, walidację, Preview i status w jednej linii.
- Panel po lewej łączy listę stron, dodawanie komponentów i warstwy.
- Ramki Canvas są widoczne podczas wskazywania elementu lub dla zaznaczenia, a nie stale.
- Panel właściwości bez zaznaczenia pokazuje tylko ogólny komunikat.
- W wielu miejscach interfejs pokazuje identyfikatory techniczne zamiast nazw, które łatwo rozpoznać.
- W Runtime na zrzucie działa nawigacja, ale ten prosty projekt nie weryfikuje pełnego scenariusza CRM, zapisu danych ani workflow.

## 5. Rekomendowany kierunek produktu

Business Studio jest wewnętrznym narzędziem firmy wdrożeniowej, nie publicznym SaaS. App Shell powinien prowadzić integratora przez konfigurację projektu, a nie naśladować panel użytkownika końcowego. Można wykorzystać sekcyjną nawigację CCRM, ale nie kopiować jego ograniczenia do przełączania nazw i widoczności. Każda sekcja musi edytować rzeczywiste dane Blueprintu lub być jasno oznaczona jako niedostępna.

### Design System

- Centralne tokeny Buildera: powierzchnie, tekst, akcent, stany semantyczne, odstępy, typografia, obramowania i promienie.
- Jasny i ciemny motyw z jawnym wyborem użytkownika; oddzielne tokeny dla motywu Buildera i motywu projektowanej aplikacji klienta.
- Wspólne wzorce dla przycisków, formularzy, tabel, kart, zakładek, menu, dialogów, tooltipów, toastów, ładowania, błędów i pustych widoków.
- Widoczny focus, obsługa klawiatury, poprawne etykiety, stany disabled/loading i kontrast zgodny z WCAG AA.
- Gęstość informacji dopasowana do profesjonalnego edytora; bez dekoracyjnych gradientów i zbędnych animacji.

### App Shell

- Górny pasek: projekt, status zapisu, cofanie/ponawianie, tryb widoku, Live Preview i publikowanie.
- Lewy pasek narzędzi: działające sekcje Builder, Dane, Workflow, Uprawnienia i Motyw. Moduły, integracje oraz wydania pojawią się dopiero z działającą obsługą.
- Panel kontekstowy po lewej zmienia się zależnie od wybranej sekcji.
- Canvas lub właściwy edytor w środku.
- Inspector po prawej z możliwością zwijania i zmiany szerokości.
- Zapamiętywanie szerokości/zwinięcia paneli dla użytkownika.

### Canvas, biblioteka i Inspector

- Zachować jeden Renderer dla edytora i Runtime.
- Biblioteka komponentów: kategorie, wyszukiwanie, ikony, opisy i szybkie dodanie. Dodawanie kliknięciem pozostaje dostępne dla klawiatury.
- Najpierw dopracować zaznaczanie, kolejność i miejsce upuszczenia; następnie wdrożyć drag-and-drop oraz bezpieczne zagnieżdżanie. Zmiana układu musi być zapisywana w Blueprint i testowana z tym samym Runtime.
- Podczas edycji wyraźnie zaznaczać wybrany element; pokazywać ramki pozostałych komponentów dopiero po najechaniu lub w trybie warstw.
- Inspector grupować według zakładek Ogólne, Wygląd, Layout, Dane, Zdarzenia i Responsywność. Nie wyświetlać pól, których komponent nie obsługuje.
- Data Binding prowadzić przez wybór encji, pola, relacji, filtru, sortowania i agregacji; typowe zadania nie wymagają JSON ani SQL.

## 6. Plan podetapów Etapu 8

### 8.0 — Audyt bazowy — wykonany

- Weryfikacja kodu, dokumentacji i historii po PR #10.
- Pełne testy backendu/frontendu, typecheck i Ruff.
- Rejestr problemów i kryteria akceptacji.

### 8.1 — Zapis projektów i ochrona pracy — implementacja ukończona

- Trwały rejestr projektów i Blueprintów w Studio; zapis nie opiera się na `localStorage`.
- Autosave po 700 ms bezczynności, czytelny status, tworzenie/otwieranie projektów i przełączanie projektów.
- Drafty mają historię niezmiennych rewizji. Edycja robocza nie może modyfikować wersji opublikowanej; publikacja i wdrożenie pozostają kontrolowane przez Deployment Manager.
- Konflikty rozwiązujemy optymistyczną rewizją; nie nadpisujemy nowszego projektu. Archiwizacja jest odwracalna, projekt nie jest kasowany.
- Backend zwraca `409` wraz z bieżącą rewizją. UI pozwala wczytać wersję z serwera albo zachować lokalną wersję jako osobny projekt.
- SQLite Studio ma własną wersję schematu oraz trwały wolumen; uprawnienia pliku są ograniczane na systemach POSIX.
- Weryfikacja: 9 testów API/store i 5 testów frontendu; pełna regresja backendu/frontendu, typecheck, Ruff i buildy Vite przechodzą.
- Ręczny odbiór wyglądu w przeglądarce pozostaje nieprzeprowadzony zgodnie z wcześniejszą prośbą użytkownika.

### 8.2 — Design System i App Shell — implementacja ukończona

- Ustanowiono tokeny CSS, jawny motyw jasny/ciemny i udokumentowano oddzielenie Buildera od motywu aplikacji Runtime.
- Przeorganizowano nawigację na działające narzędzia Builder, Dane i Workflow; pozostałych obszarów roadmapy nie przedstawiono jako aktywnych funkcji.
- Nagłówek zawiera nazwę projektu, status zapisu i dostępne akcje; panele można zwijać i zmieniać ich szerokość myszy/klawiaturą. Preferencje są zapisywane lokalnie.
- Dodano responsywny układ samego App Shell, link pomijający nawigację i czytelne puste stany; tworzenie strony nie korzysta już z natywnego `prompt`.
- Weryfikacja w chwili wdrożenia App Shell: 65 testów frontendowych, cztery komendy TypeScript i build Buildera — zaliczone. Ręczna kontrola wizualna w przeglądarce pozostaje nieprzeprowadzona zgodnie z instrukcją użytkownika.

### Aktualna weryfikacja po 8.5–8.6

- Szczegółowe bieżące wyniki backendu, Ruff i TypeScript są w sekcji „8. Testy i ograniczenia audytu”.
- Poprzedni checkpoint frontendu (98 testów i buildy Vite) poprzedzał aktualne zmiany responsywne; nie należy traktować go jako ich weryfikacji.
- Nie wykonano interaktywnego odbioru Buildera ani testu na Raspberry Pi; użytkownik prosił, by nie używać przeglądarki.

### 8.3 — Biblioteka, Canvas i warstwy — w toku

- Zinwentaryzowano istniejący rejestr dziewięciu elementów; do dalszych rozszerzeń pozostają uniwersalne pola formularzy, nawigacja, modal/accordion, lista/tabela zaawansowana, kalendarz i komponenty interaktywne. Logika branżowa nie trafia do ogólnego katalogu.
- Dodano wyszukiwarkę, kategorie, opisy, ikony i szybkie dodawanie na podstawie aktywnego katalogu.
- Canvas przyjmuje przeciągane komponenty do kontenerów. Drzewo warstw pozwala zwijać gałęzie, zmieniać kolejność, zagnieżdżać i wyjmować elementy; istniejący reducer i wspólny Renderer zachowują Blueprint jako źródło układu.
- Katalog v1 zawiera ograniczone ustawienia Flex/Grid, kolumny, odstępy, padding i wymiary. Backend waliduje zakresy, a Runtime renderer stosuje te same właściwości. Starsze węzły bez nowych ustawień zachowują dotychczasowe renderowanie.
- Dodano resize zaznaczonego kontenera przez uchwyt Canvas lub klawiaturę, siatkę, prowadnice podczas resize i zoom 50–150%. Zmiany wymiarów trafiają do Blueprintu jako pojedyncza operacja Undo.
- Shift zaznacza wiele elementów. Rodzeństwo można grupować; schowek kopiuje/wkleja wiele węzłów i poddrzew z nowymi ID. Dostępne są duplikowanie, usuwanie, menu kontekstowe i skróty.
- Warstwy można ukrywać i blokować. Ustawienia są lokalne dla projektu i strony w localStorage, nie zmieniają Blueprintu i nie wpływają na Runtime. Blokada ogranicza edycję, resize, przenoszenie, duplikowanie i usuwanie.
- Flex/Grid nie używa swobodnego pozycjonowania współrzędnych; siatka wspiera obecny model layoutu i resize. Ręczny odbiór Canvas w przeglądarce pominięto zgodnie z prośbą użytkownika.
- Weryfikacja kodowa: frontend 89 testów, cztery komendy TypeScript i buildy Vite obu aplikacji — zaliczone; backend 109 i Ruff pozostają zielone z poprzedniej pełnej regresji.
- Implementacja podstawowych kryteriów 8.3 jest gotowa; formalny odbiór wizualny nadal oczekuje na użytkownika.

### 8.4 — Inspector, powiązania danych i akcje — w toku

- Właściwości są grupowane według metadanych wspólnego katalogu; istniejące definicje mają bezpieczne grupowanie domyślne.
- Tabela obsługuje wyszukiwanie, stronicowanie, filtrowanie po wybranym polu (`contains`/`equals`) i sortowanie bez SQL oraz bez kodu użytkownika.
- Przycisk może uruchomić aktywny workflow ręczny wybrany z listy. Runtime wywołuje istniejący endpoint; uprawnienia administratora są egzekwowane przez backend.
- Walidacja sprawdza, czy wybrane workflow istnieje, jest aktywne i ma wyzwalacz ręczny. Błędy z Runtime są pokazywane przy komponencie.
- Ograniczenia: przycisk nie przekazuje parametrów, a ręczne uruchomienia są admin-only; brak wizualnego projektanta źródeł danych dla zaawansowanych filtrów/parametrów.
- Weryfikacja po dodaniu Inspector: backend 109, frontend 89, Ruff, cztery TypeScript checks i oba buildy Vite — zaliczone.
- Uzupełnienie po scaleniu PR #29: etykiety pól pokazują nazwę przyjazną, nazwę techniczną i typ; relacje również encję docelową. Zmiana encji czyści poprzednie zależne powiązania i ustawia użyteczne pola domyślne jako jedną operację Undo.
- Metadane `field_types` w katalogu ograniczają wybór i walidację pól wykresu. Wskaźnik ukrywa pole przy `count` i zawęża je do pól liczbowych dla pozostałych agregatów; backend waliduje, że także `min`/`max` mają pole liczbowe, zgodnie z zachowaniem Renderera.
- Lokalna weryfikacja zmian: backend **194 passed, 5 skipped**; Vitest **108 passed**; cztery projekty TypeScript, dwa buildy Vite i Ruff — zaliczone. Testy PostgreSQL wymagają skonfigurowanego `TEST_DATABASE_URL`.

### 8.5 — Model danych i Workflow UX — w toku

- Model danych pokazuje diagram encji i relacji oraz listę relacji. Wybór encji przełącza formularz edycji.
- Przegląd zmian porównuje aktualny model do wersji Blueprintu wczytanej przy otwarciu/utworzeniu projektu. To nie jest odczyt bazy ani plan migracji dla konkretnej instalacji; Runtime pozostaje źródłem kontroli migracji.
- Typowe warunki i kroki mają formularze (zmienne, CRUD, odczyt rekordów, IF/ELSE, pętle i try/catch). Krok integracji jest jawnie oznaczony jako zaawansowany JSON, bo wymaga rejestru providerów z Etapu 10.
- Builder uruchamia aktywne workflow ręczne w Runtime Preview i odczytuje ograniczoną historię przez chronione API Studio. Przy niezgodnym Blueprintie przyciski pozostają zablokowane do odświeżenia Preview.
- Panel pokazuje wyzwalacz, uporządkowane węzły kroków i koniec przepływu. Gałąź IF/ELSE rozdziela się na dwa widoczne tory; kolejność kroków można zmieniać przyciskami góra/dół, a konfigurację węzła zwijać. Testy i historia nadal korzystają z chronionego API bieżącego Preview.
- Diagram odzwierciedla drzewo kroków z Blueprintu i rzeczywistą kolejność interpretera. Nie obsługuje dowolnego łączenia węzłów ani osobnego modelu krawędzi. `for_each` i `try_catch` mają formularze oraz edytowalne podprzepływy. Wywołania integracji nadal wymagają zaawansowanego JSON, dopóki Etap 10 nie dostarczy rejestru providerów.
- Blueprint obsługuje relacje wiele-do-jednego; ERD nie deklaruje kardynalności 1:1, N:M ani indeksów, których model/runtime jeszcze nie wspierają.

### 8.6 — Role, motyw i rozmiary ekranów — w toku

- Dodano widok ról: administrator, widoczne strony, uprawnienia CRUD dla encji i zakres `all`/`own`.
- Zmiany trafiają do Blueprintu, obsługują Undo/Redo i walidację backendową. Ostatniego administratora nie można wyłączyć/usunąć; roli wskazanej w harmonogramie workflow nie można usunąć.
- Theme Designer zapisuje opcjonalny motyw w Blueprint v1; Runtime i Canvas stosują ograniczone HEX, appearance, układ nawigacji, lokalną whitelistę fontów i zaokrąglenia. Starsze Blueprints dostają domyślne wartości.
- W Blueprint v1 dodano ograniczone nadpisania `tablet` i `mobile` dla szerokości, wysokości minimalnej i układu kontenerów. Inspector edytuje nadpisania, Toolbar przełącza rozmiar Canvas, a współdzielony Renderer stosuje je jednakowo w Builderze i Runtime. Ustawienia desktopowe pozostają bazowe.
- Weryfikacja: backend 119 testów, w tym 51 testów Blueprint; Ruff bez uwag; TypeScript dla czterech pakietów bez diagnostyk. Vitest/Vite nie uruchomiono, ponieważ brakuje lokalnych `node`/`npm`; ręczny odbiór wizualny pozostaje po stronie użytkownika.

### Bieżące uzupełnienie — projektant stron i menu

- Lista stron pozwala zmieniać kolejność, etykietę menu i widoczność pozycji w menu Runtime. Zmiany treści trafiają do Blueprintu i obsługują Undo/Redo.
- UI rozdziela widoczność pozycji menu od uprawnień roli. Runtime API nadal zwraca wyłącznie strony dozwolone dla aktywnej roli.
- Reducer czyści odniesienia do usuniętej strony w jawnych listach dostępu ról.
- PR #32 włączył do `main` edycję nazwy i widoczności strony, kolejności menu oraz czyszczenie list uprawnień po usunięciu strony.
- Aktualna gałąź rozszerza to o statyczne ścieżki URL, hierarchię i ograniczony zestaw ikon menu. Zmiany w rodzicu, ścieżce i ikonie należą do wersjonowanego Blueprintu i Undo/Redo.
- Ukrycie rodzica w Builderze automatycznie odłącza jego bezpośrednie dzieci od tego rodzica w jednej operacji Undo; ukryty rodzic nie tworzy niewidocznego poziomu menu.
- Walidacja wykrywa nieistniejącego rodzica, samoodwołanie i cykl; ukryty rodzic zgłasza ostrzeżenie. Runtime zwraca wyłącznie strony dozwolone dla roli oraz promuje dziecko do menu głównego, gdy rodzic jest niedostępny.
- Builder i backend odrzucają ścieżki kolidujące z endpointami `/api`, `/healthz`, `/docs` i `/redoc`, aby Studio/Runtime nie przechwytywały routingu strony.
- Oba Runtime UI (Preview i instalacja wdrożona) obsługują bezpośrednie odświeżenie ścieżki strony przez bezpieczny SPA fallback; brakujące assety nie są zamieniane na `index.html`.
- Test integracyjny uruchamia osobny proces Live Preview i sprawdza odpowiedź aplikacji pod bezpośrednim adresem `/klienci`.
- Ten sam test wykonuje tworzenie, odczyt, aktualizację i usunięcie syntetycznego rekordu CRM przez chronione API Runtime, w bazie izolowanej dla Preview.
- Ograniczenia: trasy są statyczne, parametry URL dla stron nie są obsługiwane, a ikony są znakami z whitelisty. Role nadal edytuje oddzielne narzędzie Uprawnienia, nie projektant menu.
- Weryfikacja bieżącej gałęzi: backend **205 passed, 5 skipped**; Vitest **124 passed**; TypeScript czterech projektów, dwa buildy Vite i Ruff — zaliczone. Testy PostgreSQL wymagają `TEST_DATABASE_URL`; pozostały dwa ostrzeżenia deprecacyjne.
- PR i GitHub Actions dla tej gałęzi jeszcze nie istnieją. Ręcznego odbioru w przeglądarce nie wykonano na prośbę użytkownika.

### 8.7 — Testy użytkowe i odbiór Etapu 8

- ~~Dodać testy E2E głównego procesu tworzenia CRM na danych syntetycznych.~~ Zrobione w PR #204 (sekcja „8.7 — pełny scenariusz mini-CRM w jednym projekcie” na końcu pliku). Ręczny odbiór pozostaje otwarty.
- Przetestować tworzenie encji klientów, formularz, tabelę, powiązanie danych, workflow, role, motyw, ponowne otwarcie projektu i Live Preview wraz z logami, błędami, zmianą roli, odświeżeniem, zatrzymaniem i sprzątaniem instancji.
- Zmierzyć czas oraz zbędne kroki w podstawowym scenariuszu CRM. Przetestować walidację, utworzenie niezmiennego wydania i testowe wdrożenie z użyciem Deployment Managera; bez wdrożenia produkcyjnego.
- Zrzuty przed/po wykonywać bez otwierania przeglądarki przez agenta, chyba że użytkownik później zmieni tę instrukcję; można użyć lokalnych artefaktów testów, o ile nie przejmują jego sesji przeglądarki.
- Kryterium: kryteria 8.15 są spełnione albo każde ograniczenie jest jawnie udokumentowane i uzgodnione.

### Aktualizacja po scaleniu PR #28–#31

- PR #28–#31 są scalone; wszystkie checki PR #31 przeszły. Zakładki Inspectora i zamaskowane pole klucza Preview zostały scalone w PR #31.
- Kodowe testy nie zastępują ręcznego sprawdzenia procesu w UI. Browser pozostaje nieużywany na prośbę użytkownika; odbiór wizualny wykonuje użytkownik.
- Test wdrożeniowy jest zablokowany bez bezpiecznego planu dostępu Deployment Managera. Compose na urządzeniu testowym nie udostępnia Deployment Managera ani Docker socketu; nie należy włączać socketu hosta jako skrótu.

### Postęp po scaleniu PR #35 i PR #37 — serwerowe tabele

- PR #35 scalił SEC-08. `RecordStore.create/update` walidują widoczność celów relacji, więc ta sama kontrola obowiązuje zapis przez API i workflow. Dodano regresje dla workflow create/update. CI #129 i PostgreSQL integration #24 zakończyły się powodzeniem.
- Runtime list API zachowuje odpowiedź jako tablicę, a nowy nagłówek `X-Total-Count` umożliwia poprawne stronicowanie bez pobierania całej encji.
- PR #37 scalił serwerowe wyszukiwanie po wybranych kolumnach, `contains`/`equals`, sortowanie i stronicowanie; nazwy pól są sprawdzane z definicją encji, a zapytania nadal respektują uprawnienia `all`/`own`.
- Żądania tabeli są anulowane po zmianie wyszukiwania lub strony, aby odrzucić przestarzałe wyniki.
- Weryfikacja PR #37: backend **211 passed, 5 skipped**; frontend **126 passed**; Ruff, TypeScript, buildy Vite obu aplikacji, CI #132 i PostgreSQL integration #27 — zaliczone.
- Gałąź `codex/stage-8-table-ux` dodaje klikane sortowanie nagłówkami, 250 ms debouncing wyszukiwania oraz limit długości zgodny z Runtime API. Lokalnie: Vitest **127 passed**, TypeScript czterech projektów, buildy Vite obu aplikacji, Ruff i `git diff --check` — zaliczone. PR nie został utworzony przez integrację GitHub (403); użytkownik tworzy draft PR z linku GitHub.
- Dodatkowo tabela podaje zakres widocznych wierszy i całkowitą liczbę wyników, z osobnym stanem pustym oraz `role=status` dla technologii asystujących. Po tej zmianie: Vitest **129 passed**, TypeScript czterech projektów i buildy Vite obu aplikacji — zaliczone. Zmiana jest wypchnięta na gałąź; wizualny odbiór ręczny pozostaje niewykonany.
- Formularz relacyjny w Runtime pobiera rekordy przez istniejący paginowany endpoint, umożliwia wyszukiwanie po polu wyświetlanym i pokazuje nawigację po 25 pozycji. Żądania są anulowane po zmianie strony/zapytania; UI nie omija uprawnień API. Test dodaje kontrolę dostępnych kontrolek i stanu ładowania, a test jednostkowy sprawdza ograniczone parametry strony i wyszukiwania. Vitest **132 passed**, TypeScript czterech pakietów i buildy obu UI — zaliczone.
- PR #39 przeniósł edycję i usuwanie rekordów do `main`; backend egzekwuje uprawnienia, a usuwanie wymaga potwierdzenia. GitHub Actions i PostgreSQL integration: **5/5 kontroli zaliczonych**.
- Kandydat 8.4 na `codex/stage-8-field-picker` dodaje wyszukiwany wybór pól, widoczną kolejność, ostrzeżenia o brakujących polach wymaganych, zakładki ARIA z obsługą klawiatury i dialog historii stronicowanej po 25 wersji. Przywracanie zapisuje niezapisany szkic jako rewizję, potem wczytuje wskazaną treść przez API z `expected_revision`; odtworzona treść staje się nową wersją, nie nadpisuje historii. Runtime wyłącza przyciski bez skonfigurowanego workflow. Weryfikacja lokalna po dalszych poprawkach: backend **213 passed, 5 skipped** (testy PostgreSQL wymagają `TEST_DATABASE_URL`), Vitest **153 passed**, cztery TypeScript, oba buildy Vite, Ruff. Test endpointu potwierdza kursor `before_revision`, limit i `has_more`; TestClient działa poza sandboxem. CI PR i ręczny odbiór UI pozostają otwarte.
- Nie wykonano testów wizualnych; użytkownik obsługuje przeglądarkę sam.

### Stan SEC-08 po PR #35

- SEC-08 jest zamknięte dla opisanej luki workflow po scaleniu PR #35.
- PR #36 na starej gałęzi został zamknięty przez użytkownika. Nie zawierał dodatkowego kodu SEC-08 względem `main`; porównanie wykazało tylko cztery nieaktualne pliki dokumentacji, w tym konflikt `docs/PROJECT_STATUS.md`. Nie scalać tego PR.

### Uzupełnienie 8.4 po scaleniu PR #39 — spójność odwołań modelu

- PR #39 jest na `origin/main`; kontynuacja jest na `codex/stage-8-field-picker`.
- Zmiana nazw encji i pól aktualizuje wyzwalacze workflow, cele kroków CRUD/query, klucze pól w operacjach zapisu oraz warunki i odwołania `trigger.record.<pole>`.
- Rekurencyjna obsługa kroków obejmuje warunki rozgałęzień, pętle, try/catch oraz payloady integracji. Nazwy kluczy payloadu i niezwiązane referencje zmiennych zostają zachowane.
- Edycja modelu i powiązań workflow jest jednym wpisem historii Undo/Redo.
- Regresja sprawdza też strony, role i cele relacji. Pełny frontend: Vitest **148 passed**, cztery projekty TypeScript, buildy Vite Buildera/Runtime UI i `git diff --check` — zaliczone.
- Backend i Ruff nie były uruchamiane ponownie, ponieważ kod backendu nie uległ zmianie. CI GitHub, ręczny odbiór przeglądarkowy i test fizycznego Raspberry Pi czekają.

### Edytor filtrów zależny od typu pola

- Wartości filtrów tabeli używają list dla enum i boolean, pola liczbowego dla liczb, pola daty dla dat oraz tekstu dla pozostałych typów.
- Zmiana pola filtra czyści poprzednią wartość i dobiera `contains` tylko dla typów tekstowych; pozostałe typy dostają `equals`. Starszy Blueprint z niezgodnym operatorem pokazuje ostrzeżenie zamiast ukrywać problem.
- Porównanie równości wartości liczbowej na Canvas normalizuje wpisany tekst do liczby, zgodnie z konwersją w Runtime API.
- Wartość relacji porównuje identyfikator rekordu encji docelowej; w tej wersji Builder informuje o tym i nadal nie ma wizualnego selektora rekordu relacyjnego.
- Weryfikacja: Vitest **153 passed**; TypeScript dla komponentów, renderera, Buildera i Runtime UI; buildy Vite obu UI; `git diff --check` — zaliczone. Backend bez zmian. CI i ręczny odbiór UI pozostają otwarte.

### Data Binding Designer — referencje workflow

- Edytor wartości workflow może przejść na tryb referencji bez wstawiania domyślnej, potencjalnie błędnej wartości. Użytkownik wybiera dostępne źródło z listy; wartości pokazują etykiety dla zdarzenia, encji, pól rekordu i zmiennych.
- Lista pól rekordu zależy od wyzwalacza. Zmienna wyniku jest wybieralna dopiero po kroku, który ją tworzy; kroki w zagnieżdżeniu dziedziczą dostępne zmienne zgodnie z przepływem.
- Z warunku IF/ELSE i `try/catch` na zewnątrz udostępniane są tylko zmienne gwarantowane w obu ścieżkach. Zmienna pętli jest dostępna wyłącznie w jej ciele, a zmienna błędu wyłącznie w `catch`.
- Niezgodna lub starsza własna ścieżka pozostaje widoczna i edytowalna w trybie zaawansowanym. Ten wybór nadal opiera się na ścieżkach Blueprint; nie wykonuje SQL ani kodu dostarczonego przez użytkownika.
- Manualny trigger przyjmuje do 25 nazwanych parametrów typu tekst, liczba, boolean i data. Edytor pokazuje formularz do testowania w Preview, a przycisk Runtime żąda tych wartości przed uruchomieniem.
- Backend ogranicza wejście do 32 KiB i tekst do 5000 znaków, sprawdza kompletność, deklaracje i typy. Referencje `trigger.params.<name>` działają w warunkach i zagnieżdżonych krokach; niezadeklarowane parametry są odrzucane. Payload nie jest zapisywany w historii, a wartości wejściowe są maskowane, gdy provider zwraca je bezpośrednio w błędzie; inne przekształcone dane zewnętrznego providera pozostają poza zakresem maskowania.
- Preview przekazuje parametry do odizolowanego Runtime. Zachowano obecne wymaganie roli administratora dla ręcznego uruchomienia.
- Pełna lokalna weryfikacja po tej zmianie: backend **215 passed, 5 skipped**; Vitest **157 passed** w 22 plikach; TypeScript czterech projektów, buildy Vite obu UI, Ruff i `git diff --check` — zaliczone. Testy API i Preview wymagały lokalnych socketów; pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`.
- Pozostają: wizualny projektant źródeł encji/relacji, powiązanie komponentów UI z rekordami i wynikami workflow, wybór konkretnego rekordu relacji, CI, E2E i ręczny odbiór. Z tego powodu 8.8 pozostaje częściowy.

### Wyniki manualnych workflow w komponencie Tekst

- Workflow ręczny może jawnie zadeklarować do 25 nazwanych, typowanych wyników. Builder pozwala wybrać zmienną końcową, etykietę i typ bez edycji JSON.
- Walidator wymaga, aby wskazana zmienna była ustawiona na każdej ścieżce. Rozgałęzienia i obsługa błędów używają przecięcia ścieżek; zmienne wyłącznie z pętli nie są uznawane za końcowe.
- Inspektor komponentu Tekst pozwala wybrać statyczną treść albo zadeklarowany wynik aktywnego workflow ręcznego. Runtime wyświetla wartość jako tekst React, bez interpretowania HTML.
- Endpoint zwraca jedynie typowane, zadeklarowane wartości skalarne po udanym ręcznym uruchomieniu administratora. Teksty są ograniczone do 5000 znaków; liczby muszą być skończone i bezpieczne dla JavaScript; niezgodne typy, obiekty i listy są pomijane. Wyniki pozostają w pamięci bieżącej sesji przeglądarki, są czyszczone przy zmianie testowanej roli i nie są zapisywane w historii workflow.
- Weryfikacja: backendowe testy walidacji i endpointu sprawdzają uprawnienie administratora, niezapisywanie wyników do historii oraz limity skalarów; testy frontendu obejmują selektory Inspector, wizualny wybór wyjść i escapowanie tekstu w Rendererze.
- Builder i walidator przenoszą ograniczenie struktur na aliasy zmiennych pośrednich z zapytań i integracji, aby edytor nie oferował wyników, które Runtime musi pominąć.
- Pełna lokalna weryfikacja po wsparciu Wskaźnika: backend **223 passed, 5 skipped**; Vitest **173 passed** w 23 plikach; cztery projekty TypeScript, buildy Vite Buildera i Runtime UI, Ruff i `git diff --check` — zaliczone. Pięć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`; pozostały dwa ostrzeżenia deprecacyjne bibliotek.
- Inspector Wskaźnika obsługuje źródło `workflow_output`; wybiera tylko ręczne workflow z wyjściem typu `number`. Renderer prezentuje skończone wartości liczbowe, a Blueprint odrzuca wiązanie do wyjścia tekstowego lub logicznego.
- Ograniczenie: bezpośrednie wiązanie wyników workflow obsługuje komponenty Tekst i Wskaźnik. Powiązania formularzy, tabel, wykresów, relacji i wyników agregowanych wymagają dalszej pracy; 8.8 pozostaje częściowy.

## 7. Kryteria akceptacji Etapu 8

Po całym etapie integrator może bez edycji JSON:

1. Utworzyć i ponownie otworzyć projekt bez utraty zmian.
2. Zbudować menu i strony oraz ułożyć komponenty na Canvas.
3. Utworzyć encję klientów i powiązać formularz oraz tabelę.
4. Skonfigurować akcję i workflow oraz zobaczyć wynik lub historię błędu.
5. Ustawić role, wygląd i układ urządzeń.
6. Uruchomić rzeczywisty Live Preview z izolowanymi danymi i przełączyć rolę.
7. Zweryfikować blueprint przed publikacją bez działania niedostępnych lub atrapowych elementów UI.
8. Opublikować niezmienne wydanie i wykonać testowe wdrożenie, a następnie sprawdzić health check i możliwość powrotu do poprzedniego wydania.

## 8. Testy i ograniczenia audytu

- Audyt bazowy: backend 93 testy, frontend 57 testów, cztery komendy TypeScript, Ruff, TestClient Builder/API oraz GitHub Actions (backend, frontend, obrazy Docker).
- Bieżący backend: **185 passed, 5 skipped** w `pytest backend/tests`; pominięte testy wymagają `TEST_DATABASE_URL` wskazującego PostgreSQL. Testy wymagające loopback uruchomiono w lokalnym środowisku z dozwolonym dostępem do loopback.
- Bieżący frontend po edycji Workflow Designer: **104 passed** w Vitest; cztery komendy TypeScript i buildy Vite obu aplikacji przeszły. Uruchomiono lokalne pliki `.cmd` z `node_modules/.bin`, ponieważ `npm` nie jest zainstalowany, a `pnpm` próbuje przygotować link workspace i otrzymuje EPERM w sandboxie.
- Ruff: `ruff check backend` — zaliczone. Pozostały ostrzeżenia deprecacyjne z OpenTelemetry i Starlette/httpx; nie powodują błędów testów.
- Zbudowany frontend został sprawdzony produkcyjnym Vite, ale nie uruchomiono go w przeglądarce. Nie wykonano testów E2E, wizualnego odbioru użytkownika ani testu na fizycznym Raspberry Pi.
- Wymagany odbiór użytkownika: utworzenie i ponowne otwarcie projektu, zmiana rozmiaru/układu, tabela i formularz, workflow, role i motyw, Preview z danymi testowymi, publikacja oraz testowe wdrożenie z health check i rollback. Dostępne zrzuty makiet nie zastępują tego odbioru.
- Użytkownik dostarczył makiety koncepcyjne; nie są one dowodem działania funkcji widocznych na ekranach.

## 9. Realizacja i ograniczenia

- Użytkownik zatwierdził realizację etapów 8–15; praca przebiega po kolei i nie omija kryteriów odbioru.
- 8.1 implementuje rejestr szkiców Studio, a nie modyfikuje schematu Runtime ani danych klientów.
- Osadzone lub osobne okno Preview ma nadal uruchamiać rzeczywisty Runtime, nie imitację Canvas.
- Makiety pokazują funkcje z kilku etapów. W Etapie 8 mogą być widoczne wyłącznie narzędzia działające lub jawnie oznaczone jako przyszłe.
- Interaktywny browser pozostaje wyłączony na prośbę użytkownika; ręczne klikanie i odbiór UI wykonuje użytkownik.
- Poprawka ochrony usuwania schematu została scalona przez PR #44. Pozostałe prace Etapu 8 to domknięcie brakujących powiązań danych 8.8 oraz formalny odbiór 8.7 na syntetycznym mini CRM. Test publikacji/deploymentu wymaga bezpiecznego dostępu do Deployment Managera; nie montować Docker socketu jako obejścia. Ręczny odbiór UI i test na fizycznym Raspberry Pi nie zostały wykonane.

### Kontynuacja 8.8 po scaleniu PR #39 — filtr i etykiety relacji w tabelach

- Builder pokazuje opcję „Użytkownik wybiera rekord relacji” wyłącznie dla relacyjnego pola filtra. Przy trybie interaktywnym nie wymaga wpisywania ID; filtr stosuje dokładne porównanie ID wybranego rekordu.
- Runtime używa paginowanego, wyszukiwanego selektora relacji z istniejącego API. Etykiety komórek tabeli pobiera przez endpoint listy z ograniczoną listą maksymalnie 200 identyfikatorów z aktualnej strony, zamiast zakładać, że rekord relacyjny mieści się na pierwszej stronie źródła danych.
- Rozwiązywanie etykiet używa zwykłej autoryzacji Runtime. `RecordStore.query` łączy filtr ID z zakresem `all`/`own`; brak uprawnienia READ nie ujawnia etykiety, a tabela pokazuje wtedy ID.
- Inspector pokazuje osobny panel „Źródło danych” dla tabel, formularzy, wykresów i wskaźników. Panel wybiera encję, podsumowuje liczbę pól/relacji i objaśnia, że zmiana encji dopasuje domyślne pola; właściwości pól pozostają w tej samej zakładce Dane.
- Blueprint waliduje, że przełącznik interaktywności dotyczy istniejącego pola relacji z celem encji. API odrzuca nieprawidłowe ID i listy ponad limit.
- Test integracyjny potwierdza, że wyszukiwanie po wskazanych ID nie ujawnia cudzych rekordów w zakresie `own`; testy frontendowe sprawdzają grupowanie i ograniczanie identyfikatorów oraz przekazywanie aktywnej roli.
- Lokalnie: backend **217 passed, 5 skipped**; Vitest **165 passed** w 22 plikach; Ruff, `git diff --check`, TypeScript czterech projektów i buildy Vite Buildera/Runtime UI — zaliczone. Pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`; pozostały dwa ostrzeżenia deprecacyjne. Nie wykonano CI ani ręcznego odbioru w przeglądarce.
- 8.8 pozostaje częściowy: panel źródła encji i podstawowe selektory pól już działają, lecz brakuje m.in. powiązania komponentów z wynikami workflow/zmiennymi. Etap 8 i odbiór 8.7 pozostają otwarte.

### Kontynuacja 8.8 — wyniki workflow jako wartości początkowe formularza (PR #41)

- PR #41 z gałęzi `codex/stage-8-form-output-binding` został scalony do `main`. Inspector udostępnia wybór aktywnego workflow ręcznego i jego zadeklarowanego wyniku osobno dla każdego wybranego pola formularza.
- Katalog i walidator Blueprintu wymagają zgodnego typu: tekst do pól tekstowych, liczba do pól integer/decimal, boolean do boolean. PR #41 nie obejmował dat; ich obsługa jest przedmiotem bieżącej kontynuacji poniżej. Pola relacyjne, enum i datetime pozostają nieobsługiwane; mapowanie ID relacji i walidacja wartości enum wymagają osobnego projektu.
- Renderer używa wartości tylko wtedy, gdy jest ona zgodna z typem i ograniczeniami długości/zakresu. Wartość trafia do formularza jako początkowa; po ręcznej edycji przez użytkownika późniejsze wyniki workflow nie nadpisują wpisu. Po zapisie formularz wraca do swoich domyślnych wartości.
- Powiązania odnoszą się wyłącznie do jawnych wyjść ręcznych i nie odczytują historii workflow. Wartości są nadal odpowiedzią bieżącej sesji Preview; nie są zapisywane w Blueprintu, bazie ani historii.
- Dodano testy walidacji poprawnych/niezgodnych powiązań, selektorów Inspectora, filtracji workflow, zgodności wartości w Rendererze oraz zachowania powiązań po usunięciu pola z formularza.
- Lokalnie: backend **228 passed, 5 skipped**; Vitest **180 passed** w 24 plikach; TypeScript czterech projektów, buildy Vite obu UI i Ruff — zaliczone. Pominięte testy wymagają PostgreSQL przez `TEST_DATABASE_URL`; CI i odbiór wizualny pozostają niewykonane.
- 8.8 pozostaje częściowy. Dalsza praca obejmuje test aktualizacji wartości bez utraty ręcznego wpisu, pozostałe wiązania komponentów/źródeł danych oraz odbiór całego 8.8; Etap 8 i odbiór 8.7 pozostają otwarte.

### Kontynuacja 8.8 — typowane daty i daty/czas jako wyniki workflow

- Wyniki workflow obsługują `date` i `datetime`. `date` przyjmuje wyłącznie rzeczywiste daty kalendarzowe `YYYY-MM-DD`; `datetime` przyjmuje sekundową datę ISO ze strefą `Z` lub offsetem i normalizuje ją w backendzie do UTC. Wartości bez strefy, niemożliwe daty, ułamki sekund oraz niekanoniczne znaczniki po normalizacji są odrzucane.
- Blueprint dopuszcza wyłącznie wynik `date` do pola `date` i wynik `datetime` do pola `datetime`. Runtime UI ponownie sprawdza zadeklarowany wynik, zanim udostępni go Rendererowi.
- Renderer przelicza UTC na lokalną wartość kontrolki `datetime-local`. Przy zapisie formularza Runtime UI przelicza wartość lokalną z powrotem na ISO UTC, aby zachować ten sam moment; błędna data jest odrzucana przed wysłaniem.
- Wyniki pozostają pamięcią bieżącej sesji Preview i nie są zapisywane w Blueprint ani historii workflow. Dopiero jawne zapisanie formularza tworzy rekord przez zwykły endpoint Runtime.
- Weryfikacja lokalna tego przyrostu: backend `test_runtime.py` i `test_blueprint.py` **247 passed**; 4 pliki Vitest **27 passed**; TypeScript Renderera, Buildera, Runtime UI i E2E oraz `git diff --check` zaliczone. Playwright syntetycznego Live Preview sprawdza normalizację offsetu do UTC, wyświetlenie w strefie przeglądarki i zapis tego samego UTC momentu w rekordzie. Weryfikacja CI i fizycznego Raspberry Pi pozostają osobne.
- Etap 8.8 nadal ma częściowe wiązania encji/relacji oraz wyniki workflow dla formularzy, tekstu, wskaźników, tabel i wykresów. Pełny wizualny wybór źródeł, filtrów i agregacji oraz odbiór integracyjny całego 8.8 nadal wymagają pracy.

### Kontynuacja 8.5 — bezpieczne usuwanie encji i pól

- `DataModelPanel` pokazuje dialog potwierdzenia, który wylicza referencje do usuwanej encji lub pola. Operacja jest zablokowana do czasu usunięcia zależności.
- Referencje właściwości komponentów są rozpoznawane z katalogu typów `field` i `field_list`; obejmuje to kolumny, filtry i sortowanie tabel oraz pola wykresów, formularzy i wskaźników.
- Analiza workflow sprawdza wyzwalacze, kroki CRUD/query, warunki, referencje rekordów i przenoszenie zmiennych przez kroki zagnieżdżone. Dialog nie odczytuje ani nie modyfikuje bazy danych; wdrożenie Blueprintu nadal podlega walidacji migracji Runtime.
- Usunięcie pola wyświetlania wybiera prawidłowe pole zastępcze, a usunięcie jedynego pola encji jest zablokowane.
- Oryginalna gałąź `codex/stage-8-schema-deletion-guard` może nadal istnieć jako pozostałość po scaleniu; PR #44 dostarczył ochronę usuwania. Weryfikacja pierwotnego PR: Vitest **197 passed**, TypeScript czterech projektów, buildy Vite obu UI, `git diff --check` — zaliczone. Nie było zmian backendu. Ręczny odbiór interfejsu pozostaje do wykonania.

### 8.7 — pierwszy przyrost: automatyczny test E2E mini-CRM

- Dodano test Playwright `e2e/mini-crm.spec.ts` (`npm run test:e2e`) oraz job `e2e` w `.github/workflows/ci.yml`. Nowe zależności developerskie są przypięte: `@playwright/test` **1.65.2** (runner i izolowana przeglądarka) oraz `@types/node` **22.20.8** (typecheck kodu E2E przez `tsc -p e2e`, dodany do `npm run typecheck`).
- Test uruchamia prawdziwy proces Studio (`uvicorn studio.app:app`) na `127.0.0.1` z jednorazowym katalogiem danych i katalogiem Preview w katalogu tymczasowym oraz losowym, syntetycznym kluczem Live Preview. Przeglądarka to bezgłowy Chromium w nowym kontekście Playwright — bez profilu ani sesji użytkownika. Dane są wyłącznie syntetyczne; test nie łączy się z usługami zewnętrznymi.
- Pokryty przepływ, wyłącznie przez UI Buildera i Runtime, bez mockowania zapisu ani CRUD:
  1. utworzenie pustego projektu w Builderze;
  2. encja `Klient` z polami `Nazwa` (tekst, wymagane) i `Email` (e-mail) w edytorze modelu danych;
  3. strona „Pulpit” z formularzem i tabelą powiązanymi z encją w Inspectorze;
  4. autozapis („Zapisano”), przeładowanie strony i sprawdzenie zachowanych komponentów, identyfikatora encji i typu pola;
  5. uruchomienie Live Preview z klucza w pasku narzędzi; w Runtime: utworzenie rekordu formularzem, odczyt w tabeli serwerowej, edycja w edytorze wiersza z weryfikacją po przeładowaniu, usunięcie z potwierdzeniem;
  6. zatrzymanie Preview i sprawdzenie, że `GET /api/previews` jest puste, katalog roboczy Preview (z bazą SQLite) został usunięty, a port procesu Preview nie odpowiada.
- Po teście `afterEach` zatrzymuje pozostawione podglądy także przy niepowodzeniu asercji, a `global-teardown.ts` usuwa jednorazowy katalog `bs-e2e-*`. Sprawdzono lokalnie, że po celowo nieudanym przebiegu nie zostaje proces `preview_worker`.
- Test wykrył błąd Runtime UI: domyślny `fetcher` w `RuntimeDataSource` był wywoływany jako metoda obiektu, więc przeglądarka zgłaszała `Failed to execute 'fetch' on 'Window': Illegal invocation`, a każda tabela serwerowa w Runtime/Live Preview pokazywała „Nie udało się wczytać rekordów.”. Testy jednostkowe tego nie wykrywały, bo wstrzykiwały własny `fetcher`. Poprawka owija globalne `fetch`; dodano test regresyjny w `runtime-data.test.ts`. Bez poprawki test E2E nie przechodzi.
- Lokalne uruchomienie: `npm run build`, następnie `npm run test:e2e`. Zmienne: `BS_E2E_PYTHON` (interpreter z zależnościami backendu, domyślnie `python3`, na Windows `python`), opcjonalnie `BS_E2E_PORT` (domyślnie 8765) i `BS_E2E_CHROMIUM_EXECUTABLE` (lokalny Chromium, gdy `npx playwright install chromium` jest niedostępne).
- Weryfikacja lokalna (kontener Linux): E2E **1 passed** (Chrome for Testing 158 przez `BS_E2E_CHROMIUM_EXECUTABLE`, bo pobranie przeglądarki Playwright było zablokowane przez sieć); Vitest **346 passed** w 44 plikach; TypeScript pięciu projektów; buildy Vite Buildera i Runtime UI; Ruff. Pełny backend: **499 passed, 7 skipped, 4 failed** — te same cztery środowiskowe niepowodzenia co na `main` (pliki sekretów wymagają prywatnej grupy innej niż root); backend nie był zmieniany. CI uruchamia E2E na przeglądarce instalowanej przez Playwright.
- W przyroście PR #120 poza zakresem były workflow, role i zmiana roli w Preview, motyw, logi i błędy Preview, odświeżenie Preview, relacje, walidacja i niezmienne wydanie, testowe wdrożenie przez Deployment Manager (nadal zablokowane bez bezpiecznego dostępu), test na Raspberry Pi oraz ręczny odbiór wizualny przez użytkownika. PR #120 sprawdza zachowanie, a nie wygląd; pokrycie workflow dodano osobno w 8.7.1.

### 8.7.1 — zapis i wykonanie workflow w rzeczywistym Live Preview

- Rozszerzono syntetyczny scenariusz Playwright mini-CRM: po ponownym otwarciu projektu użytkownik dodaje i nazywa ręczny workflow w Builderze, sprawdza zachowanie jego konfiguracji po odświeżeniu, uruchamia go w aktualnym Live Preview i odczytuje z Runtime historię sukcesu oraz wykonany krok.
- Workflow jest domyślnym, ograniczonym krokiem `set_variable`; test nie zastępuje walidacji parametrów, uprawnień, ról ani workflow zapisującego dane. CRUD nadal sprawdza oddzielny scenariusz syntetycznych rekordów.
- Przepływ nie mockuje API workflow i korzysta z izolowanej bazy oraz syntetycznego klucza skonfigurowanych przez `e2e/playwright.config.ts`. `afterEach` sprząta Preview również po błędzie testu.
- Zakres E2E po tym przyroście nie obejmuje przełączania ról, motywu, workflow-triggera rekordowego, publikacji wdrożenia i rollbacku ani fizycznego Raspberry Pi. Etap 8 nadal wymaga ręcznego odbioru wizualnego i testowego cyklu wdrożeniowego.

### Dostępność App Shell Buildera i Inspectora (klawiatura, focus, etykiety)

Zakres: nawigacja Buildera (pasek narzędzi, lista stron, cel skip-linku), panele boczne i Inspector. Canvas i Runtime Preview nie były przebudowywane.

Potwierdzone w kodzie problemy i poprawki:

- **Podpowiedzi wliczane do nazwy kontrolki.** W Inspectorze podpowiedź `<small>` leżała wewnątrz `<label>`, więc czytnik ekranu odczytywał ją jako część nazwy (np. „Źródło danych Dodaj w workflow krok query_records…”). Dotyczyło to wyboru źródła danych, globalnego filtra wyboru (tabela/wykres/wskaźnik i raport), przełącznika interaktywnego filtra relacji oraz pól formatu liczb, lokalizacji i waluty. Kontrolka jest teraz nazwana tylko tytułem (`aria-labelledby`), a podpowiedź jest opisem (`aria-describedby`). Wybór encji źródłowej opisuje notatka o dopasowaniu domyślnych pól.
- **Nieistniejące powiązane pole.** Wybór pola z usuniętym powiązaniem ma `aria-invalid="true"` i wskazuje komunikat o brakującym polu, a przy braku pól encji — komunikat o pustym stanie.
- **Etykiety grup bez roli.** Kontrolki powiększenia Canvas i para przycisków kolejności strony miały `aria-label` na zwykłym `div`, który technologie asystujące pomijają. Dodano `role="group"`.
- **Szczegóły błędu zapisu tylko w tooltipie.** Szczegół błędu był obcinany wizualnie, a pełny tekst był dostępny tylko w `title` po najechaniu myszą i nie był ogłaszany. Element ma teraz `role="alert"` (status „Błąd zapisu” i przycisk „Ponów zapis” bez zmian).
- **Cel skip-linku.** Pusty stan Połączeń (bez projektu) renderował `main#bs-main-content` bez `tabIndex={-1}`, więc „Przejdź do edytora” nie przenosiło focusu. Ujednolicono z pozostałymi widokami.
- **Widoczny focus.** Fokusowalny panel zakładek Inspectora (`tabindex="0"`) i główny obszar po skip-linku nie miały widocznego focusu (globalna reguła obejmuje tylko kontrolki). Separator zmiany szerokości paneli wyglądał tak samo przy focusie i najechaniu; focus ma teraz dodatkowy pierścień.

Bez zmian, sprawdzone: zakładki Inspectora (strzałki, Home/End, roving `tabindex`, `aria-controls`), przyciski zwijania paneli (`aria-expanded`), szyna narzędzi (`aria-pressed`), lista stron (`aria-current`), etykiety pól wyszukiwania i biblioteki komponentów.

Testy: nowe `frontend/apps/builder/src/Builder.test.tsx` (5 testów) i 6 testów w `PropertiesPanel.test.tsx` (statyczny render w istniejącym Vitest, bez nowych zależności). 9 z nich nie przechodziło przed poprawką; 2 są strażnikami zachowania, które już działało (cel skip-linku Canvas, etykieta panelu zakładek).

Weryfikacja lokalna po scaleniu aktualnego `main` (z PR #120): `npm run typecheck` (pięć projektów, w tym `e2e`) — zaliczone; `npm test` — **357 passed** w 45 plikach; `npm run build` (Builder i Runtime UI) — zaliczone, z istniejącym ostrzeżeniem o bundlu ponad 500 kB; `npm run test:e2e` (headless Chromium, mini-CRM) — **1 passed**; `git diff --check` — czysto. Backend nie był zmieniany.

Wymaga ręcznego odbioru (nie wykonano): przejście całego App Shell klawiaturą i czytnikiem ekranu (NVDA/VoiceOver), kontrast i wygląd nowych pierścieni focusu w motywie jasnym i ciemnym, obcięty wizualnie szczegół błędu zapisu na wąskich ekranach, przełącznik „Siatka włączona/wyłączona” (zmienia zarówno tekst, jak i `aria-pressed`; pozostawiono bez zmian, aby nie zmieniać widocznego tekstu UI).

### 8.7 — drugi przyrost E2E: rola z Buildera przełączona w Live Preview

- Porównanie kryteriów z sekcji 7 z testem `e2e/mini-crm.spec.ts` (PR #120): test pokrywał kryteria 1 i 3 oraz CRUD w Preview, ale nie konfigurował ról i nie przełączał roli w Preview (kryteria 5 i 6). Nowy test `e2e/preview-roles.spec.ts` dodaje dokładnie ten jeden przepływ; CRUD nie jest powielany.
- Przepływ wyłącznie przez UI: projekt z encją Klient i formularzem + tabelą → narzędzie „Uprawnienia”: nowa rola „Przeglądający” (`rola_2`) tylko z prawem Odczyt do Klienta → autozapis i przeładowanie z kontrolą zapisanej roli i uprawnień → Live Preview: administrator tworzy syntetyczny rekord → „Testuj jako” `rola_2`: tabela pokazuje rekord, utworzenie zwraca **403** z komunikatem w formularzu, usunięcie zwraca **403** z komunikatem przy wierszu → po przeładowaniu w bazie Preview nadal jest dokładnie jeden rekord → zatrzymanie Preview.
- Rola w Preview to istniejący przełącznik testowy (`X-Preview-Role`) izolowanej instancji. Test nie tworzy kont ani tokenów i nie dotyczy SEC-02.
- Kroki Buildera wspólne z testem mini-CRM przeniesiono do `e2e/support.ts` (bez zmiany asercji). Tworzenie projektu obsługuje teraz także sytuację, gdy w katalogu danych przebiegu istnieje już projekt, więc kolejność testów nie ma znaczenia.
- Kontrola mutacyjna (lokalnie, nieskomitowana): po nadaniu roli prawa Tworzenie test nie przechodzi (`Expected: 403, Received: 201`).
- Weryfikacja lokalna: `npm run test:e2e` — **2 passed** (Chrome for Testing 158 przez `BS_E2E_CHROMIUM_EXECUTABLE`); osobno `preview-roles` na pustym katalogu danych — **1 passed**; po przebiegach brak procesu `preview_worker` i katalogu `bs-e2e-*`. `npm run typecheck` (pięć projektów), `npm test` — **357 passed** w 45 plikach, `npm run build` i `git diff --check` — zaliczone. Kod aplikacji i backend bez zmian.
- Obserwacje do decyzji (bez zmian w tym PR): selektor „Testuj jako” pokazuje identyfikatory ról (`rola_2`), a nie nazwy wyświetlane; Runtime UI pokazuje formularz oraz przyciski Edytuj/Usuń także roli bez tych uprawnień — ochrona działa po stronie API, ale użytkownik dowiaduje się o braku prawa dopiero z błędu.
- Nadal poza automatycznym pokryciem: błąd/niepowodzenie workflow i powiązanie przycisku z workflow (kryterium 4), motyw i układ urządzeń (5), walidacja przed publikacją (7), wydanie, testowe wdrożenie, health check i rollback (8), ręczny odbiór przez Igora i test na Raspberry Pi.

### 8.7 — kolejny przyrost: zapis i wykonanie workflow w Preview

- Po PR #124, który dodał osobny E2E konfiguracji roli i przełączenia jej w Preview, ten przyrost rozszerza `e2e/mini-crm.spec.ts` o ręczny workflow `set_variable` skonfigurowany w Builderze.
- Test sprawdza autozapis i ponowne otwarcie konfiguracji workflow, uruchomienie przez „Uruchom test w Live Preview” w bieżącym izolowanym Preview oraz wpis historii z `success`, zdarzeniem ręcznym i ukończonym krokiem.
- To wykonanie przez narzędzie testowe workflow Buildera, bez mockowania API. Nie testuje jeszcze wiązania workflow z przyciskiem aplikacji ani błędnego przebiegu; te luki pozostają jawne.
- Zostają też: motyw i podgląd rozmiarów urządzeń, walidacja przed publikacją, niezmienne wydanie, testowe wdrożenie i rollback, ręczny odbiór UI oraz test na fizycznym Raspberry Pi.

- Nadal poza automatycznym pokryciem: workflow i jego wynik/historia błędu (kryterium 4), motyw i układ urządzeń (5), walidacja przed publikacją (7), wydanie, testowe wdrożenie, health check i rollback (8), ręczny odbiór przez Igora i test na Raspberry Pi.

### Live Preview — „Testuj jako” pokazuje nazwy ról

- Selektor roli w Live Preview pokazywał identyfikatory (`admin`, `rola_2`) zamiast nazw wyświetlanych nadanych w Builderze. Teraz opcje mają nazwę wyświetlaną; identyfikator pozostaje wartością wysyłaną w `X-Preview-Role` i jest dopisywany w nawiasie tylko przy pustej albo powtórzonej nazwie (`frontend/apps/runtime-ui/src/preview-roles.ts`).
- Testy: `preview-roles.test.ts` (2 testy jednostkowe); E2E `preview-roles.spec.ts` sprawdza listę „Administrator”, „Przeglądający” i wybiera rolę po nazwie.
- Weryfikacja lokalna: `npm run test:e2e` — **2 passed**; `npm run typecheck` (pięć projektów), `npm test` — **359 passed** w 46 plikach, `npm run build`, `git diff --check` — zaliczone. Backend bez zmian. Wygląd selektora wymaga ręcznego odbioru.

### Live Preview — kontrolki zapisu zgodne z testowaną rolą

- Wcześniej rola bez praw zapisu widziała w Preview przycisk „Zapisz” formularza oraz „Edytuj” i „Usuń” w tabeli, a brak uprawnień poznawała dopiero z błędu 403 (obserwacja z PR #124).
- `RenderContext.canWriteRecords(entity, action)` (opcjonalne) pozwala Runtime ukryć niedostępne akcje: formularz bez prawa `create` ma zablokowane pola i komunikat „Bieżąca rola nie może dodawać rekordów: …” zamiast przycisku; tabela pokazuje „Edytuj” tylko przy `update` i „Usuń” tylko przy `delete`; „Historia” pozostaje. Bez tej funkcji (Builder, dotychczasowe konteksty) wszystkie kontrolki zostają jak wcześniej.
- Runtime UI ustawia tę funkcję wyłącznie w Live Preview (`X-Preview-Role`). Wdrożona aplikacja nie zna tu roli z tokenu, więc nie ukrywa kontrolek i decyzję podejmuje API. To podpowiedź użyteczności, nie zabezpieczenie; zakres `own` nadal rozstrzyga API dla każdego rekordu.
- Testy: 3 testy renderera (formularz bez `create`, tabela per akcja, brak informacji o roli), 2 testy `record-access.test.ts`; E2E `preview-roles.spec.ts` sprawdza ukryte kontrolki dla roli tylko do odczytu, a osobnym krokiem potwierdza, że API Preview nadal zwraca 403 dla utworzenia i usunięcia wysłanych jak przez Runtime UI.
- Weryfikacja lokalna: `npm run test:e2e` — **2 passed**; `npm run typecheck` (pięć projektów), `npm test` — **362 passed** w 46 plikach, `npm run build`, `git diff --check` — zaliczone. Backend bez zmian.
- Do decyzji (poza zakresem): we wdrożonej aplikacji `previewRole` przyjmuje pierwszą rolę Blueprintu także bez tokenu Preview, więc istniejący przycisk „Import / eksport” zależy od tej roli, a nie od roli użytkownika. Rozwiązanie wiąże się z SEC-02; sprawdź aktualną kolejkę i nie zakładaj stałego przypisania agenta.
- Ręczny odbiór: wygląd komunikatu i zablokowanego formularza w Preview.

### 8.7 — walidacja Blueprintu przed publikacją (kryterium 7)

- Nowy test `e2e/prepublish-validation.spec.ts` przechodzi wyłącznie przez UI Buildera i prawdziwy walidator Studio (`POST /api/blueprint/validate`, bez mocków; test czeka na faktyczną odpowiedź API). Przepływ: encja Klient → „Sprawdź Blueprint” pokazuje ostrzeżenie o braku pola nazwy rekordu („Można publikować (są ostrzeżenia)”) → ustawienie „Pole nazwy rekordu” w modelu danych → ponowne sprawdzenie: „gotowy do publikacji” → formularz bez encji → sprawdzenie zgłasza błąd blokujący `form_1` „wymaga wskazania encji” → wskazanie encji w Inspectorze → ponowne sprawdzenie: „gotowy do publikacji” → w „Wydaniach” bez klucza Deployment Managera przycisk „Połącz” jest wyłączony, a tworzenie i publikacja wydania są niedostępne.
- Znaleziony i naprawiony błąd: wynik „Blueprint jest poprawny i gotowy do publikacji” zostawał na ekranie po kolejnych zmianach projektu (np. po dodaniu formularza bez encji), a stare błędy po ich poprawieniu. Builder zapamiętuje teraz, którego Blueprintu dotyczy wynik; po każdej zmianie zamiast werdyktu pokazuje „Projekt zmienił się od ostatniego sprawdzenia. Uruchom „Sprawdź Blueprint” ponownie przed publikacją.”. Raport ma `role="status"`, więc czytnik ekranu ogłasza wynik.
- Kontrola mutacyjna (lokalnie, nieskomitowana): bez porównania wersji Blueprintu E2E nie przechodzi na kroku poprawy ostrzeżenia (brak komunikatu o nieaktualnym wyniku).
- Ograniczenie: walidacja w Builderze jest pomocą dla integratora; publikację i wdrożenie nadal sprawdza backend. Kryterium 8 (niezmienne wydanie, testowe wdrożenie, health check, rollback) pozostaje poza tym testem.

### 8.7 — niezmienne wydanie z Buildera (część kryterium 8)

- Nowy test `e2e/release-publish.spec.ts` przechodzi przez narzędzie „Wydania” Buildera i prawdziwe API Deployment Managera lokalnego procesu Studio. Klucz Deployment Managera jest syntetyczny i jednorazowy (`BS_E2E_DEPLOYMENT_KEY`, generowany w `e2e/playwright.config.ts`); rejestr wydań powstaje w tymczasowym katalogu danych przebiegu.
- Przepływ: zapisany projekt z encją Klient → błędny klucz: serwer odrzuca połączenie, komunikat `role="alert"`, brak formularza szkicu → poprawny klucz: „Projekt nie ma jeszcze rejestru wydań” → „Utwórz rejestr i pierwsze wydanie” (szkic v1 z opisem) → „Opublikuj wydanie”: status „Opublikowane”, komunikat „Nie uruchomiono wdrożenia”, brak ponownej publikacji, 64-znakowy SHA-256 → zmiana projektu (strona Pulpit) i autozapis → nowy szkic z zapisanego Blueprintu: opublikowane wydanie zachowuje ten sam SHA-256, szkic ma inny.
- Kontrola mutacyjna (lokalnie, nieskomitowana): gdy „Opublikuj wydanie” nie wywołuje API, test nie przechodzi (wydanie pozostaje „Szkic”).
- Nadal poza automatycznym pokryciem kryterium 8: testowe wdrożenie, health check i powrót do poprzedniego wydania. Builder nie ma dla nich interfejsu (API `/deployments` i `/rollback/{version}` istnieją tylko po stronie Deployment Managera), a wdrożenie wymaga Dockera, magazynu zaufania licencji i prywatnej grupy plików sekretów. Dodanie tego UI to osobna decyzja produktowa i zakres backendu; ten przyrost go nie zmienia.
- Obserwacja: typ `ReleaseVersion.status` w Builderze zna tylko `draft` i `published`, a backend tworzy też wersje `rollback`; lista pokazałaby je jako „Szkic”. Obecnie nieosiągalne z UI.

### Builder — ekran startowy przy błędzie wczytania projektów

- Wcześniej, gdy odczyt listy projektów ze Studio API się nie udał, ekran startowy pokazywał sam komunikat błędu, pustą listę i aktywne „Pusty projekt” / „Utwórz z szablonu”. Nie było ponowienia, a przestrzeń robocza wyglądała na pustą, co zachęcało do utworzenia duplikatu istniejącego projektu.
- Teraz ekran mówi wprost, że zapisane projekty nie zostały usunięte, pokazuje szczegół błędu i przycisk „Spróbuj ponownie” (ponowny odczyt bez przeładowania strony). Dopóki lista nie zostanie wczytana, akcje tworzenia projektu są ukryte z wyjaśnieniem. Gdy lista się wczytała, a nie udało się otworzyć ostatniego projektu, lista i akcje zostają, a komunikat podpowiada wybór projektu z listy lub ponowienie.
- E2E `e2e/workspace-load-error.spec.ts`: prawdziwy proces Studio; awarię API (503) wstrzykuje routing Playwright tylko dla odczytów `GET /api/projects` lub `GET /api/projects/{id}`, bo Studio nie ma przełącznika awarii. Przed ponowieniem routing jest zdejmowany, więc odzyskanie czyta rzeczywisty zapisany projekt.
- Kontrola mutacyjna (lokalnie, nieskomitowana): bez zmiany w `Builder.tsx` test nie przechodzi (brak komunikatu o zachowanych projektach i przycisku ponowienia).

### 8.7 — UI wdrożeń testowych w „Wydaniach” (kryterium 8, część 1)

- Historyczna decyzja Igora (2026-12-10): Builder dostaje UI wdrożenia, kontroli zdrowia i rollbacku. Mapa istniejącego i brakującego API Deployment Managera: `/mnt/project-files/specs/deployment-ui-api.md` (wcześniej przekazana agentowi; ten lokalny path może już nie istnieć).
- Ten przyrost używa wyłącznie istniejącego API: sekcja „Wdrożenia testowe” pokazuje aktywne wdrożenie (wersja, status, kontrola zdrowia, adres), wybór opublikowanej wersji (domyślnie najnowszej) i „Wdróż testowo” z potwierdzeniem, historię wdrożeń i „Przywróć tę wersję” (`deployment-rollback/{v}`) raz na nieaktywną wersję inną niż aktywna. „Odśwież stan” ponownie czyta status, przy którym Deployment Manager sprawdza zdrowie aktywnego wdrożenia.
- Klient zachowuje tylko pola publiczne wdrożenia; ścieżki `compose_path`, `env_path`, `backup_path` i podobne zwracane dziś przez API nie trafiają do stanu UI. Jednorazowe linki logowania z odpowiedzi wdrożenia nie są wyświetlane ani zapisywane (tokeny należą do zakresu SEC-02); UI podaje tylko nazwy ról, dla których zostały wydane. To wymaga decyzji przed pierwszym prawdziwym wdrożeniem testowym.
- E2E `e2e/release-deploy.spec.ts` (prawdziwe Studio, syntetyczny klucz): bez publikacji nie ma czego wdrażać → po publikacji wersja jest do wyboru → potwierdzenie i anulowanie → potwierdzone wdrożenie trafia do API, które odmawia (brak magazynu zaufania licencji w środowisku testowym), komunikat `role="alert"` pozostaje, nie pojawia się żadne „aktywne” wdrożenie. Test wykrył dwa błędy poprawione w tym PR: stan wdrożeń nie był wczytywany po utworzeniu rejestru, a odświeżenie po nieudanym wdrożeniu kasowało komunikat błędu.
- Nie testowano udanego wdrożenia, health checku ani rollbacku end-to-end: wymagają Dockera albo trybu symulowanego po stronie backendu. Testy jednostkowe na sztucznych odpowiedziach API sprawdzają mapowanie, przyciski rollbacku i stany puste.



### 8.7 — wdrożenie, health check i rollback end-to-end w symulacji (kryterium 8, część 2)

- Opiera się na API z PR #143: publiczny widok wdrożenia, `POST /apps/{id}/health-check`, tryb `BUSINESS_STUDIO_DEPLOY_SIMULATION` (bez Dockera, tylko loopback, licencja weryfikowana normalnie).
- UI: baner trybu symulacji, identyfikator instalacji (potrzebny do licencji), pole „Licencja (JSON)” wysyłane z wdrożeniem (puste = licencja zapisana dla aplikacji, błędny JSON zatrzymany po stronie UI), przycisk „Sprawdź zdrowie” (jawna kontrola) z czasem ostatniej kontroli, historia wdrożeń z aktywnym na górze.
- E2E `e2e/release-deploy-simulated.spec.ts`: pierwsze wdrożenie bez licencji jest odrzucone → licencja podpisana testowym kluczem przebiegu → v0.1.0 aktywne i zdrowe → „Sprawdź zdrowie” → nowa wersja v0.1.1 wdrożona z zapisaną licencją → „Przywróć tę wersję” wraca do v0.1.0 → wymuszona nieudana kontrola (`DATA_ROOT/simulation/unhealthy`) daje „Niezdrowe”, a wdrożenie, które jej nie przejdzie, nie przełącza aktywnej wersji. Strona nie zawiera tokenów `runtime_token`.
- Konfiguracja E2E: `e2e/playwright.config.ts` generuje na przebieg klucz Ed25519 i magazyn zaufania (`python -m tools.deploy_simulation init`) w katalogu tymczasowym i uruchamia Studio w symulacji. `e2e/release-deploy.spec.ts` sprawdza teraz odmowę „Najpierw aktywuj licencję tej instalacji.”.
- Kontrola mutacyjna (lokalnie, nieskomitowana): gdy „Przywróć tę wersję” nie wywołuje API, E2E nie przechodzi (aktywna zostaje v0.1.1).
- Ograniczenia: symulacja nie uruchamia Runtime ani PostgreSQL, więc nie sprawdza prawdziwego startu kontenera, migracji ani odtworzenia danych. To wymaga osobnego testu na środowisku z Dockerem (Etap 12/13).

### Uzupełnienie 8.7 — uprawnienia katalogu danych Studio

- Problem na świeżej instalacji Raspberry Pi: obraz działa jako UID/GID `10001:10001`, a bind mount `/var/lib/business-studio` przykrywa właściciela ustawionego w obrazie. Właściciel hostowego katalogu był domyślnie `root`, przez co Studio nie mogło utworzyć `projects.sqlite3`; `/healthz` nie wykrywał błędu zapisu.
- `deploy/studio/prepare-data-root.sh` jawnie przygotowuje katalog danych i `previews` jako `10001:10001`, tryb `0750`, bez rekurencyjnego zmieniania istniejących plików. Odrzuca ścieżki poza docelowym katalogiem produkcyjnym i tymczasowymi katalogami testowymi oraz dowiązania symboliczne.
- Instrukcja wdrożenia uruchamia helper przed Compose i sprawdza oba endpointy: `/healthz` oraz `/api/projects`. Pierwszy projekt należy utworzyć i ponownie otworzyć w Builderze.
- CI `runtime-image` uruchamia zbudowany obraz Studio jako UID `10001:10001` z pustym, testowym bind mountem; smoke test sprawdza właścicieli i tryby katalogów, HTTP 200 na `/api/projects`, utworzenie projektu Mini CRM oraz jego odczyt po restarcie kontenera.
- PR #151 (implementacja) i #152 (dokumentacja) są scalone. Weryfikacja lokalna bieżącego kodu: `test_projects.py` oraz `test_studio_install.py` — **12 passed, 1 skipped** (Docker smoke jest pomijany na Windowsie); Ruff i `git diff --check` — zaliczone. Linux CI dla świeżego bind mountu oraz test pierwszego projektu przeszło; PR #168 dodał i zweryfikował dodatkowy smoke ARM64 przez QEMU. QEMU nie zastępuje testu na fizycznym Raspberry Pi 5. Nie uruchomiono helpera ani nie sprawdzono `/healthz`, `/api/projects`, utworzenia i ponownego otwarcia projektu na fizycznym urządzeniu; ten odbiór nadal jest otwarty.

### Aktualne uzupełnienie 8.8 — relacja formularza jako wejście workflow

- Parametr workflow typu tekst może być powiązany z polem relacji wybranym w formularzu tej samej strony. Pole jest oferowane tylko wtedy, gdy jego encja docelowa znajduje się w modelu danych projektu.
- Inspector nazywa takie pole „ID rekordu …”, aby było jasne, że workflow otrzymuje identyfikator wybranego rekordu, nie jego etykietę. Wartość pochodzi z istniejącego kontrolowanego selektora relacji Runtime.
- Brak encji docelowej wyklucza pole z listy. Zapis i operacje workflow nadal przechodzą przez istniejące API oraz autoryzację Runtime; powiązanie nie pobiera ani nie ujawnia dodatkowych rekordów.
- Testy sprawdzają wybór zgodnego pola, etykietę z encją docelową, odrzucenie brakującego celu i przekazanie wybranego ID do tekstowego parametru.
- Pozostają m.in. wartości początkowe pól relacji z wyników workflow. Wymaga to jawnej walidacji rekordu docelowego i dostępności dla bieżącej roli; obecne powiązania wyników formularzy obejmują pola skalarne.

### Kontynuacja 8.8 — domyślna relacja z wyniku workflow

- Inspector dopuszcza teraz jawne wyjścia ręcznych workflow typu tekst lub liczba dla pól relacji. Wymagana jest dodatnia, kanoniczna liczba całkowita jako ID.
- Runtime grupuje kandydatów według encji docelowej i sprawdza ich przez istniejący `resolveRecords`, który używa API z zakresem odczytu bieżącej roli. Wartość trafia do formularza tylko po otrzymaniu dokładnie tego rekordu; brak rekordu i brak dostępu mają ten sam komunikat. Zapis nadal jest ponownie sprawdzany przez backend `assert_relation_targets`.
- W trakcie kontroli dostępności Runtime blokuje wysłanie formularza. Po błędzie lub braku dostępu nie stosuje wartości z workflow i pozwala wybrać relację ręcznie.
- Blueprint akceptuje dla relacji tylko wyniki tekstowe/liczbowe; testy backendu pokrywają oba typy i odrzucenie boolean. Test E2E tworzy syntetyczną firmę i sprawdza, że wynik workflow ustawia relację oraz jej etykietę w formularzu.
- Lokalnie: `backend/tests/test_blueprint.py` — **154 passed**; Ruff dla zmienionych plików backendu — zaliczony. TypeScript, Vitest, build i E2E oczekują na środowisko frontendowe oraz CI PR.
- To przyrost 8.8, nie odbiór całego podetapu. Pozostają pozostałe wiązania danych, testy frontendu/E2E w CI oraz pełny odbiór ergonomii i przepływu aplikacji.

### 8.7 — pełny scenariusz mini-CRM w jednym projekcie (PR #204)

- Test `e2e/mini-crm-full-flow.spec.ts` przechodzi cały proces w jednym projekcie, bez edycji JSON: encje Klient i Zadanie z relacją, workflow `create_record`, strona Pulpit (formularz, tabela, przycisk uruchamiający workflow), zagnieżdżona strona Zadania w menu oraz rola „Handlowiec” (odczyt klientów, odczyt i tworzenie zadań).
- Po ponownym otwarciu projektu test sprawdza zapisane elementy: pole relacji (typ i encja docelowa), powiązanie przycisku z workflow i rolę.
- W Live Preview: CRUD, uruchomienie workflow przyciskiem, etykieta relacji w tabeli, ograniczenia roli „Handlowiec” oraz widok telefonu 390 px (kontrolki mieszczą się w szerokości ekranu), a na końcu usunięcie rekordu.
- Kontrola mutacyjna: wymuszenie minimalnej szerokości pól 600 px powoduje błąd testu.
- Ograniczenia: dane syntetyczne; przeglądarka headless z emulowanym rozmiarem ekranu (to nie jest prawdziwy telefon); brak ręcznego odbioru UI; brak testu na fizycznym Raspberry Pi. Role w Live Preview mają wspólny `user_id`, więc test nie rozróżnia zakresu `own` między rolami.
