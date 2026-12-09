# Etap 8 — Professional Builder & UI/UX

<<<<<<< codex/stage-8-form-workflow-bindings
**Status:** PR #28–#44 są scalone do `main`. PR #42 dodaje typowane daty ISO jako wyniki workflow/formularzy, PR #43 agregacje wykresów i renderery słupkowy, liniowy i kołowy, a PR #44 ochronę przed usuwaniem używanych encji/pól. `origin/main` wskazuje merge PR #44 `13ac34c`. Gałąź `codex/stage-8-form-workflow-bindings` dodaje typowane parametry manualnego workflow z bieżącego formularza; lokalnie: backend **237 passed, 5 skipped**, Vitest **201 passed** w 26 plikach, TypeScript czterech projektów, buildy obu UI, Ruff i `git diff --check` — zaliczone. Gałąź została wypchnięta, ale draft PR nie powstał z powodu 403 GitHub connector oraz nieprawidłowego tokena lokalnego `gh`. Bieżąca stacked gałąź `codex/stage-8-command-palette` dodaje globalne wyszukiwanie Buildera; Vitest **204 passed**, cztery projekty TypeScript, build Buildera i `git diff --check` — zaliczone. 8.8, odbiór 8.7 i cały Etap 8 pozostają otwarte.
=======
**Status:** PR #28–#44 są scalone do `main`. PR #44 zabezpiecza usuwanie encji i pól używanych przez Blueprint. Gałąź `codex/stage-8-binding-completion` została wypchnięta i obejmuje m.in. wartości workflow dla pól enum, test syntetycznego CRM w izolowanym Runtime Preview, wspólne ikony SVG i wiązanie kolekcji workflow z tabelą/wykresem. Backend **240 passed, 5 skipped**, Vitest **206 passed**, Ruff, TypeScript czterech projektów, buildy Vite obu UI oraz `git diff --check` — zaliczone. Pięć testów wymaga PostgreSQL przez `TEST_DATABASE_URL`; dwa ostrzeżenia deprecacyjne pozostają. Draft PR nie został utworzony: GitHub integration zwraca 403. Link: https://github.com/igoroko2/Business-Studio/pull/new/codex/stage-8-binding-completion. Po utworzeniu sprawdzić CI. Brak ręcznego odbioru UI i testu na fizycznym Raspberry Pi. 8.8, odbiór 8.7 i cały Etap 8 pozostają otwarte.
>>>>>>> main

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
- **Akcje przycisków są ograniczone.** Runtime uruchamia wskazany aktywny workflow ręczny i prosi o zadeklarowane parametry; uruchomienie nadal wymaga administratora Preview. Builder nie mapuje parametrów z pól formularza. Canvas pozostaje edytorem i nie uruchamia workflow.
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
- Ograniczenia: przycisk wyświetla pola dla zadeklarowanych parametrów, ale nie mapuje ich z formularza; ręczne uruchomienia są admin-only. Brakuje wizualnego projektanta źródeł danych dla złożonych filtrów.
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

- Dodać testy E2E głównego procesu tworzenia CRM na danych syntetycznych.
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
<<<<<<< codex/stage-8-form-workflow-bindings
- Następny krok: wypchnąć `codex/stage-8-form-workflow-bindings`, przygotować draft PR i przeanalizować CI; merge pozostaje ręczną decyzją użytkownika. Następnie kontynuować nieukończone wiązania danych 8.8 oraz formalny odbiór 8.7 na syntetycznym mini CRM. Test publikacji/deploymentu wymaga bezpiecznego dostępu do Deployment Managera; nie montować Docker socketu jako obejścia. Ręczny odbiór UI i test na fizycznym Raspberry Pi nie zostały wykonane.
=======
- PR #44 z ochroną usuwania encji i pól został scalony do `main`; GitHub Actions CI i testy integracji PostgreSQL zakończyły się powodzeniem.
>>>>>>> main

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

### Kontynuacja 8.8 — typowane daty jako wyniki workflow

- Bieżąca gałąź `codex/stage-8-date-output-binding` opiera się na scalonym PR #41 (merge commit `21bfd9a`).
- Dodano typ `date` do kontraktu wyników Blueprint i selektora Buildera. Runtime ujawnia tylko kanoniczne daty `YYYY-MM-DD`, które można sparsować jako rzeczywisty dzień kalendarzowy; daty niemożliwe, znaczniki czasu, zapisy niekanoniczne i wartości o innym typie są pomijane.
- Data może być wiązana tylko z polem typu `date`; Renderer dodatkowo sprawdza wartość przed wstawieniem jej do kontrolki HTML `input type="date"`.
- Testy regresyjne obejmują kontrakt Blueprint, sanitizację Runtime, wybór i walidację po stronie frontendu, Inspector oraz Renderer. Pełna lokalna weryfikacja: backend **231 passed, 5 skipped**, Vitest **180 passed** w 24 plikach, TypeScript czterech projektów, buildy Vite obu UI, Ruff i `git diff --check` — zaliczone. Pominięte testy wymagają PostgreSQL przez `TEST_DATABASE_URL`; pozostały dwa ostrzeżenia deprecacyjne zależności.
- Etap 8.8 pozostaje częściowy; wiązania encji/relacji, inne źródła danych, CI dla tej gałęzi i ręczny odbiór UI nadal wymagają pracy.

### Kontynuacja 8.5 — bezpieczne usuwanie encji i pól

- `DataModelPanel` pokazuje dialog potwierdzenia, który wylicza referencje do usuwanej encji lub pola. Operacja jest zablokowana do czasu usunięcia zależności.
- Referencje właściwości komponentów są rozpoznawane z katalogu typów `field` i `field_list`; obejmuje to kolumny, filtry i sortowanie tabel oraz pola wykresów, formularzy i wskaźników.
- Analiza workflow sprawdza wyzwalacze, kroki CRUD/query, warunki, referencje rekordów i przenoszenie zmiennych przez kroki zagnieżdżone. Dialog nie odczytuje ani nie modyfikuje bazy danych; wdrożenie Blueprintu nadal podlega walidacji migracji Runtime.
- Usunięcie pola wyświetlania wybiera prawidłowe pole zastępcze, a usunięcie jedynego pola encji jest zablokowane.
<<<<<<< codex/stage-8-form-workflow-bindings
- PR #44 z gałęzi `codex/stage-8-schema-deletion-guard-pr` został scalony do `main` merge commitem `13ac34c`; PR miał 5 zaliczonych kontroli. Oryginalna gałąź `codex/stage-8-schema-deletion-guard` pozostała zachowana. Lokalny odbiór wizualny nadal nie został wykonany.

### Kontynuacja 8.8 — parametry workflow z bieżącego formularza

- Bieżąca gałąź `codex/stage-8-form-workflow-bindings` dodaje edytor powiązań dla parametrów wejściowych aktywnego manualnego workflow na przycisku. Dostępne źródła to tylko zgodne typem pola formularzy na tej samej stronie.
- Runtime zbiera bieżące wartości formularza w pamięci, przed uruchomieniem łączy je z parametrami. Stan resetuje się po zmianie strony lub testowanej roli Preview, aby nie przenosić wartości formularza do innego kontekstu. Puste wymagane powiązanie blokuje wykonanie z czytelnym komunikatem; niewiązane parametry nadal są podawane w istniejącym promptcie. Wartości nie są utrwalane w Blueprint ani historii.
- Walidator Blueprint odrzuca brakujący/nieaktywny workflow, niezgodny typ, pole niewybrane w formularzu lub formularz na innej stronie. Ręczne workflow z przycisku pozostają ograniczone do istniejącej roli administratora.
- Ochrona zmian schematu uwzględnia teraz także pole użyte przez `workflow_bindings`, nawet jeśli nie jest już zaznaczone w definicji formularza.
- Weryfikacja lokalna: backend **237 passed, 5 skipped**; Vitest **201 passed** w 26 plikach; Ruff; TypeScript czterech projektów; buildy produkcyjne Vite Buildera i Runtime UI; `git diff --check` — zaliczone. Pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`; pozostały ostrzeżenia deprecacyjne OpenTelemetry i Starlette/httpx.
- Nie uruchomiono GitHub Actions dla tej gałęzi; PR wymaga push. Nie wykonano ręcznego odbioru w przeglądarce ani testu na Raspberry Pi. 8.8 pozostaje częściowy: inne źródła/typy danych i akcje przycisków wymagają dalszej pracy, a odbiór 8.7 obejmuje pełny proces CRM, Preview i testowe wdrożenie.

### Kontynuacja 8.14 — globalna wyszukiwarka Buildera

- Stacked gałąź `codex/stage-8-command-palette` dodaje przycisk w pasku narzędzi i skrót `Ctrl+K`/`⌘K`.
- Paleta indeksuje nazwy i ścieżki stron, istniejące projekty, pięć działających obszarów roboczych oraz dostępne polecenia: utworzenie strony/projektu, historia, sprawdzenie Blueprintu, Live Preview, Undo/Redo i motyw. Niedostępne akcje są wyłączone i opisane.
- Obsługuje polskie wyszukiwanie bez znaków diakrytycznych, nawigację klawiaturą, ARIA combobox/listbox i ograniczenie fokusu do dialogu.
- Lokalnie: Vitest **204 passed** w 27 plikach, TypeScript czterech projektów, produkcyjny build Buildera oraz `git diff --check` — zaliczone. Zmiany backendu nie występują.
- Nie wykonano wizualnego odbioru w przeglądarce zgodnie z instrukcją użytkownika. Gałąź jest stacked na `codex/stage-8-form-workflow-bindings`; PR powinien użyć tej bazy, aby zachować mały zakres, albo poczekać na scalony PR bazowy.
=======
- Oryginalna `codex/stage-8-schema-deletion-guard` nie figuruje już w aktywnych gałęziach GitHub. Została zastąpiona kodem z PR #44; bieżący `main` rozpoznaje referencje pól na podstawie typów komponentów z rejestru.

### Kontynuacja 8.8 — domyślne wartości workflow dla pól enum

- Tekstowy wynik aktywnego workflow ręcznego może ustawić początkową wartość pola enum formularza.
- Runtime przyjmuje wartość tylko wtedy, gdy dokładnie odpowiada opcji pola. Backend dopuszcza deklarację wyjścia tekstowego dla enum; Renderer odrzuca brak opcji, nieznane wartości i wartości innego typu.
- Inspector wyjaśnia, że wynik tekstowy musi dokładnie odpowiadać jednej z opcji pola. Wartość spoza listy nie staje się wartością formularza.
- Lokalnie: backend **236 passed, 5 skipped**; Vitest **197 passed** w 26 plikach; Ruff, TypeScript czterech projektów, buildy Vite Buildera i Runtime UI oraz `git diff --check` — zaliczone. Pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`; dwa ostrzeżenia deprecacyjne pozostają. Test wykonano na Windows, nie na fizycznym Raspberry Pi.
- Ta zmiana jest wypchnięta na `codex/stage-8-binding-completion`; draft PR i CI nie powstały, bo GitHub integration zwraca 403 przy create PR.

### Test akceptacyjny API — syntetyczny CRM w Live Preview

- Nowy test tworzy projekt z `blueprint/examples/mini-crm.json`, zapisuje nową rewizję i otwiera ponownie zapisany Blueprint. Backend potwierdza, że Blueprint jest publikowalny.
- Test uruchamia rzeczywisty proces Runtime Preview z oddzielną bazą SQLite, wyszukuje syntetycznego klienta jak tabela Runtime, tworzy i odczytuje powiązaną ofertę, wykonuje create/read/update/delete i zatrzymuje Preview ze sprzątnięciem danych. Ręczny workflow przyjmuje parametr i zwraca zadeklarowany wynik skalarny oraz ograniczoną kolekcję rekordów z wybranymi polami; asercja sprawdza identyfikator klienta i brak innych pól.
- Test dodatkowo odrzuca brak tokenu Preview i niezdefiniowaną rolę oraz potwierdza, że rola `podglad` nie może utworzyć rekordu.
- Jest to test integracyjny warstwy API/Runtime. Nie klika interfejsu Buildera, nie buduje ani nie wdraża kontenera klienta i nie zastępuje ręcznego odbioru UI.
- Po rozszerzeniu kontroli dostępu i wyjścia kolekcji: `backend/tests/test_acceptance.py` — **1 passed** (wymaga loopback, uruchomiono lokalnie poza sandboxem). Dwa ostrzeżenia deprecacyjne bibliotek pozostają.
- Pozostają: utworzenie draft PR i GitHub CI; ręczny odbiór UI; test publikacji i rzeczywistego testowego wdrożenia z health check oraz rollbackiem. W Compose Preview nie ma Deployment Managera; nie montować Docker socketu jako obejścia.

- 8.8 jest częściowo ukończony: Builder wybiera encje, pola, filtry, sortowanie i agregacje oraz wiąże skalarne wyniki workflow z tekstem, wskaźnikami i formularzami. Kolekcje wyników workflow dla tabel i wykresów są zaimplementowane w bieżącej, jeszcze nieopublikowanej zmianie opisanej poniżej. Pozostają bogatsze filtry/wiele źródeł, brakujące scenariusze kryteriów 8.15 oraz odbiór 8.7.

### Spójne ikony nawigacji Buildera i Runtime

- Symbole znakowe zastąpiono jednym komponentem SVG współdzielonym przez Builder i Runtime. Identyfikatory menu w Blueprint v1 nie zmieniły się, więc istniejące projekty zachowują kompatybilność.
- Ikony mają wspólny rozmiar, obrys i bieżący kolor tekstu; są dekoracyjne dla czytników ekranu, a etykiety narzędzi i stron pozostają tekstowe.
- Weryfikacja: Vitest **198 passed**, cztery projekty TypeScript oraz produkcyjne buildy Buildera i Runtime UI — zaliczone. Nie wykonano kontroli wizualnej w przeglądarce zgodnie z prośbą użytkownika.

### Kontynuacja 8.8 — kolekcje wyników workflow dla tabel i wykresów

- Workflow ręczny może zadeklarować kolekcję rekordów z encją i jawnie wybranymi polami. Walidator wymaga, aby wynik wskazywał zmienną `query_records` o zgodnej encji, a tabela/wykres wiązały się z tą samą encją i wyłącznie polami udostępnionymi w wyniku.
- Runtime ogranicza wynik do 100 rekordów, 20 wybranych pól oraz 1 MB odpowiedzi; tekst komórki jest ograniczony do 1000 znaków. Wyniki pozostają w bieżącej sesji Preview i nie trafiają do trwałej historii workflow.
- Builder pozwala zadeklarować kolekcję i wybrać pola bez edycji JSON, a Inspector tabeli i wykresu pozwala wybrać aktywny workflow ręczny, kolekcję oraz dostępne pola.
- Wspólny Renderer wyświetla tabelę lub agregowany wykres z kolekcji wyniku; lokalne wyszukiwanie, sortowanie i stronicowanie tabeli nie wykonują dodatkowych zapytań do backendu. Brak wyniku pokazuje wskazówkę uruchomienia workflow. Tabela nie udostępnia edycji rekordów dla tymczasowej kolekcji.
- Weryfikacja lokalna: backend **240 passed, 5 skipped**; Vitest **206 passed** w 27 plikach; cztery projekty TypeScript, buildy Vite obu UI, Ruff i `git diff --check` — zaliczone. Pięć testów PostgreSQL pominięto bez `TEST_DATABASE_URL`; testów fizycznego Raspberry Pi i przeglądarkowego odbioru nie wykonano.
- Ograniczenia: kolekcja jest wynikiem ręcznego workflow w sesji Preview, bez trwałego przechowywania; konfiguracja danych tabeli/wykresu nadal wymaga wyboru encji i pól w Inspectorze. Nie ma jeszcze wizualnego łączenia wielu źródeł ani wielokrotnego odświeżania wyniku w ramach długiej sesji.
- Zmiana jest wypchnięta na `codex/stage-8-binding-completion`; GitHub integration odmówiła utworzenia draft PR (403). Utworzyć draft ręcznie z linku podanego na początku pliku i sprawdzić GitHub Actions. Nie scalać automatycznie.
>>>>>>> main
