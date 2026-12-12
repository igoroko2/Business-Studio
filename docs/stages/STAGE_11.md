# Etap 11 — Business Intelligence & Reporting

## Aktualny status (2026-12-12, `main` po PR #311)

Etap 11 jest **nadal w toku**. Serwerowe agregacje i cache są w `main` (#301), PDF po stronie serwera działa (#208), trigger `report.completed` jest dostępny w Workflow Designerze (#309), a dostarczanie migawek ma backendowy przepływ z allowlistą odbiorców (#242, #282, #284, #287). Pozostałe jawne zadania to #269 (konfiguracja odbiorców zaplanowanych raportów w Runtime UI) i #270 (pierwszy wersjonowany katalog szablonów CRM/sprzedaż). Dodatkowo pozostają niepełny odbiór użytkowy, pomiar wydajności na Pi i przegląd pełnych kryteriów akceptacji. Nie zamykaj etapu po scaleniu #269/#270 bez ponownego audytu wszystkich wymagań. Tabela i wpisy poniżej są snapshotem sprzed #301/#309; ich backlog nie jest bieżący.

### Historyczny snapshot po PR #209

Poniższa tabela porównywała kryteria Etapu 11 z kodem i testami w ówczesnym `main`:

| Obszar | Kod w `main` | Testy automatyczne (E2E headless, chyba że zaznaczono inaczej) | Brak lub niepotwierdzone |
| --- | --- | --- | --- |
| Agregacje i metryki | `count`, `sum`, `avg`, `min`, `max` po stronie serwera; porównanie okresów; metryki wyliczane z dwóch agregatów (#187 API, #190 UI); trendy w przedziałach miesiąc/kwartał/rok (#189) | pulpit KPI (#156), porównanie okresów (#180), metryki wyliczane (#190) | trendy jako osobny typ metryki |
| Wykresy | liniowy, słupkowy, obszarowy, kołowy, pierścieniowy, skumulowany, lejkowy, postęp, kombinowany (#147); przedziały dat z polskimi etykietami (#195, #197) | układ wykresu słupkowego (#194), przedziały dat (#195, #197) | wykres kombinowany z więcej niż dwiema metrykami |
| Filtry globalne | okres, enum, relacja, pole Tak/Nie (#201); filtr tekstu i zakres liczb wypełniane przez czytelnika raportu grupowanego (backend #240 w PR #278, Builder i Runtime UI #261) | zakres dat (#180), relacja (#186), Tak/Nie z harmonogramem (#201), tekst i zakres liczb raportu z przypięciem w harmonogramie (#261) | filtry tekstu i zakresu liczb dla KPI, wykresów i tabel (kontrakt #240 obejmuje tylko raport) |
| Raporty | raport grupowany: dwa poziomy, sortowanie, suma, przedział miesiąc/kwartał/rok (#200) | miesiąc, CSV, XLSX i druk (#200); kwartał z drugim grupowaniem, sortowanie po wartości malejąco, kolejność w CSV (#209) | szablony raportów dziedzinowych (finanse, magazyn, projekty, serwis) |
| Eksport | CSV, XLSX, druk z nagłówkiem, stopką i numeracją stron (#137); PDF po stronie serwera dla raportu i migawki (#208, reportlab, ADR-0008, smoke AMD64/ARM64 w obrazie) | CSV/XLSX (#156, #200, #209); PDF raportu i migawki z poziomu Runtime UI (#216, sekcja 11.6n) | logo w eksporcie |
| Harmonogramy | dzienne harmonogramy z migawką zależną od uprawnień, historia, eksport i druk migawki, filtry enum/relacji/Tak/Nie i względne okresy; `lost_lease` (#185) | migawka z prawdziwego schedulera (#182), migawka raportu kwartalnego z serią i sortowaniem (#209) | dostarczanie migawek e-mailem przez workflow `report.completed` i istniejący provider SMTP (#242, sekcja „11.6 — dostarczanie migawek e-mailem”); brak UI wyzwalacza w Workflow Designerze i ręcznego odbioru |
| Zakres `own` | agregaty, eksporty i migawki respektują `Scope.OWN` | tylko backend. Role w Live Preview mają wspólny `user_id` (`preview-user`), więc E2E nie odróżni rekordów różnych ról; pełny test wymaga ukończenia i odbioru SEC-02 | E2E zakresu `own` |
| Wydajność | agregacje backendowe, limit czasu SQLite, opcjonalne indeksy z benchmarkiem | backend: identyczne wyniki i użycie indeksu w benchmarku (#114) | cache wyników; pomiar na Raspberry Pi |

Odbiór użytkowy („użytkownik bez kodu tworzy dashboard, metryki, filtry, raport, eksport i harmonogram; wyniki zweryfikowane na znanych danych”) nie został wykonany ręcznie. Etap 11 pozostaje w toku.

## Stan na `main` (2026-12-10, `23d5c4d`) — historyczny

Sprawdzono przez GitHub API: każdy PR wymieniony w tym pliku (#82–#116 i #118) jest zamknięty jako scalony, a jego ostatni commit jest zawarty w `main` (porównanie `compare/<head>...main` zwraca `ahead`). Dotyczy to także PR-ów scalanych najpierw do gałęzi stosu (#89–#97, #99–#106, #111, #112, #114, #115); trafiły do `main` przez PR #107 i #113 albo późniejsze scalenia. Wzmianki „otwarty”, „gotowy do przeglądu” lub „bazuje na” w sekcjach poniżej są historyczne.

Kryteria Etapu 11 z `MASTER_ROADMAP.md` porównane z kodem `main` (przegląd kodu, bez odbioru w przeglądarce):

| Obszar | W kodzie `main` | Brak lub niepotwierdzone |
| --- | --- | --- |
| Agregacje i metryki | `count`, `sum`, `avg`, `min`, `max` po stronie serwera (`runtime/api.py`, `runtime/analytics.py`); porównanie okresów z deltą i procentem; formatowanie metryk; cel w wykresie postępu | metryki wyliczane (formuły), trendy jako osobna metryka |
| Wykresy | liniowy, słupkowy, obszarowy, kołowy, pierścieniowy, skumulowany, lejkowy, postęp, kombinowany (słupki + linia, dwie osie) | wykres kombinowany z więcej niż dwiema metrykami lub podziałem serii |
| Filtry globalne | okres (KPI, wykresy, tabele), wybór enum (status/kategoria), relacja (np. klient/pracownik) | filtry własnych pól poza enum i relacją |
| Raporty | tabelaryczny raport grupowany: dwa poziomy grupowania, sortowanie, suma końcowa | szablony raportów finansowych, magazynowych, projektowych i serwisowych |
| Eksport | CSV, XLSX, widok druku z opcją „Zapisz jako PDF” w przeglądarce | PDF generowany po stronie serwera; logo, nagłówki, stopki i numeracja stron w eksporcie |
| Harmonogramy | dzienne harmonogramy z migawką zależną od uprawnień, historia, eksport CSV/XLSX i druk migawki, filtry enum/relacji i względne okresy | odbiorcy i dostarczanie (e-mail istnieje tylko jako testowy sink Live Preview, test PR #115) |
| Alerty | syntetyczny alert harmonogram → workflow → testowy sink e-mail | produkcyjne dostarczanie i gotowe typy alertów biznesowych |
| Wydajność | agregacje backendowe, limit czasu zapytań SQLite, opcjonalne indeksy z benchmarkiem | cache wyników; pomiar na Raspberry Pi |

Odbiór użytkowy („użytkownik bez kodu tworzy dashboard, metryki, filtry, raport, eksport i harmonogram; wyniki zweryfikowane na znanych danych”) nie został wykonany. Etap 11 pozostaje w toku.

## Cel i kolejność

Etap 11 buduje raportowanie na wersjonowanym Blueprint i istniejącym Runtime. Zapytania są deklaratywne, wykonywane przez backend i podlegają tym samym uprawnieniom do encji oraz rekordów co zwykły odczyt. Blueprint nie może przenosić dowolnego SQL.

Prace są dzielone na PR-y. Obecny stan nie oznacza ukończenia całego Etapu 11 ani kryteriów akceptacji z `MASTER_ROADMAP.md`.

## Audyt wejściowy

- Blueprint i Inspector znają podstawowe agregacje `count`, `sum`, `avg`, `min`, `max`; wykresy grupują dane.
- Runtime pobierał pierwsze 100 rekordów każdej encji, a Builderowy renderer liczył z nich KPI i wykresy po stronie przeglądarki. Wyniki dla większych tabel były niepełne, a start aplikacji pobierał dane encji niepotrzebne do pierwszego widoku.
- Backend nie miał kontrolowanego endpointu agregującego pełny zbiór danych.
- Tabele i wyszukiwarki relacji mają własne zapytania stronicowane, więc mogą pozostać pobierane na żądanie.
- Dostępne role autoryzują odczyt encji oraz zakres `own`; model nie ma jeszcze niezależnych uprawnień do poszczególnych pól.

## 11.1 — agregacje Runtime po stronie serwera

Zakres pierwszego PR:

- dodać endpoint agregacji bez wykonywania SQL z Blueprintu lub żądania;
- zezwolić wyłącznie na `count`, `sum`, `avg`, `min`, `max` oraz pola z definicji encji;
- stosować `Action.READ` i zakres `own` w samym zapytaniu;
- limitować grupy wykresu do 100, oznaczać obcięcie i odrzucać niebezpieczne lub wysokokardynalne typy pól;
- ustawić limit czasu zapytania dla PostgreSQL i odpowiedź bez cache;
- zachować dokładną wartość dziesiętną z bazy jako tekst w API;
- przełączyć KPI i wykresy Runtime na agregaty serwerowe oraz przestać wczytywać pierwszą stronę każdej encji podczas startu;
- zachować lokalne przykładowe agregacje Canvas Buildera oraz agregacje z jawnego wyniku workflow.

Kryteria dla tej części:

- wynik agregacji uwzględnia wszystkie pasujące rekordy, nie tylko pierwszą stronę;
- odczyt jest ograniczony rolą i `own`;
- niepoprawne pola/agregacje są odrzucane, a liczba grup ograniczona;
- backend i front sprawdzają kontrakt, a PostgreSQL CI sprawdza przenośność SQL.

### Zrealizowane w PR #83

- `GET /api/runtime/analytics/{entity}` liczy agregaty bezpośrednio w SQLAlchemy; do bazy trafiają wyłącznie nazwy pól z Blueprintu i jedna z pięciu dozwolonych funkcji.
- Agregaty respektują `Action.READ` i `Scope.OWN`; wartości dziesiętne są zwracane jako tekst, grupy ograniczone do 100, a PostgreSQL ma limit zapytania 5 sekund.
- Runtime przestał pobierać po 100 rekordów z każdej encji przy starcie. KPI i wykresy korzystają z endpointu; przykładowe dane Buildera i jawne wyniki workflow zachowują dotychczasowe renderowanie.
- Lokalnie po aktualizacji z `main` przez PR #82: backend **427 passed, 6 skipped**, Vitest **271 passed**, TypeScript czterech projektów, buildy obu UI, Ruff, `pip check` i `git diff --check` zaliczone. GitHub Actions i PostgreSQL CI dla PR #83 przeszły **5/5**.
- Nie wykonano testu wizualnego w przeglądarce ani na fizycznym Raspberry Pi.

## Dalsze podetapy

1. **11.2 Data Source Designer:** wizualne pola, relacje, filtrowanie, zakresy dat, sortowanie, parametry i agregacje; najpierw kontrakt bez SQL, następnie interfejs Buildera.
2. **11.3 Metrics Engine:** procenty, trendy i porównania okresów z ustaloną precyzją walut, zaokrągleń i stref czasowych.
3. **11.4 Dashboard Designer:** dalsze globalne filtry i synchronizacja komponentów na istniejącym Canvas. Część 11.4a dostarcza zakres dat dla KPI i wykresów; 11.4b rozszerza go na tabele Runtime; 11.4c dodaje filtr enum dla statusu/kategorii.
4. **11.5 Report Builder:** tabele, grupowania i raporty dziedzinowe z backendową autoryzacją.
5. **11.6 Eksport i planowanie:** PDF/XLSX/CSV/druk, harmonogram, dostarczanie, historia i bezpieczne ponawianie.
6. **11.7 Alerty i wydajność:** alerty przez Workflow, limity, indeksy i pomiary na danych syntetycznych.

## Zależności i ograniczenia

- Promocje etapu 10 (#79–#82) są scalone do `main`; pełny formalny odbiór etapu 10 nadal pozostaje otwarty.
- Raporty muszą respektować uprawnienia także dla agregacji i eksportów. Nie wolno ujawniać wartości przez agregację, jeśli użytkownik nie ma prawa READ do encji.
- Wykresy obsługują ograniczoną liczbę grup; pozostałe kategorie muszą być jawnie oznaczone jako pominięte.
- Nie deklarować ukończenia harmonogramu raportów, PDF, filtrów globalnych ani pełnego BI przed implementacją i testami.

## Weryfikacja

Każdy PR powinien uruchomić odpowiednie testy backendu, PostgreSQL, Runtime UI, TypeScript, build i Ruff. Używać wyłącznie syntetycznych rekordów. Wizualny odbiór aplikacji i test na fizycznym Raspberry Pi pozostają osobnymi czynnościami.

## 11.2a — kontrakt bezpiecznych filtrów analitycznych

- Agregacja przyjmuje do 12 powtarzanych filtrów JSON w query string; każdy ma tylko `field`, `operator`, `value`.
- Dozwolone operatory: `equals`, `contains`, `gt`, `gte`, `lt`, `lte`. Porównania zakresowe działają dla liczb, dat i dat/czasów; `contains` tylko dla typów tekstowych.
- Nazwy pól są sprawdzane względem encji Blueprintu, wartości walidowane według typu i wiązane przez SQLAlchemy. Warunki łączą się przez AND i nadal respektują READ oraz zakres `own`.
- Limit to 12 filtrów, maksymalnie 1000 znaków wartości, 1400 znaków na definicję i 4096 znaków łącznie. Nie ma OR, relacyjnego joinu ani swobodnego SQL.
- Runtime TypeScript serializuje filtry. Wizualny edytor Inspector w części 11.2b wiąże właściwości komponentów z tym kontraktem.
- Weryfikacja gałęzi 11.2a lokalnie: pełny backend **427 passed, 6 skipped**, Vitest **271 passed**, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check` i `git diff --check` zaliczone. GitHub CI dla PR #84 zakończyło się **5/5**; sześć testów PostgreSQL przeszło w jobie `backend-postgres`.

## 11.2b — wizualny edytor filtrów analitycznych

- Inspector udostępnia warunki dla wykresów i wskaźników w sekcji Dane: pole, operator i wartość; warunki są łączone przez AND, mają limit 12 i można je usuwać.
- Lista pól pokazuje tylko wspierane typy. Zmiana pola czyści poprzednią wartość i dobiera dozwolone operatory; tekst ma równość/wyszukiwanie fragmentu, a liczby i daty również porównania zakresowe.
- Wartości korzystają z właściwych kontrolek dla tekstu, liczb, enum, boolean i daty. Data/czas ISO ma jawne objaśnienie UTC. Puste warunki są sygnalizowane przed zapisem.
- Zapisany Blueprint przechodzi walidację po stronie backendu: kontrola kształtu i kluczy, limitów rozmiaru, istnienia pola, zgodności operatora i typu oraz wartości liczbowych, dat, boolean i enum. Filtry encji są odrzucane dla komponentów opartych o wynik workflow.
- Canvas filtruje syntetyczne dane lokalnie; Runtime przekazuje te same warunki do serwerowej agregacji. Porównania dat/czasu uwzględniają strefę podaną w ISO.
- Po PR #84: backend **427 passed, 6 skipped**, Vitest **271 passed**, TypeScript czterech projektów, oba buildy UI, Ruff, `pip check` i `git diff --check` zaliczone; CI #84 **5/5**.
- Weryfikacja 11.2b lokalnie: backend **437 passed, 6 skipped**, Vitest **276 passed** (39 plików), TypeScript wszystkich czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check`, kontrola JSON katalogu i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL. GitHub CI dla PR #85 przeszło **5/5**.
- Ręczny odbiór przeglądarkowy pominięto zgodnie z prośbą użytkownika.

## 11.3a — porównanie okresów w Runtime (PR #86)

- `GET /api/runtime/analytics/{entity}/comparison` porównuje `count`, `sum`, `avg`, `min` lub `max` dla wskazanego pola daty i tego samego zestawu opcjonalnych filtrów analitycznych.
- Okno ma od 1 do 366 dni i korzysta z jawnej strefy IANA (`timezone`, domyślnie `UTC`). Dla pola `date` porównywane są dwa sąsiednie zakresy pełnych lokalnych dni, łącznie z bieżącym dniem. Dla `datetime` zakres bieżący kończy się w chwili żądania, a poprzedni ma te same lokalne godziny zegarowe; granice są przekazywane do SQL w UTC.
- Oba agregaty są liczone jednym zapytaniem SQL, ograniczonym do READ oraz `own`. Identyfikatory pól pochodzą z Blueprintu, operacje są wybierane z zamkniętego zestawu, a filtry pozostają typowane i parametryzowane. Pole daty porównania nie może być równocześnie filtrem.
- Wyniki bazowe zachowują dokładny typ (`int` lub tekst dziesiętny). `change` jest dokładną różnicą dziesiętną; `change_percent` dzieli różnicę przez bezwzględną wartość poprzedniego okresu i zaokrągla do 2 miejsc metodą half-up. Dla poprzedniej wartości równej zero procent zmiany wynosi `null`.
- Builderowy i Runtime UI komponent wskaźnika otrzymuje konfigurację porównania w części 11.3b; w Builder Canvas nadal pokazuje agregat przykładowych danych, a rzeczywisty trend renderuje Runtime.
- W 11.3c poniżej dodano lokalizowane formatowanie wartości oraz opcjonalny kod waluty dla KPI, wykresów i raportów. Nadal nie ma przeliczeń kursowych ani semantyki księgowej; kod waluty opisuje wyłącznie prezentowaną wartość.
- PR #86 został scalony do `main` przed #87. GitHub CI i PostgreSQL CI: **5/5**. Lokalnie pełny backend: **447 passed, 6 skipped**, Ruff, `pip check` i `git diff --check` zaliczone; pominięte testy wymagają lokalnego PostgreSQL.
- Nie wykonano testu wizualnego w przeglądarce ani na Raspberry Pi.

## 11.3b — konfiguracja i prezentacja porównania KPI (PR #87)

- Blueprint `stat` ma opcję porównania z poprzednim okresem, wybór pola `date`/`datetime`, długość okna 1–366 dni i strefę IANA. Inspector pokazuje pola zaawansowane po włączeniu opcji; przy braku pól daty wyjaśnia, czego brakuje.
- Przełączenie wskaźnika na wynik workflow wyłącza porównanie encji. Zmiana encji dopasowuje pole daty, jeśli istnieje; walidator Blueprint sprawdza encję, pole, źródło, filtry i strefę czasową.
- Runtime korzysta z endpointu porównania, pokazuje bieżącą wartość, trend procentowy, poprzedni okres i czytelny stan błędu/ładowania. Request można anulować przy zmianie komponentu lub konfiguracji.
- Formatter KPI i etykiet wykresów zachowuje wartości dziesiętne jako tekst, aby nie zgubić precyzji dużych liczb. Wartości osi wykresu nadal są rzutowane na `Number` do geometrii SVG i są przybliżone; etykiety zachowują tekst zwrócony przez serwer.
- Lokalna weryfikacja podetapu: pełny backend **453 passed, 6 skipped**; pełny Vitest **281 passed**; TypeScript czterech projektów; buildy Buildera i Runtime UI; Ruff i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL. Uwaga: zastane lokalne `node_modules` nie odpowiadają `package-lock.json` (lokalnie Vite 5.4.11/Vitest 2.1.8, lockfile Vite 8.4.2/Vitest 5.1.2), więc frontendowe wyniki lokalne są orientacyjne; autorytatywna weryfikacja wersji lockfile jest w GitHub CI.
- PR #87 został scalony do `main` po PR #86. GitHub CI i PostgreSQL CI przeszły **5/5** dla commita `f86ff07`, włącznie z zależnościami zapisanymi w lockfile.
- Formatowanie wartości i walut opisuje następny podetap 11.3c. Odbiór wizualny w przeglądarce i Raspberry Pi pozostaje niewykonany.
- Nie wykonano odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

## 11.3c — formatowanie prezentacji metryk (PR #95)

- Inspector `stat`, `chart` i `report` pozwala wybrać prezentację liczby albo waluty, lokalizację `pl-PL`, `en-GB` lub `en-US` oraz — dla waluty — kod ISO `PLN`, `EUR`, `USD` lub `GBP`. Ustawienia waluty są widoczne dopiero po wybraniu formatu „Waluta”.
- Wspólny renderer Buildera i Runtime grupuje tysiące, używa separatora dziesiętnego właściwego dla lokalizacji i prezentuje walutę jako kod ISO. Wartości dziesiętne są nadal zaokrąglane bez przejścia przez niedokładną arytmetykę `Number`; waluty pokazują dwie cyfry ułamkowe.
- Formatowanie jest wyłącznie wizualne: nie przelicza kursów, nie zmienia danych źródłowych ani wyeksportowanych wartości CSV/XLSX. Kod waluty nie potwierdza waluty zapisanej w modelu danych.
- Blueprint ogranicza ustawienia do wartości wymienionych w katalogu komponentów; nieprawidłowa lokalizacja i waluta są odrzucane.
- Weryfikacja lokalna: pełny Vitest **312 passed**; backend **471 passed, 6 skipped** (pominęte testy wymagają PostgreSQL); TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, walidacja JSON katalogu i `git diff --check` zaliczone. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od lockfile (`8.4.2`/`5.1.2`), więc GitHub Actions pozostaje autorytatywne dla wersji lockfile. Nie wykonano odbioru wizualnego w przeglądarce ani testu na fizycznym Raspberry Pi.
- PR #95 kontynuuje stos na bazie `codex/stage-11-grouped-report-print`; PR #94 (merge `d9b786d`) jest już w tej gałęzi bazowej, ale nie jest przez to scalony do `main`. GitHub Actions i PostgreSQL CI przeszły dla commita implementacji `90319df`; po aktualizacji tej dokumentacji workflow sprawdzą też końcowy commit.

## 11.4a — globalny zakres dat dla KPI i wykresów (PR #88)

- Nowy komponent `date_filter` udostępnia na stronie dostępne pola „Od” i „Do” oraz czyszczenie zakresu. Na jednej stronie może istnieć najwyżej jeden taki komponent.
- KPI i wykresy mogą wskazać własne pole typu `date` jako `global_date_field`. Zakres działa łącznie z istniejącymi filtrami analitycznymi i jest włączny; niewypełniona granica nie dodaje warunku. Nie jest wymagany kod ani SQL.
- Runtime przekazuje zakres przez istniejący typed Analytics API, które nadal egzekwuje READ i zakres `own`. Filtr dotyczy tylko komponentów jawnie powiązanych z polem daty; nie filtruje samoczynnie wszystkich komponentów na stronie.
- Blueprint waliduje obecność pojedynczego filtra, typ pola, zgodność encji i źródła danych. Komponenty workflow nie obsługują tego powiązania. Stat nie może używać tego samego pola jednocześnie do zakresu globalnego i porównania okresu.
- Istniejący limit API to 12 filtrów; przy powiązaniu globalnego zakresu Builder ogranicza ręczne filtry komponentu do 10, aby zostawić dwa miejsca dla granic dat.
- Zakres tego przyrostu obejmuje wyłącznie pola `date`, nie `datetime`. Nie ma jeszcze globalnego filtrowania po innych wymiarach ani wspólnych filtrów wybierających encje, statusy czy użytkowników.
- Weryfikacja lokalna: pełny backend **456 passed, 6 skipped** (lokalne testy PostgreSQL pominięte bez `TEST_DATABASE_URL`); pełny Vitest **286 passed** w 40 plikach; Ruff, TypeScript Buildera i pozostałych projektów oraz `git diff --check` zaliczone. Zostały ostrzeżenia deprecacyjne OpenTelemetry i Starlette/httpx.
- PR #88 jest gotowy do przeglądu; wszystkie **5/5** kontroli GitHub przeszło na najnowszym wówczas commicie `1d4fec8`, w tym PostgreSQL 16, pełny backend, frontend, oba obrazy i skan zależności.
- Lokalne frontendowe zależności nie odpowiadają `package-lock.json` (lokalnie Vite 5.4.11/Vitest 2.1.8, lockfile Vite 8.4.2/Vitest 5.1.2), dlatego weryfikacją wersji lockfile będzie CI. Testy wizualne w przeglądarce i Raspberry Pi nie zostały wykonane.

## 11.5a — tabelaryczny raport grupowany (PR #91)

- Katalog komponentów udostępnia „Raport grupowany”. W Builderze można wybrać encję, wspierane pole grupujące, agregację (`count`, `sum`, `avg`, `min`, `max`), pole liczbowe i warunki analityczne.
- Raport może jawnie powiązać się z globalnym zakresem dat i selektorem enum tej samej strony. Backend waliduje obecność wymaganej encji i pola grupującego, dozwolone typy pól i wymagane pole liczbowe dla agregacji innych niż `count`.
- Runtime korzysta z istniejącego typowanego Analytics API; zapytanie respektuje READ, zakres `own` i limity API. Nie przenosi SQL ani logiki dostępu do Blueprintu. Builder pokazuje raport z syntetycznych próbek.
- Widok przedstawia grupy w dostępnej tabeli, obsługuje stan ładowania, brak wyników i błędy API, zachowuje precyzję wartości dziesiętnych oraz jawnie sygnalizuje limit 100 grup.
- Jest to pierwszy przyrost 11.5. Raporty dziedzinowe, dodatkowe grupowania/parametry i odbiór scenariuszy nietechnicznych pozostają do wykonania. Eksport PDF/XLSX/CSV/druk i harmonogramy należą do 11.6 i nie są częścią tego PR-a.
- Lokalna weryfikacja: pełny backend **469 passed, 6 skipped**; pełny Vitest **302 passed** w 40 plikach; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, `pip check`, kontrola JSON katalogu i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL. Pozostały dwa znane ostrzeżenia deprecacyjne FastAPI/OpenTelemetry oraz Starlette/httpx. GitHub Actions oraz PostgreSQL CI przeszły **5/5** dla commita `6b424c9`; PR #91 bazuje na PR #90 i nie został scalony.
- Lokalny frontend używa Vite 5.4.11/Vitest 2.1.8 z istniejącego `node_modules`, podczas gdy lockfile przypina Vite 8.4.2/Vitest 5.1.2. GitHub Actions zweryfikuje wersje lockfile i PostgreSQL CI. Nie wykonano odbioru w przeglądarce ani testu na Raspberry Pi.

## 11.6a — eksport CSV raportu grupowanego (PR #92)

- Runtime udostępnia eksport CSV raportu grupowanego dopiero po otrzymaniu wyników z autoryzowanego Analytics API; eksport obejmuje dokładnie maksymalnie 100 grup widocznych w raporcie i nie wykonuje dodatkowego zapytania.
- Przycisk jest pokazywany tylko, gdy aktywna rola ma uprawnienie odczytu/eksportu dla encji. Backend nadal egzekwuje READ i zakres `own` przy pobraniu raportu.
- CSV zawiera etykiety kolumn oraz oryginalną precyzję agregatów, używa UTF-8 BOM i poprawnego cytowania. Tekst rozpoczynający się od składni formuł arkusza jest neutralizowany; nazwa pliku jest ograniczona i bezpieczna dla systemu plików.
- Ten przyrost nie realizuje PDF, XLSX, drukowania, planowania, dostarczania ani historii raportów. Należą one do kolejnych podetapów 11.6.
- Lokalna weryfikacja: pełny Vitest **306 passed** w 41 plikach; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; `git diff --check` zaliczone. Lokalne narzędzia Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od wersji z lockfile (`8.4.2`/`5.1.2`); CI na lockfile jest autorytatywne. GitHub Actions i PostgreSQL CI przeszły **5/5** dla commita `25d45e3`.
- Nie wykonano odbioru w przeglądarce ani testu na Raspberry Pi.

## 11.6b — drukowalny widok raportu grupowanego (PR #93)

- Runtime otwiera osobne, samodzielne podsumowanie do druku z maksymalnie 100 grup już załadowanych przez raport. Nie wykonuje nowego zapytania i pokazuje wyłącznie wyniki dostępne aktualnej roli.
- Treść, tytuł i etykiety są kodowane jako tekst HTML; widok nie zawiera skryptów ani zewnętrznych zasobów. Drukowanie i zapis jako PDF odbywają się przez standardowy dialog przeglądarki.
- Przycisk jest dostępny dla roli z prawem odczytu encji. Gdy przeglądarka zablokuje nowe okno, Runtime informuje o potrzebie zezwolenia na popup.
- Lokalna weryfikacja bieżącego drzewa: pełny Vitest **307 passed** w 41 plikach; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; testy ukierunkowane raportu (37 passed) i `git diff --check` zaliczone. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od lockfile (`8.4.2`/`5.1.2`); GitHub Actions weryfikuje wersje lockfile. Nie wykonano odbioru w przeglądarce ani testu na Raspberry Pi.
- GitHub Actions oraz PostgreSQL CI przeszły **5/5** dla commita `665dc29`. PR #93 jest ułożony na PR #92; nie został scalony.

## 11.6c — eksport XLSX raportu grupowanego (PR #94)

- Runtime udostępnia `GET /api/runtime/analytics/{entity}/export` i generuje arkusz `Raport` po stronie serwera. Zapytanie korzysta z typowanych filtrów, dozwolonych agregacji i pól Blueprintu oraz ponownie egzekwuje `READ` i zakres `own`.
- Eksport obejmuje najwyżej 100 grup, zgodnie z ograniczeniem widoku raportu. Wartości etykiet i agregatów dziesiętnych zapisuje jako tekst, aby zachować dokładność i uniemożliwić wykonanie tekstu formułą arkusza; agregaty liczbowe pozostają liczbowe.
- Runtime UI przekazuje aktywne filtry i rolę do endpointu, sprawdza MIME odpowiedzi, pobiera plik z bezpieczną nazwą i pokazuje komunikat przy błędzie. Nie ma niekontrolowanego SQL po stronie klienta.
- Lokalna weryfikacja bieżącego drzewa: pełny backend **470 passed, 6 skipped** (pominięte testy wymagają PostgreSQL); Vitest **309 passed** w 41 plikach; Ruff, TypeScript czterech projektów, produkcyjne buildy Buildera i Runtime UI oraz `git diff --check` zaliczone. Pełny lokalny pytest uruchomiono poza sandboxem z powodu testów ACL Windows i lokalnych procesów. Lokalny Vite/Vitest (`5.4.11`/`2.1.8`) różni się od lockfile (`8.4.2`/`5.1.2`), więc wersje lockfile zweryfikuje GitHub CI.
- PR #94 został scalony do `codex/stage-11-grouped-report-print` merge commitem `d9b786d`; nie oznacza to automatycznego scalenia do `main`. GitHub Actions i PostgreSQL CI przeszły **5/5** dla commita `483e6d3`. Nie wykonano odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

## 11.4b — globalny zakres dat dla tabel Runtime (PR #89)

- Tabele zasilane encją mogą wskazać pole typu `date` powiązane ze wspólnym zakresem strony. Builder Canvas filtruje przykładowe rekordy, a Runtime przekazuje granice do stronicowanego endpointu rekordów.
- API parsuje powtarzane filtry typowanego Analytics API; pola i wartości waliduje względem Blueprintu, a warunki pozostają parametryzowane. Odczyt zachowuje READ i zakres `own`; tabele oparte o wynik workflow nie obsługują tego powiązania.
- Pole jest dostępne w Inspectorze tylko dla tabel encji, a zmiana źródła na workflow usuwa niezgodne powiązanie. Blueprint ponownie waliduje źródło, typ pola i obecność komponentu zakresu dat na tej samej stronie.
- Lokalna weryfikacja: backend **458 passed, 6 skipped**; Vitest **290 passed** w 40 plikach; TypeScript wszystkich czterech projektów; buildy Buildera i Runtime UI; Ruff oraz `git diff --check` zaliczone. Sześć pominiętych testów lokalnych wymaga PostgreSQL; wymagany jest PostgreSQL CI PR-a.
- Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od wersji z lockfile (`8.4.2`/`5.1.2`), więc CI na lockfile jest autorytatywne. Nie wykonano ręcznego odbioru w przeglądarce ani na Raspberry Pi.

## 11.4c — globalny filtr wyboru dla statusu i kategorii (PR #90)

- Komponent strony „Filtr wyboru” udostępnia wartości pola enum wybranej encji. Tabele, KPI i wykresy mogą jawnie wskazać selektor w Inspectorze; filtr działa tylko dla komponentów zasilanych tą samą encją na tej samej stronie.
- Runtime dodaje wybraną wartość jako typowany warunek equals do istniejącego Analytics API. Backend weryfikuje pole i wartość według Blueprintu oraz ponownie egzekwuje uprawnienie READ i zakres own; Builder Canvas stosuje ten sam warunek do syntetycznych danych.
- Można połączyć filtr statusu/kategorii z filtrami analitycznymi i globalnym zakresem dat. Limit API wynosi 12 warunków; selektor rezerwuje jedno miejsce, a zakres dat dwa. Inspector ogranicza liczbę ręcznych filtrów stosownie do obu powiązań.
- Wybór jest lokalny dla aktualnie renderowanej strony. Zmiana encji lub źródła danych usuwa niezgodne powiązanie. Workflow output nie obsługuje globalnego filtra encji.
- Blueprint wymaga selektora na stronie i zgodnej encji/pola enum. Opcje globalnego selektora są ograniczone do 100 niepustych, przyciętych wartości, maksymalnie 1000 znaków każda; pozwala to zachować zgodność z walidacją i limitami typowanego API. Niepoprawne opcje blokują zapis Blueprintu, a Runtime pokazuje stan błędu zamiast wysyłać nieprawidłowy filtr.
- Lokalna weryfikacja: pełny backend 466 passed, 6 skipped; pełny Vitest 300 passed w 40 plikach; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, pip check, kontrola JSON katalogu i git diff --check — zaliczone. Sześć pominiętych testów wymaga PostgreSQL.
- Lokalne node_modules zawierają Vite 5.4.11 i Vitest 2.1.8, a lockfile przypina Vite 8.4.2 i Vitest 5.1.2; npm nie jest dostępny jako polecenie w tej sesji, więc istniejące node narzędzia uruchomiono bezpośrednio. Wersje z lockfile i PostgreSQL zweryfikuje GitHub Actions.
- Commit implementacji PR #90 (517e81d) przeszedł wszystkie 5/5 kontroli GitHub Actions: backend, PostgreSQL 16, frontend, runtime-image i security-scan. PR jest ułożony na #89; scalać dopiero po #88 i #89.
- Nie wykonano ręcznego odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

## 11.4d — wykresy obszarowe i pierścieniowe

- Blueprint v1 i wspólny katalog komponentów udostępniają typy `area` (obszarowy) oraz `donut` (pierścieniowy). Inspector pokazuje polskie etykiety, a Builder i Runtime renderują je przez ten sam renderer.
- Wykres obszarowy zachowuje osie, punkty i etykiety wykresu liniowego, wypełniając obszar do poziomu zero także przy wartościach ujemnych. Wykres pierścieniowy pokazuje proporcje, legendę i sformatowaną sumę w środku.
- Wartości ujemne nie mają sensu dla wykresu udziałów: pie/donut pokazują wtedy wyjaśniający stan pusty. Nie dodano jeszcze wykresów skumulowanych, mieszanych, lejkowych ani zaawansowanego projektowania wizualnego.
- Testy renderera obejmują geometrię obszaru względem zera, sumę i wycinki pierścienia oraz ujemne wartości. Walidacja Blueprintu nadal dopuszcza wyłącznie jawne typy z katalogu.
- Weryfikacja lokalna: Vitest **315 passed** w 41 plikach; testy Blueprintu **140 passed**; TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, poprawność JSON katalogu i `git diff --check` zaliczone. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od lockfile (`8.4.2`/`5.1.2`), więc CI na wersjach lockfile pozostaje wymagane.
- Pełny backend na Windows: **454 passed, 6 skipped, 7 failed, 10 errors**. Niepowodzenia dotyczą istniejących testów `icacls`/kodowania wyjścia w `test_license_issuer.py` oraz procesów/ścieżek Windows w testach deployment/Preview/integracji; testy wykresów nie korzystają z tych modułów. Wynik pełnego backendu jest niezaliczony i wymaga potwierdzenia w CI.
- [PR #96](https://github.com/igoroko2/Business-Studio/pull/96) został scalony do `main` po PR #95; jego 5/5 kontroli GitHub Actions/PostgreSQL przeszło. Nie wykonano ręcznego odbioru przeglądarkowego ani testu na fizycznym Raspberry Pi.

## 11.4e — wykres postępu

- Blueprint v1 pozwala wybrać rodzaj „Postęp” i ustawić wspólną, dodatnią wartość docelową (domyślnie 100). Inspector pokazuje tę właściwość tylko dla tego rodzaju wykresu i przyjmuje również wartości dziesiętne.
- Każda kategoria renderuje dostępny pasek postępu z wartością, celem i procentem. Wypełnienie zatrzymuje się na 100%, ale tekst nadal pokazuje przekroczenie celu. Format liczbowy i walutowy korzysta z istniejących ustawień wykresu.
- Wykres działa na tych samych grupach, agregatach, filtrach strony i danych workflow co pozostałe wykresy. Ujemne wartości pokazują objaśniający stan pusty; cel jest jedną stałą dla wszystkich kategorii, bez osobnego celu na rekord.
- Walidacja Blueprintu ogranicza cel do zakresu 0.000001–1 000 000 000 000. Testy pokrywają wartość dodatnią/zerową, renderowanie procentu, ograniczenie szerokości przy przekroczeniu celu, etykiety dostępności i ujemne dane.
- Weryfikacja lokalna: pełny Vitest **318 passed** w 41 plikach; testy Blueprintu **141 passed**; TypeScript czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, JSON katalogu i `git diff --check` zaliczone. Lokalne Vite/Vitest różnią się od lockfile, a GitHub CI jest wymagane dla nowego PR.
- Pełnego backendu nie uruchomiono ponownie w tym przyroście, który nie zmienia logiki backendu ani API. Wcześniejszy pełny test Windows w drzewie #96 miał **7 failures i 10 errors** niezwiązanych z renderowaniem (ACL/kodowanie wyjścia, procesy/ścieżki); weryfikacja Linux/PostgreSQL pozostaje autorytatywna.
- [PR #97](https://github.com/igoroko2/Business-Studio/pull/97) został scalony do `main` po PR #96; jego 5/5 kontroli GitHub Actions/PostgreSQL przeszło. Nie wykonano ręcznego odbioru w przeglądarce ani testu na Raspberry Pi.
- [PR #89](https://github.com/igoroko2/Business-Studio/pull/89) jest gotowy do przeglądu i ułożony na gałęzi PR #88. Wszystkie **5/5** kontroli GitHub Actions przeszły na najnowszym commicie `42a38a1` (backend, frontend, runtime-image, security-scan i PostgreSQL 16). Scalać PR po #88.
- Lokalne frontendowe zależności nie odpowiadają `package-lock.json` (lokalnie Vite 5.4.11/Vitest 2.1.8, lockfile Vite 8.4.2/Vitest 5.1.2), dlatego weryfikacją wersji lockfile będzie CI. Testy wizualne w przeglądarce i Raspberry Pi nie zostały wykonane.

## 11.4f — wykres słupkowy skumulowany

- Blueprint v1 pozwala wybrać wykres „Słupkowy skumulowany”, pole kategorii oraz odrębne pole serii. Inspector ogranicza agregację do liczby rekordów albo sumy; Builder wybiera zgodną wartość domyślną przy zmianie typu wykresu.
- Runtime grupuje dane jednym parametryzowanym zapytaniem SQL według obu pól. Zachowane są uprawnienia `READ`, zakres rekordów `own`, filtry analityczne, limit grup i timeout zapytania. Nie są pobierane rekordy źródłowe do przeglądarki.
- Builderowy podgląd używa przykładowych rekordów, a Builder i Runtime renderują ten sam wykres: segmenty kolorystyczne, legendę i tekstową listę dostępnych wartości dla technologii asystujących. Ujemne sumy pokazują wyjaśniający stan pusty.
- Walidacja odrzuca brak pola serii, powtórzenie pola kategorii, niedozwolone typy pól, nieobsługiwane agregacje i pola nieudostępnione przez wynik workflow.
- Weryfikacja lokalna: Vitest **320 passed** (41 plików); backendowe testy Blueprint i Runtime **224 passed**; Ruff, TypeScript czterech projektów, produkcyjne buildy Buildera i Runtime UI oraz `git diff --check` zaliczone. Worktree korzystał z lokalnych zależności Vite/Vitest (`5.4.11`/`2.1.8`), innych niż wersje lockfile; CI rozstrzyga wynik na zależnościach repozytorium.
- [PR #98](https://github.com/igoroko2/Business-Studio/pull/98) został scalony do `main`; implementacyjny commit `def113c` przeszedł GitHub Actions **5/5**, w tym PostgreSQL integration. Nie wykonano wizualnego odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

## 11.4g — wykres lejkowy

- Dodano wykres lejkowy do katalogu komponentów i współdzielonego renderera, więc ten sam Blueprint jest wyświetlany spójnie w Builderze oraz aplikacji Runtime.
- Grupy są sortowane malejąco według wartości agregatu przed ograniczeniem wyników po stronie Runtime; lokalny podgląd stosuje to samo sortowanie. Kategorie z równą wartością są porządkowane według klucza w kolejności `pl-PL` z numerycznym porównaniem liczb, zarówno w podglądzie Buildera, jak i po stronie Runtime UI (wyniki serwera są sortowane tym samym komparatorem).
- Wykres pokazuje wartość i udział względem największej grupy. Etykieta wyjaśnia, że jest to porównanie grup, a nie współczynnik konwersji. Wykres obsługuje agregacje `count` i `sum`; Inspector ukrywa pozostałe agregacje.
- Ujemne wartości sumy są jawnie odrzucane w widoku z objaśnieniem. Nie dodano semantyki etapów sprzedaży ani pozornej konwersji — nazwy grup i ich kolejność pochodzą z danych aplikacji.
- Dodano testy walidacji Blueprintu, biblioteki komponentów, Inspectora i renderowania kolejności/procentów oraz zachowania dla wartości ujemnych.
- Weryfikacja lokalna: `backend/tests/test_blueprint.py` **147 passed**; pełny Vitest **344 passed** w 44 plikach; TypeScript czterech projektów; produkcyjne buildy Buildera i Runtime UI; `ruff check` zmienionych plików backendu i `git diff --check` zaliczone. Vitest lokalny ma wersję 2.1.8, inną niż lockfile; GitHub Actions pozostają do sprawdzenia po utworzeniu PR.
- Nie wykonano odbioru w przeglądarce ani na fizycznym Raspberry Pi. Build Buildera zgłasza istniejące ostrzeżenie o bundlu JavaScript ponad 500 kB; build zakończył się powodzeniem.
- Gałąź `codex/stage-11-funnel-chart` została wypchnięta. Tworzenie PR przez integrację GitHub zwróciło 403, a lokalny GitHub CLI ma nieprawidłowy token; draft PR i CI pozostają do uruchomienia.

## 11.5b — drugie pole grupowania raportu

- Raport może grupować według pola głównego i opcjonalnego pola dodatkowego. Builder pokazuje drugi wybór dopiero po ustawieniu głównego pola i wyklucza powtórzenie tego samego pola.
- Builderowy podgląd i Runtime używają tych samych agregatów. Tabela, CSV, druk/PDF i XLSX wyświetlają etykiety obu wymiarów; XLSX zachowuje wartości grup jako bezpieczny tekst.
- Walidator Blueprint odrzuca zduplikowane wymiary. Runtime nadal wykonuje ograniczone zapytanie serwerowe z filtrowaniem, uprawnieniami `READ`/`own` i limitem 100 kombinacji; eksport XLSX używa tej samej autoryzacji i filtrów.
- Lokalna weryfikacja po zmianie: Vitest **322 passed** w 41 plikach; backendowe testy Blueprint/Runtime **224 passed**; TypeScript dla komponentów, renderera, Buildera i Runtime UI; produkcyjne buildy Buildera i Runtime UI; Ruff oraz `git diff --check` zaliczone. Lokalne testy korzystają z Vite/Vitest `5.4.11`/`2.1.8`, inne niż wersje lockfile; GitHub CI weryfikuje lockfile.
- Nie wykonano ręcznego odbioru interfejsu w przeglądarce ani testu na fizycznym Raspberry Pi. Etap 11 pozostaje w toku.

## 11.5c — sortowanie raportu grupowanego

- Blueprint v1 pozwala wybrać porządek według etykiety grupy albo wartości agregatu i kierunek rosnący lub malejący. Inspector pokazuje te ustawienia w sekcji danych raportu.
- Runtime wykonuje sortowanie w bazie przed zastosowaniem limitu kombinacji. Sortowanie po wartości używa wyniku agregacji; remisy mają deterministyczny porządek po wymiarach grup. Brakujące wartości agregacji trafiają na koniec przy sortowaniu po wartości.
- Typowany Analytics API ogranicza parametry do zamkniętych enumów (`group`/`value`, `asc`/`desc`). Ten sam kontrakt i kolejność obowiązują zapytanie raportu oraz eksport XLSX. Eksport CSV i druk/PDF korzystają z już posortowanych wierszy Runtime; podgląd Buildera stosuje odpowiadający im porządek do przykładowych danych.
- Sortowanie nie zmienia zakresu READ/`own`, filtrów ani limitu 100 grup; Blueprint odrzuca wartości spoza katalogu komponentu.
- Lokalna weryfikacja: backendowe testy `test_runtime.py` i `test_blueprint.py` **224 passed**; pełny Vitest **322 passed** (41 plików); TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, JSON katalogu i `git diff --check` zaliczone. Lokalny Vite/Vitest (`5.4.11`/`2.1.8`) różni się od lockfile (`8.4.2`/`5.1.2`), dlatego CI sprawdzi wersje lockfile i PostgreSQL.
- [PR #100](https://github.com/igoroko2/Business-Studio/pull/100) pozostaje otwarty i bazuje na gałęzi PR #99, scalonej do gałęzi #98. GitHub Actions oraz PostgreSQL integration dla aktualnego commita zakończyły się powodzeniem. Nie wykonano ręcznego odbioru UI w przeglądarce ani testu na fizycznym Raspberry Pi. Etap 11 pozostaje w toku.

## 11.5d — opcjonalne podsumowanie raportu

- Blueprint v1 dodaje opcję „Pokaż wiersz podsumowania” dla raportu; domyślnie pozostaje wyłączona, więc istniejące raporty zachowują dotychczasowy wygląd.
- Builder pokazuje wiersz „Ogółem” w tabeli i liczy go na wszystkich przefiltrowanych rekordach przykładowych. Runtime prosi o podsumowanie z API; SQL oblicza je osobnym skalarnym agregatem, stosując identyczne uprawnienia `READ`, zakres `own` i filtry. Podsumowanie pozostaje niezależne od limitu 100 grup widocznych w tabeli.
- `count`, `sum`, `avg`, `min` i `max` liczą podsumowanie na pełnym zbiorze rekordów. Średnia jest ważona liczbą rekordów, a nie liczona jako średnia wartości wierszy grup.
- Opcja obejmuje widok Runtime, CSV, druk/PDF oraz XLSX. Dwuwymiarowy raport pozostawia drugą komórkę wymiaru pustą; eksport zachowuje dokładną wartość dziesiętną.
- API włącza dodatkowe zapytanie tylko po jawnym `include_total=true`; oba zapytania wykonują się w tym samym połączeniu i zakresie czasu zapytania. Nie zmieniono istniejącego zakresu autoryzacji ani danych zwracanych domyślnie.
- Lokalna weryfikacja: backendowe `test_runtime.py` i `test_blueprint.py` **224 passed**; pełny Vitest **324 passed** (41 plików); TypeScript wszystkich czterech projektów; produkcyjne buildy Buildera i Runtime UI; Ruff, JSON katalogu i `git diff --check` zaliczone. Test średniej porównuje wartość dziesiętną, ponieważ PostgreSQL zachowuje skalę `NUMERIC` w tekstowej serializacji, a SQLite nie; obie bazy zwracają tę samą wartość. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od wersji lockfile (`8.4.2`/`5.1.2`); wersje lockfile sprawdziło GitHub CI. Nie wykonano ręcznego odbioru UI ani testu na fizycznym Raspberry Pi.
- [PR #101](https://github.com/igoroko2/Business-Studio/pull/101) bazuje na PR #100 i jest gotowy do przeglądu. GitHub CI i PostgreSQL integration przeszły dla commita `1159220`. Etap 11 pozostaje w toku.

## 11.6e — dzienne harmonogramy i historia wyników raportu

- Runtime może utworzyć dzienny harmonogram dla istniejącego komponentu `report`, podając jego stronę, godzinę lokalną i strefę IANA. Przy tworzeniu backend wykonuje raport testowo, więc nie zapisze harmonogramu dla raportu z niepoprawnym zapytaniem lub bez dostępu READ.
- Harmonogram zapamiętuje twórcę (rola i `user_id`) oraz konfigurację zapytania. Wykonanie korzysta z raportu z bieżącego Blueprintu, ale zatrzymuje się ze statusem `failed`, gdy konfiguracja raportu zmieniła się od utworzenia harmonogramu; wtedy należy utworzyć harmonogram ponownie. Zmiana innych części Blueprintu nie przerywa harmonogramu.
- Worker korzysta z pętli Runtime, istniejących algorytmów dziennych harmonogramów i licencji/aktywacji Runtime. Kolejka uruchomień ma unikalność pary harmonogram–czas, leasing, odzyskiwanie wygasłego lease, maksymalnie 5 prób dla błędów bazy danych i wykładniczy odstęp ponowień do 30 minut. Błędy konfiguracji i autoryzacji kończą dane uruchomienie bez retry.
- Każdy worker ponownie egzekwuje aktualne `READ`, zakres `own`, tożsamość twórcy i dostęp do strony. Zakres `own` wymaga stabilnego `user_id`; nie jest zamieniany na dostęp `all`. Administrator może przeglądać wszystkie harmonogramy, a inny użytkownik wyłącznie harmonogramy utworzone na jego własnej roli i identyfikatorze.
- Harmonogram odrzuca raport zależny od globalnego filtra strony, ponieważ Runtime nie przechowuje wartości filtra dla przyszłych wykonań; nie uruchamia takiego raportu bez ograniczeń.
- Wynik obejmuje najwyżej 100 grup i 1 MiB JSON. Historia jest przechowywana w bazie Runtime do 90 dni; Runtime przyjmuje najwyżej 100 aktywnych harmonogramów. Dla harmonogramu wyłączonego oczekujące uruchomienie kończy się błędem bez wygenerowania migawki.
- API: `POST/GET /api/runtime/reports/schedules`, `GET /api/runtime/reports/schedules/{id}/runs`, `DELETE /api/runtime/reports/schedules/{id}`. Wyłączenie zachowuje historię. API i tabele są przygotowane do obsługi przez interfejs w kolejnym przyroście; ten PR nie dodaje ekranu Buildera ani eksportu zaplanowanego pliku.
- Wynik zapisuje się jako migawka w historii Runtime. Nie jest wysyłany e-mailem: konektor Stage 10 działa wyłącznie jako podgląd i nie wysyła wiadomości. Wysyłka/udostępnianie gotowych raportów pozostają otwarte.
- Lokalna weryfikacja: `backend/tests/test_runtime.py` **85 passed**, Ruff dla zmienionych plików oraz `git diff --check` zaliczone. Testy obejmują historię z izolacją `own`, brak dostępu READ, brak stabilnego `user_id`, idempotentne zakolejkowanie oraz odmowę wykonania po zmianie definicji raportu. GitHub Actions CI i PostgreSQL integration dla PR #102 przeszły po poprawce użycia `RETURNING id` przy zakolejkowaniu. Nie wykonano testu wizualnego, mailowego ani na fizycznym Raspberry Pi.
- PR #102 jest ułożony na [PR #101](https://github.com/igoroko2/Business-Studio/pull/101); do `main` nie scalono żadnej z tych zmian. Etap 11 pozostaje w toku.

## 11.6f — Runtime UI harmonogramów i historii raportów

- Wspólny Renderer pokazuje panel harmonogramu tylko w Runtime i tylko wtedy, gdy Runtime dostarcza komplet chronionych operacji API. Builder i jego Canvas nie udostępniają niedziałających kontrolek harmonogramu.
- Panel filtruje listę do bieżącej strony i raportu, pozwala ustawić porę dnia oraz strefę IANA, pokazuje następne wykonanie i historię statusów. Wyłączenie harmonogramu zachowuje historię; błędy API są pokazywane bez utraty dotychczasowych wpisów.
- Raport powiązany z globalnym filtrem strony może pokazywać istniejącą historię, ale nie pozwala dodać harmonogramu, bo Runtime nie ma zapisanej wartości filtra dla przyszłych wykonań.
- Runtime UI przekazuje bieżące nagłówki sesji/Preview do endpointów, sprawdza kształt odpowiedzi i koduje identyfikator harmonogramu w URL. Ostateczna autoryzacja nadal pozostaje po stronie Runtime API.
- Lokalna weryfikacja: Vitest **330 passed** (42 pliki), TypeScript wszystkich czterech projektów, produkcyjne buildy Buildera i Runtime UI oraz `git diff --check` zaliczone. Testy użyły dostępnych lokalnych zależności Vite/Vitest (`5.4.11`/`2.1.8`), innych niż wersje lockfile (`8.4.2`/`5.1.2`); CI na lockfile jest wymagane. Nie wykonano testu wizualnego w przeglądarce ani na fizycznym Raspberry Pi.
- Ten przyrost nie dodaje dostarczania raportów e-mailem ani pobierania migawki jako PDF/XLSX. Wysyłka e-mail nadal wymaga rzeczywistego mechanizmu wysyłania, a nie obecnego konektora testowego.
- [PR #103](https://github.com/igoroko2/Business-Studio/pull/103) dodaje ten przyrost i bazuje na #102. Do `main` nie scalono zmian #101–#103; użytkownik scala je ręcznie po kolei.

## 11.6g — podgląd migawki harmonogramu i eksport CSV

- Historia zakończonych wykonań pokazuje zapisaną migawkę jako tabelę z etykietami wymiaru, serii i agregatu, wartościami grup oraz opcjonalnym wierszem „Ogółem”. Nie wykonuje ponownie raportu i nie pobiera aktualnych rekordów klienta.
- Backend zapisuje etykiety definicji w każdej migawce podczas jej tworzenia. Starsze migawki bez etykiet pozostają czytelne z ogólnymi nazwami kolumn.
- Runtime sprawdza strukturę migawki przed jej wyświetleniem i eksportem, respektuje limit 100 grup oraz jawnie sygnalizuje migawkę uszkodzoną lub ograniczoną do pierwszych 100 grup.
- Eksport korzysta z istniejącego generatora CSV: zachowuje precyzję dziesiętną, poprawne cytowanie i ochronę tekstu przed formułami arkusza. Dane są dokładnie tymi, które zapisano w danym wykonaniu.
- Zmiana dotyczy widoku Runtime; nie dodaje dostarczania e-mail ani nie tworzy sztucznego mechanizmu wysyłki. PDF/XLSX i rzeczywiste, bezpieczne dostarczanie zaplanowanych raportów pozostają otwarte.
- Weryfikacja lokalna: `backend/tests/test_runtime.py` **85 passed**; pełny Vitest **334 passed** w 43 plikach; TypeScript wszystkich czterech projektów zaliczony. Produkcyjne buildy Buildera i Runtime UI, Ruff i `git diff --check` zaliczone. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od wersji w lockfile (`8.4.2`/`5.1.2`); CI sprawdzi wersje lockfile i PostgreSQL. Nie wykonano odbioru w przeglądarce ani na fizycznym Raspberry Pi.
- Pierwsze CI zgłosiło pustą listę w teście API bezpośrednio po utworzeniu harmonogramu. Test korzysta ze współdzielonej pamięciowej SQLite `StaticPool`, a aplikacja równolegle uruchamia poller; w teście API poller jest teraz usypiany, natomiast ręczne `enqueue_due`/`run_next` nadal sprawdzają wykonanie i migawkę. Pełny plik Runtime przechodzi lokalnie ponownie: **85 passed**; naprawiony head wymaga ponownego GitHub CI.
- [PR #104](https://github.com/igoroko2/Business-Studio/pull/104) jest ułożony na #103. Po poprawce testu backendu GitHub Actions przeszło **5/5**; PR jest gotowy do przeglądu i oczekuje na ręczne scalanie. Etap 11 pozostaje w toku.

## 11.6h — eksport XLSX zapisanej migawki

- Runtime dodaje chroniony endpoint eksportu jednego wykonania harmonogramu. Najpierw sprawdza właściciela/rolę harmonogramu oraz aktualny dostęp READ do strony i encji; `own` nadal wymaga stabilnego `user_id`. Id wykonania jest wiązane z konkretnym harmonogramem, a status inny niż `completed` nie pozwala na eksport.
- Eksport odczytuje wyłącznie wynik zapisany w historii. Nie wykonuje ponownie zapytania raportu ani nie pobiera bieżących rekordów; zmiany danych po wygenerowaniu nie zmieniają pobranego pliku. Błędny JSON lub nieprawidłowy kształt migawki kończy się kontrolowanym `409`.
- XLSX zawiera tytuł, czas wygenerowania, etykiety wymiaru/serii/agregatu, grupy i opcjonalne „Ogółem”. Wartości dziesiętne pozostają tekstem, aby zachować skalę i precyzję; długie całkowite agregaty również nie są zaokrąglane przez Excel. Etykiety i tekst grup są zapisywane jako komórki tekstowe, a nie formuły.
- Runtime UI dodaje przycisk „Pobierz migawkę XLSX” obok istniejącego CSV; żądanie używa bieżących nagłówków sesji/Preview, a błędy są pokazywane w panelu.
- Lokalna weryfikacja: `backend/tests/test_runtime.py` **85 passed**, pełny Vitest **336 passed** (43 pliki), TypeScript wszystkich czterech projektów, produkcyjne buildy Buildera i Runtime UI, Ruff całego backendu oraz `git diff --check` zaliczone. Lokalny Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od lockfile (`8.4.2`/`5.1.2`). GitHub Actions wraz z PostgreSQL integration przeszły **5/5** na commicie `528ae6e`. Testy obejmują `own`, brak dostępu do cudzego harmonogramu, brak bieżących danych po migawce, dokładną wartość dziesiętną, ochronę tekstu formułopodobnego i błędne migawki.
- Nie wykonano ręcznego odbioru UI w przeglądarce ani testu na fizycznym Raspberry Pi. Nie dodano wysyłki e-mail ani eksportu PDF.
- PR #105 bazuje na PR #104; użytkownik scala stos ręcznie po kolei. Etap 11 pozostaje w toku.

## 11.6i — drukowanie zapisanej migawki raportu

- Historia harmonogramu udostępnia „Drukuj / Zapisz jako PDF” dla ukończonej, poprawnej migawki. Widok powstaje z tego samego zatwierdzonego snapshotu co tabela/CSV; nie odpytuje ponownie danych ani endpointu raportu.
- Wydruk zawiera tytuł, czas wygenerowania, etykiety, zapisane grupy i opcjonalne „Ogółem”. Nie zmienia danych i nie wysyła ich do zewnętrznej usługi; drukowanie lub zapis PDF wykonuje lokalny dialog przeglądarki.
- Wartości i etykiety nadal przechodzą walidację snapshotu i escaping HTML istniejącego generatora widoku wydruku. Nieprawidłowa lub zbyt duża migawka nie udostępnia akcji wydruku.
- Eksport XLSX pozostaje osobnym endpointem, który ponownie sprawdza aktualny dostęp READ/`own`; ta zmiana nie omija istniejących kontroli API, a przycisk wydruku używa tylko danych już pokazanych w historii przez Runtime.
- Weryfikacja lokalna: pełny Vitest **337 passed** w 43 plikach; testy ukierunkowane snapshotu/wydruku **54 passed**; TypeScript wszystkich czterech projektów; produkcyjny build Runtime UI i `git diff --check` zaliczone. Backend nie zmienił się, więc jego testów nie uruchamiano. Lokalny Vite/Vitest (`5.4.11`/`2.1.8`) różni się od lockfile (`8.4.2`/`5.1.2`); CI na lockfile jest wymagane.
- Nie wykonano ręcznego odbioru przeglądarkowego ani testu na fizycznym Raspberry Pi.
- PR #106 został scalony do gałęzi PR #105. PR #104–#106 oraz wcześniejsze PR-y #99–#103 zostały następnie scalone do kolejnych gałęzi stosu. Te merge commity nie znalazły się automatycznie w `main`, które pozostaje na PR #98.

## Promocja stosu raportowego do main

- PR #107 promował skumulowane zmiany PR #99–#106 z gałęzi `codex/stage-11-report-xlsx-snapshot` do `main`: raporty, filtry, sortowanie, sumy, harmonogramy, historia, CSV/XLSX i druk zapisanych migawek. Został scalony do `main`.
- PR #107 ponownie uruchomił kontrole na skumulowanym zestawie: backend, PostgreSQL 16, frontend, obraz Runtime i security scan przeszły **5/5**. PR #108 z filtrem enum również został scalony po zielonym CI **5/5**.
- Etap 11 pozostaje w toku.

## 11.6j — zachowanie filtra enum w harmonogramie raportu

- Przy tworzeniu harmonogramu Runtime zapisuje wybraną wartość powiązanego globalnego filtra enum; opcja „Wszystkie” zapisuje brak wartości. Runtime pokazuje zapisaną wartość w istniejącym panelu historii harmonogramów.
- Wartość jest sprawdzana względem aktualnych opcji enum przy tworzeniu i ponownie przed każdym wykonaniem. Nieprawidłowa lub usunięta opcja kończy wykonanie bez migawki. Definicja filtra (identyfikator, encja, pole i opcje) jest przypięta do konfiguracji harmonogramu; jej zmiana wymaga utworzenia harmonogramu ponownie.
- Migawka nadal jest generowana przez bieżący mechanizm zapytań Runtime, z aktualnym dostępem READ i zakresem `own`; wybranie filtra nie rozszerza dostępu do danych. Względne okresy dat dla harmonogramów opisuje podetap 11.6k.
- Test integracyjny sprawdza niedozwoloną wartość, zapis harmonogramu, zapamiętanie definicji filtra, wykonanie migawki dla wybranego statusu oraz zachowanie zakresu `own`.
- Weryfikacja lokalna: backend `pytest backend/tests` **477 passed, 6 skipped**, pełny Vitest **337 passed** w 43 plikach, TypeScript czterech projektów, produkcyjny build Runtime UI, `ruff check backend` i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`; test PostgreSQL CI pozostaje wymagany. Lokalny Vite/Vitest (`5.4.11`/`2.1.8`) różni się od lockfile (`8.4.2`/`5.1.2`). Nie wykonano odbioru w przeglądarce ani na fizycznym Raspberry Pi.
- PR #108 zawiera tę funkcję i został scalony do `main` po przejściu GitHub Actions **5/5**. Etap 11 pozostaje w toku.

## 11.6k — względne okresy dat w harmonogramach raportów

- Raport z globalnym filtrem dat można zaplanować z jednym z ograniczonych okresów: dzisiaj, wczoraj, ostatnie 7 lub 30 dni (włącznie z dniem wykonania), bieżący miesiąc do dnia wykonania albo poprzedni miesiąc.
- Zakres jest wyliczany z pierwotnego `scheduled_for` w strefie IANA harmonogramu. Ponowienie tej samej migawki nie przesuwa zakresu; zmiana DST ani strefy procesu Runtime nie zmienia lokalnego dnia harmonogramu.
- Harmonogram przypina wybrane pole daty i okres. Zmiana konfiguracji raportu powoduje bezpieczne niepowodzenie wykonania i wymaga utworzenia harmonogramu ponownie.
- Wykonanie korzysta z istniejących zapytań analitycznych i zachowuje uprawnienia READ, zakres `own`, filtry raportu i globalny filtr enum. Niedozwolone/niezgodne pole, okres lub nadmiar filtrów kończy się walidacją bez zapisania migawki.
- Runtime UI jawnie pokazuje wybór okresu i informuje, że ręczny zakres dat z widoku raportu nie jest zapisywany. Obowiązuje wybór relatywny dla każdego wykonania.
- Dodano testy granic miesiąca i lokalnej daty strefy oraz test integracyjny wykonania zakresu, który sprawdza pin konfiguracji, odrzucenie rekordu spoza okresu i zakres `own`.
- Weryfikacja lokalna: backend **479 passed, 6 skipped**, Vitest **337 passed** w 43 plikach, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff i `git diff --check` zaliczone. Sześć pominiętych testów wymaga PostgreSQL przez `TEST_DATABASE_URL`; job PostgreSQL w GitHub Actions pozostaje wymagany. Lokalne Vite/Vitest (`5.4.11`/`2.1.8`) różnią się od wersji w lockfile (`8.4.2`/`5.1.2`). Nie wykonano odbioru w przeglądarce ani na fizycznym Raspberry Pi.
- [PR #109](https://github.com/igoroko2/Business-Studio/pull/109) dla tego podetapu przeszedł wszystkie **5/5** kontroli GitHub Actions na końcowym commicie `463a7f6` (backend, PostgreSQL 16, frontend, runtime-image i security-scan), a następnie został scalony do `main` (`d33b309`).
- Rzeczywista wysyłka e-mail pozostaje niewdrożona; wymaga osobnego bezpiecznego konektora SMTP i nie jest częścią tego przyrostu.

## 11.7a — limit czasu zapytań analitycznych SQLite

- Agregacje, porównania okresów oraz eksport grupowanego XLSX w SQLite są przerywane po 5 sekundach przez mechanizm `sqlite3` progress handler; PostgreSQL zachowuje istniejący `statement_timeout` 5 s.
- Przerwane zapytanie analityczne daje kontrolowaną odpowiedź HTTP 504, a handler SQLite jest zawsze zdejmowany w `finally`, także po błędzie. Inne rodzaje błędów bazy pozostają niezmienione.
- Test integracyjny wymusza timeout na trzech endpointach, sprawdza odpowiedź 504 i potwierdza, że kolejne zapytanie na połączeniu SQLite działa poprawnie.
- Lokalna weryfikacja ukierunkowana: `backend/tests/test_runtime.py backend/tests/test_analytics.py` — **98 passed**; Ruff dla zmienionych plików i `git diff --check` zaliczone. Pełny backend na Windows: **463 passed, 6 skipped, 7 failed, 10 errors**; problemy dotyczyły istniejących testów `icacls`/kodowania wyjścia i procesów/ścieżek, poza zmienionym kodem analitycznym. CI Linux/PostgreSQL pozostaje wymagane. Nie wykonano testów frontendowych ani na fizycznym Raspberry Pi.
- [PR #110](https://github.com/igoroko2/Business-Studio/pull/110) dla tego przyrostu przeszedł GitHub Actions **5/5**: backend, PostgreSQL 16, frontend, runtime-image i security-scan. Etap 11 nadal nie spełnia pełnych kryteriów akceptacji.

## 11.7b — filtrowane odczyty w workflow

- Krok `query_records` obsługuje maksymalnie 12 filtrów AND: równość, zawieranie tekstu oraz porównania liczb i dat. Wartości mogą pochodzić ze stałej albo bezpiecznej referencji do danych workflow; Blueprint nie dopuszcza SQL ani wyrażeń wykonywalnych.
- Walidator sprawdza istnienie pól, typy operatorów i referencje do parametrów/rekordu wyzwalającego. Runtime używa wspólnego `RecordStore.query`, ponownie egzekwując READ i zakres `own` oraz parametryzowane warunki SQL.
- Filtrowane zapytanie ma limit 100 (lub mniejszy limit kroku). Jeśli liczba dopasowań przekracza limit, cały krok zgłasza błąd przed następnymi krokami, aby dalsze operacje biznesowe nie przetworzyły jedynie części wyników. Niefiltrowane Blueprinty zachowują dotychczasowe ograniczone odczyty i zachowanie wyników obciętych.
- Builder pokazuje wybór pola, zgodny typowo operator, wartość lub referencję oraz dodawanie/usuwanie filtrów. Zmiana encji czyści stare filtry, a UI ogranicza ich liczbę do 12.
- Weryfikacja lokalna: testy workflow w `test_runtime.py` i `test_blueprint.py` **64 passed**; test `WorkflowPanel` **13 passed**; TypeScript Buildera wraz ze źródłem Renderera, pełny Ruff backendu i `git diff --check` zaliczone. Lokalny Vitest **2.1.8** różni się od wersji w lockfile; CI weryfikuje pełny frontend na zależnościach repozytorium i PostgreSQL 16.
- Podetap dodaje możliwość budowania ograniczonych zapytań do workflow, lecz nie zapewnia samodzielnie dostarczania alertów e-mail/SMS; wysyłka wymaga skonfigurowanej integracji i pozostaje oddzielną funkcją.
- PR #111 został scalony do gałęzi bazowej PR #110, a następnie PR #112 został scalony do gałęzi źródłowej PR #111. Oba miały GitHub Actions **5/5**, ale ich zmiany nie trafiły automatycznie do `main`, bo PR #110 został już zamknięty. PR #113 promuje filtrowane odczyty workflow i indeksy do `main`; jest gotowy do przeglądu z CI **5/5**. PR #114 dodaje benchmark na bazie #113; jest gotowy do przeglądu z CI **5/5**. Nie wykonano odbioru przeglądarkowego ani testu na Raspberry Pi.

## 11.7c — opcjonalne indeksy analityczne (PR #112)

- Pole encji ma opcjonalną właściwość `indexed`. W Builderze można włączyć zwykły indeks dla filtrów i raportów na polach tekstowych do 500 znaków, liczbowych, Tak/Nie, dat, e-maili, telefonów i krótkich list wyboru. Długie teksty, tagi i relacje są wyłączone; relacje, `created_by` i wartości unikalne dostają indeks automatycznie.
- Indeks ma koszt miejsca oraz zapisów, dlatego nie jest zakładany domyślnie. SQLAlchemy tworzy go dla nowych tabel albo addytywnie dla istniejących tabel; wielokrotne uruchomienie migracji jest idempotentne i zachowuje rekordy.
- Migracje Runtime nie usuwają indeksów automatycznie. Odznaczenie pola usuwa zamiar z Blueprintu, ale nie usuwa indeksu z już wdrożonej bazy; usunięcie wymaga osobnej, jawnej migracji. Inspector ostrzega o tym przy ustawieniu pola.
- Walidator odrzuca indeksowanie typów nieobsługiwanych oraz tekstów dłuższych niż 500 znaków. Ograniczenie rozmiaru chroni indeksy PostgreSQL przed wartościami tekstowymi, których pojedynczy wpis mógłby przekroczyć maksymalny rozmiar elementu indeksu.
- Dodano testy walidacji Blueprintu, tworzenia i idempotencji indeksu w SQLite, dodania indeksu do istniejącej tabeli PostgreSQL w CI oraz kontrolę Inspector UI.
- Weryfikacja lokalna: `test_runtime.py` + `test_blueprint.py` **239 passed**; pełny Vitest **338 passed**; TypeScript Renderera, komponentów i Buildera, Ruff całego backendu oraz `git diff --check` zaliczone. TypeScript użył tymczasowego aliasu do źródeł worktree, bo główny checkout ma oddzielne symlinki workspace. Pełny backend na Windows zakończył się **471 passed, 7 skipped, 7 failed, 10 errors** w istniejących testach ACL/kodowania wyjścia i procesów/ścieżek. Test PostgreSQL lokalnie nie był uruchomiony; job PostgreSQL 16 w CI pozostaje wymagany. Lokalne Vitest 2.1.8 różni się od lockfile. Nie wykonano przeglądarkowego odbioru UI ani testu na Raspberry Pi.
- PR #111 został scalony do swojej bazy PR #110, a PR #112 do gałęzi #111; kontrole obu przeszły **5/5**. Te scalenia nie wprowadziły zmian PR #111/#112 do `main`. Bieżący PR promuje oba przyrosty do `main`. Etap 11.7 pozostaje nieukończony: nadal potrzeba syntetycznego benchmarku i weryfikacji alertów end-to-end.

## 11.7d — powtarzalny benchmark indeksu analitycznego (PR #114)

- `backend/scripts/analytics_benchmark.py` tworzy tymczasową bazę SQLite wyłącznie z deterministycznymi, syntetycznymi rekordami sprzedaży. Kopiuje plik bazy, dodaje do drugiej kopii indeks daty przez rzeczywisty `apply_schema`, a następnie uruchamia tę samą filtrowaną agregację `sum(amount) GROUP BY status` przez `RecordStore`.
- Raport JSON podaje liczbę rekordów, filtr, medianę czasu po rozgrzewce, wynikowy zbiór grup, porównanie rezultatów i plan `EXPLAIN QUERY PLAN` dla obu wariantów. Pomiar naprzemiennie uruchamia warianty; limity CLI to 100–100 000 rekordów i 1–20 iteracji. Domyślne wartości to 20 000 rekordów i 5 iteracji.
- Uruchomienie lokalne: `cd backend` oraz `python -m scripts.analytics_benchmark`; opcjonalnie `--records 50000 --iterations 7`. Skrypt nie przyjmuje URL-a bazy. Oba pliki powstają w katalogu tymczasowym i są usuwane po zakończeniu.
- Test automatyczny potwierdza identyczność wyników i to, że plan zapytania indeksowanego używa indeksu `posted_on`; nie ustanawia sprzętowego progu szybkości.
- Weryfikacja lokalna: `test_analytics_benchmark.py`, `test_analytics.py` i `test_runtime.py` — **108 passed**; `ruff check backend` oraz `git diff --check` zaliczone. Uruchomienie domyślne na SQLite 3.53.4 (20 000 wierszy, 5 iteracji) dało medianę **4,357 ms bez indeksu** i **3,320 ms z indeksem**, identyczne grupy oraz plan `SCAN sales` vs `SEARCH sales USING INDEX ... (posted_on>?)`.
- To porównanie diagnostyczne SQLite, a nie test obciążeniowy PostgreSQL, pomiar produkcyjny ani potwierdzenie wydajności Raspberry Pi. Mediany zależą od sprzętu, wersji SQLite i systemu plików. Nie wolno podłączać do skryptu danych klientów ani baz wdrożeniowych.
- Nie uruchomiono pełnego backendu ani lokalnego testu PostgreSQL. GitHub CI i PostgreSQL job dla PR #114 pozostają wymagane. Po scaleniu PR #113 należy zmienić bazę #114 na `main`. Test alertu end-to-end jest opisany w kolejnym podetapie PR #115.

## 11.7e — syntetyczny alert od harmonogramu do testowego sinka e-mail (PR #115)

- Test uruchamia due schedule, pobiera z trwałej kolejki zadanie workflow, filtruje syntetyczne oferty przez `query_records`, a następnie wykonuje akcję tylko dla pasujących rekordów w `for_each`.
- Akcja e-mail jest dostarczona przez istniejący `business-studio.email-preview` i sprawdzony testowy alias połączenia. Sink nie łączy się z SMTP, nie wysyła wiadomości i nie zapisuje treści. Test potwierdza, że powiadomienie dotyczy wyłącznie oferty spełniającej filtr, a treść nie trafia do wyniku ani logu workflow.
- Weryfikacja lokalna: `test_email_integrations.py` **10 passed** oraz powiązane testy Runtime i Blueprint — łącznie **249 passed**; pełny Ruff backendu i `git diff --check` zaliczone.
- To potwierdza konfigurację, harmonogram, kolejkę, filtrowane odczyty i izolowany test akcji. Nie potwierdza dostawy e-mail w środowisku klienta ani obsługi SMS; produkcyjny transport i bezpieczne poświadczenia nadal wymagają właściwej integracji oraz testowego środowiska dostawcy.
- PR #113 oraz PR #114 mają CI **5/5** i są gotowe do przeglądu; #114 bazuje na gałęzi #113. PR #115 jest otwarty na bazie #114, a wszystkie kontrole CI **5/5** przeszły. Po scaleniu każdej poprzedniej gałęzi trzeba ustawić bazę kolejnego PR na `main`, zanim zostanie on scalony, aby uniknąć utraty zmian ze stosu.

## 11.7f — globalne filtry dashboardu i raportu po relacji

- Globalny filtr strony może wskazywać pole relacji do innej encji. Inspector Buildera pokazuje zgodne filtry relacji, a Runtime używa istniejącego, stronicowanego selektora relacji z nazwą rekordu docelowego.
- Wybór relacji jest serializowany jako kanoniczne dodatnie ID rekordu. Każdy połączony KPI, wykres, tabela lub raport otrzymuje zwykły filtr analityczny `equals`; SQL nadal buduje i parametryzuje backend.
- Tworząc harmonogram raportu i wykonując zaplanowaną migawkę, Runtime sprawdza uprawnienie READ do encji docelowej oraz dostęp do konkretnego rekordu z uwzględnieniem zakresu `own`. Rekord nieistniejący lub poza zakresem zwraca ten sam błąd walidacji; brak uprawnienia daje odmowę dostępu. Wybrany identyfikator i konfiguracja relacji są przypięte do harmonogramu.
- Format przypiętej konfiguracji istniejących filtrów enum pozostał bez zmian; starsze harmonogramy zachowują zgodność po aktualizacji Runtime.
- Testy sprawdzają akceptację relacyjnego powiązania Blueprintu, selektor z nazwami rekordów, filtrowanie syntetycznych wierszy oraz harmonogram: poprawny wybór, błędne/niekanoniczne ID, rekord niedostępny w zakresie `own`, brak READ do encji docelowej i wykonanie migawki.
- Weryfikacja lokalna: `test_blueprint.py` + `test_runtime.py` **240 passed**; pełny Vitest **341 passed** w 44 plikach z tymczasową konfiguracją aliasującą oba pakiety workspace do źródeł worktree; TypeScript wszystkich czterech projektów z tymi samymi aliasami; pełny Ruff backendu i `git diff --check` zaliczone. Pełny backend: **479 passed, 7 skipped, 7 failed, 10 errors**. Niepowodzenia dotyczą lokalnego Windows/Sandbox (`icacls` bez przechwyconego stdout, dekodowanie wyjścia procesów Windows oraz ograniczenia ścieżek/porządkowania Preview); oba zmienione moduły backendu przechodzą w zestawie **240 testów**. Lokalny Vitest **2.1.8** odbiega od lockfile; CI na wersjach z lockfile pozostaje wymagane. Nie wykonano odbioru przeglądarkowego ani testu na fizycznym Raspberry Pi.
- Nie potwierdzono wysyłki do zewnętrznych usług ani eksportowania raportów do produkcji. Funkcja pracuje wyłącznie na kontrolowanych odczytach Runtime.
- PR #116: [feat(analytics): support global relation filters](https://github.com/igoroko2/Business-Studio/pull/116) został scalony do `main`; na commicie funkcjonalnym przeszło **5/5** kontroli GitHub Actions.

## 11.6l — nagłówek, stopka i numeracja stron w wydruku raportu

- Widok „Drukuj / Zapisz jako PDF” raportu grupowanego i zapisanej migawki ma nagłówek z tekstem logo motywu (`theme.logo_text`) i nazwą aplikacji (`meta.name`), czas wydruku („Wydrukowano: …”, czas lokalny przeglądarki) oraz stopkę na każdej stronie: marka · tytuł raportu i „Strona X z Y”. Bez kontekstu (dotychczasowe wywołania) widok wygląda jak wcześniej, z numeracją stron.
- Stopka i numeracja używają ramek marginesu `@page` przetwarzanych przez silnik druku przeglądarki. Chromium/Chrome je obsługuje; przeglądarki bez tego wsparcia pominą stopkę, a reszta wydruku pozostaje bez zmian.
- Tekst w stopce jest kodowany jako ciąg CSS: każdy znak spoza `[A-Za-z0-9 ]` zamieniany jest na escape szesnastkowy, więc tytuł ani nazwa nie mogą zamknąć ciągu, reguły ani elementu `<style>`. Nagłówek nadal przechodzi przez escaping HTML. Widok nie zawiera skryptów ani zewnętrznych zasobów.
- Poprawka: wiersz „Ogółem” był powtarzany na każdej drukowanej stronie (Chrome powtarza `<tfoot>`), co wyglądało jak suma częściowa strony. Teraz drukuje się raz, po ostatniej grupie; nagłówki kolumn nadal powtarzają się na każdej stronie.
- Logo graficzne nie jest obsługiwane, bo Blueprint ma tylko `logo_text`; to osobna decyzja (przechowywanie pliku, rozmiar, bezpieczeństwo).
- Weryfikacja lokalna: 3 nowe testy `report-export.test.ts`; wydruk 100 syntetycznych grup wyrenderowany do PDF w bezgłowym Chrome (`page.pdf`, `preferCSSPageSize`) i odczytany `pdftotext`: 5 stron, stopka „ACME · Sprzedaż wg klienta” i „Strona 1 z 5” … „Strona 5 z 5”, „Ogółem” tylko na stronie 5, nagłówki kolumn na każdej stronie. Skrypt tej kontroli nie jest częścią repozytorium (wymaga `pdftotext`). Nie wykonano ręcznego odbioru ani druku fizycznego.

## 11.6m — wykres kombinowany (słupki + linia)

- Nowy rodzaj wykresu `combo`: słupki pokazują metrykę główną (`aggregate`/`value_field`), linia drugą metrykę (`line_aggregate`/`line_value_field`) nad tymi samymi grupami `group_by`. Słupki mają oś lewą, linia oś prawą, bo metryki zwykle mają różną skalę (np. suma wartości i liczba rekordów). Legenda opisuje osie, a lista dla czytników ekranu podaje obie wartości dla każdej grupy.
- Bez nowego API: Runtime wykonuje dwa istniejące zapytania agregujące (te same filtry globalne, okres, uprawnienia `READ`/`own` i limity). Grupa obecna tylko w jednej metryce jest pokazana z „—” dla brakującej wartości.
- Walidator Blueprint: metryka linii tylko dla `combo`; agregat inny niż `count` wymaga liczbowego pola linii; `count` nie przyjmuje pola; `combo` odrzuca `series_field` i źródło `workflow_output`.
- Inspector: rodzaj „Kombinowany (słupki + linia)”, pola „Agregacja linii” i „Pole wartości linii” pokazywane tylko dla tego rodzaju; zmiana rodzaju lub przełączenie na wynik workflow czyści właściwości linii.
- Weryfikacja lokalna: testy `test_blueprint.py` (walidacja), `render.test.tsx` (znaczniki SVG, osie, lista dostępna, scalanie grup) i `registry.test.ts`. Nie wykonano ręcznego odbioru wizualnego w przeglądarce.

## 11.5e — przedział miesiąc/kwartał/rok w raporcie grupowanym (PR #200)

- Raport grupowany ma właściwość `group_interval`: `day` (domyślnie), `month`, `quarter` albo `year`. Walidacja Blueprintu dopuszcza przedział inny niż `day` tylko wtedy, gdy pole grupowania jest polem typu data tej encji.
- Grupowanie odbywa się po stronie serwera. Klucze grup są sortowalnym tekstem: `2026-03` (miesiąc), `2026-Q1` (kwartał), `2026` (rok).
- Tabela w Runtime i widok wydruku pokazują polskie etykiety (np. „sty 2026”, „I kw. 2026”), a nagłówek kolumny ma dopisek, np. „Data (kwartał)”. CSV i XLSX zachowują surowe, sortowalne klucze.
- Harmonogram przypina `group_interval` w konfiguracji raportu (gdy nie jest `day`), a migawka zachowuje przedział i etykietę kolumny.
- Testy: backend (walidacja pola daty, migawka z przedziałem), Vitest (renderer i Inspector), E2E `report-date-interval.spec.ts` (miesiące w tabeli, CSV, XLSX i wydruk) oraz `report-sort-series-snapshot.spec.ts` z PR #209 (kwartały z drugim grupowaniem, sortowanie po wartości, CSV i migawka z prawdziwego schedulera).
- Ograniczenia: brak ręcznego odbioru i pomiaru na Raspberry Pi.

## 11.4h — globalny filtr Tak/Nie (PR #201)

- Filtr globalny strony (`global_select_filter`) może wskazywać pole typu Tak/Nie (`boolean`), obok enum i relacji. Builder pokazuje je jako „<etykieta> · <pole> (Tak/Nie)”, a Runtime jako listę „Tak”/„Nie”.
- Kontrakt: wartości filtra to wyłącznie `true` i `false`. Harmonogram raportu zapisuje filtr jako `{"kind": "boolean", ...}` i odrzuca inne wartości. Migawka i opis harmonogramu pokazują „Tak” albo „Nie”.
- Poprawka formularza: niezaznaczone pole Tak/Nie zapisuje teraz `false`. Wcześniej zapisywało `null`.
- **Ograniczenie dla danych historycznych:** rekordy zapisane przed tą poprawką mogą mieć `null`. `null` nie jest równoznaczne z `false`, więc takie rekordy nie pojawiają się ani przy filtrze „Tak”, ani przy „Nie”. Migracja danych nie jest częścią PR-a; rekordy trzeba poprawić ręcznie lub zapisać ponownie.
- Testy: backend (walidacja Blueprintu, przypięcie filtra w harmonogramie), Vitest (dane, renderer, Inspector, katalog, wartość początkowa formularza) oraz E2E `yes-no-filter.spec.ts`. Kontrola mutacyjna wykryła brak definicji filtra, pusty stan początkowy i brak sprawdzenia wartości w harmonogramie.
- Ograniczenia: brak ręcznego odbioru.

## 11.4i — filtr tekstu i zakres liczb czytelnika raportu (#240 w PR #278, #261)

- Kontrakt (#240): raport grupowany może wskazać `global_text_field` (tekst, długi tekst, email, telefon) i `global_number_field` (liczba całkowita, dziesiętna). Walidator odrzuca pole spoza encji, zły typ i pola systemowe, a filtr tekstu rezerwuje 1 miejsce, zakres 2 miejsca w limicie 12 warunków. Runtime zamienia wartości na zwykłe filtry `contains`, `gte`, `lte`: parametryzowane, z `%` i `_` traktowanymi dosłownie, w ścieżce READ/`own`.
- Builder (#261): Inspector w sekcji Dane oferuje tylko pola zgodnego typu i pokazuje podgląd warunku słowami. Nie ma pola na SQL ani dowolne zapytanie. Zmiana encji czyści oba powiązania. Edytor filtrów ręcznych pokazuje zmniejszony limit i alert, gdy filtrów jest za dużo.
- Szkic zapisuje się automatycznie, także z błędem, jak inne właściwości. Pole liczbowe zmienione później na tekst jest błędem blokującym w „Sprawdź Blueprint” i przy publikacji.
- Runtime UI (#261): raport pokazuje pola „{pole}: zawiera” oraz „{pole}: od/do”. Puste pole nie filtruje, a granice są włączne. Bez zapytania do serwera odrzucane są: notacja wykładnicza, ułamek dla liczby całkowitej, min > max (porównanie dokładne) i tekst ponad 200 znaków. Komunikat mówi wtedy, że filtry nie zostały zastosowane. Powiązanie z polem złego typu pokazuje błąd zamiast pól.
- Te same filtry trafiają do eksportów CSV/XLSX/PDF. Nowy harmonogram przypina bieżące wartości (`global_text_value`, `global_number_min`, `global_number_max`), a lista harmonogramów je pokazuje.
- Testy:
  - backend z #278 na SQLite i PostgreSQL;
  - Vitest: `reportReaderFilters.test.ts` i test renderu;
  - E2E `e2e/report-reader-filters.spec.ts`: Builder → zapis → Live Preview. Sprawdza `zawiera` bez rozróżniania wielkości liter, dosłowny `%`, zakres 10–50 włącznie, jedną granicę, min = max, odrzucenie min > max, połączenie z tekstem, przypięcie w harmonogramie i błąd walidatora przy złym typie pola.
  - Kontrola mutacyjna wykryła brak dołączenia filtrów czytelnika i brak przypięcia tekstu w harmonogramie.
- Ograniczenia:
  - tylko raport grupowany;
  - wykonanie harmonogramu z przypiętymi wartościami sprawdza backend, a E2E nie czeka na scheduler;
  - brak ręcznego odbioru.

## 11.6n — PDF raportu i migawki: API Runtime i przyciski w UI (PR #208, #216)

Serwerowy generator PDF powstał w PR #208 (decyzja i weryfikacja zależności: [ADR-0008](../adr/0008-serwerowy-pdf-reportlab.md)). PR #216 dodaje przyciski w Runtime UI. Issue #214 (UI) i #218 (dokumentacja).

### API Runtime — eksport raportu grupowanego

`GET /api/runtime/analytics/{entity}/export`

- Parametry jak w zapytaniu raportu:
  - `aggregate` (`count`, `sum`, `avg`, `min`, `max`), `value_field`, `group_by`, `series_field`;
  - `sort_by` (`group`/`value`), `sort_direction` (`asc`/`desc`);
  - `include_total`, `limit` (≤ 100 grup), `filter` (powtarzalny, JSON), `group_interval` (`day`/`month`/`quarter`/`year`).
- `format`: `xlsx` (domyślnie, adres bez tego parametru) albo `pdf`.
- Autoryzacja: odczyt encji przez rolę (`Action.READ`), zakres `own` i filtry są stosowane tak samo jak w zapytaniu raportu i eksporcie XLSX.
- Odpowiedź PDF:
  - `Content-Type: application/pdf`;
  - `Content-Disposition: attachment; filename="raport.pdf"`;
  - `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.
  - PDF ma tytuł „<encja>: <agregat>” i czas wygenerowania (UTC). XLSX zachowuje dotychczasowy układ.
- Błędy: 403 (brak odczytu encji), 422 (niepoprawne parametry albo przekroczony limit PDF).

### API Runtime — eksport zapisanej migawki harmonogramu

`GET /api/runtime/reports/schedules/{schedule_id}/runs/{run_id}/export`

- `format`: `xlsx` (domyślnie) albo `pdf`.
- Plik powstaje z zapisanej migawki; nie odpytuje bieżących danych.
- Dostęp: właściciel harmonogramu (ten sam użytkownik i rola) albo administrator, dostęp do strony raportu i odczyt encji przypiętego raportu.
- Odpowiedź PDF jak wyżej, z nazwą `migawka-raportu.pdf`, tytułem raportu i czasem migawki.
- Błędy: 404 (brak harmonogramu, wykonania lub dostępu), 409 (migawka ma nieprawidłowy format), 422 (przekroczony limit PDF).

### Limity i bezpieczeństwo PDF (`backend/runtime/report_pdf.py`)

- ≤ 1000 wierszy (endpointy dają ≤ 100 grup), ≤ 50 stron, plik ≤ 5 MiB, generowanie w pamięci.
- Etykiety ≤ 200 znaków, komórki ≤ 1000 znaków, przycinane do szerokości kolumny.
- Tylko niskopoziomowy canvas ReportLab: dane są zwykłym tekstem, bez HTML i bez parsera znaczników. Czcionka DejaVuSans jest dołączona, więc polskie znaki działają bez czcionek systemu. Bez zewnętrznej usługi.

### Zachowanie Runtime UI (PR #216)

- Raport grupowany: przycisk „Pobierz PDF” obok „Pobierz CSV” i „Pobierz XLSX”. Wysyła to samo zapytanie co XLSX (filtry, przedział, seria, sortowanie, suma) z `format=pdf`. Plik ma nazwę z tytułu raportu, np. `Sprzedaz-miesieczna.pdf`.
- Migawka harmonogramu: przycisk „Pobierz migawkę PDF”, plik `migawka-raportu-<numer wykonania>.pdf`.
- Przyciski widzi tylko rola, która może eksportować encję raportu (odczyt encji). Ten sam warunek obejmuje teraz także CSV i XLSX migawki. API nadal sprawdza każde żądanie.
- Klient przyjmuje tylko odpowiedź `application/pdf`. Inny typ daje komunikat „Runtime zwrócił nieprawidłowy plik PDF”. Błąd API (np. 422) pokazuje komunikat serwera.
- Eksport CSV raportu i migawki powstaje w przeglądarce z już pokazanych wierszy (nie przez API). „Drukuj / Zapisz jako PDF” to nadal widok druku przeglądarki, niezależny od serwerowego PDF.

### Testy

- Backend (PR #208, `test_report_pdf.py`):
  - polskie znaki jako zwykły tekst, bez aktywnej treści;
  - deterministyczny wynik, kolumna serii, przycinanie i paginacja;
  - limity wejścia;
  - zakres `own` i filtry, odmowa bez odczytu;
  - PDF migawki z dostępem do harmonogramu.
- Smoke PDF w obrazie Runtime na AMD64 (CI) i ARM64 pod QEMU. QEMU nie jest testem fizycznego Raspberry Pi.
- Vitest (PR #216):
  - adres i parametry eksportu PDF, adres XLSX bez `format`;
  - odrzucenie odpowiedzi innej niż PDF;
  - PDF migawki i nazwy plików;
  - widoczność pobierania migawek zależnie od uprawnienia.
- E2E (PR #216):
  - `report-date-interval.spec.ts`: PDF raportu miesięcznego — nagłówek `%PDF-`, tekst odczytany przez pypdf z kolumną „Data (miesiąc)”, kluczami miesięcy i sumą;
  - `report-schedule.spec.ts`: PDF migawki — tytuł, wartości, suma, bez rekordu dodanego po migawce.
  - Kontrola mutacyjna: usunięcie `format=pdf` z obu żądań daje błędy w E2E i Vitest.

### Ograniczenia

- Brak logo w eksporcie i brak dostarczania PDF odbiorcom.
- Wygląd PDF nie przeszedł ręcznego odbioru.
- Brak pomiaru czasu generowania na fizycznym Raspberry Pi.
- Etap 11 pozostaje w toku.

### 11.6 — dostarczanie migawek e-mailem (#242, rozszerzenia #282/#284/#287/#309)

- Po zakończonym przebiegu harmonogramu raportu Runtime kolejkuje workflow z wyzwalaczem `report.completed` wskazującym ten raport parą `page_id` + `report_id` (id węzła jest unikalne tylko w obrębie strony, więc raport o tym samym id na innej stronie ma własne workflow). Kolejkowanie odbywa się w tej samej transakcji, która zapisuje wynik przebiegu: jedno zadanie na zatwierdzony adres, z kluczem idempotencji `report-run:<id przebiegu>:<skrót adresu>`. Nieudany przebieg, przebieg bez READ, utrata dzierżawy albo harmonogram bez grup odbiorców nie kolejkują niczego.
- Workflow dostaje w `trigger.params` tylko dane zapisanej migawki (`report_title`, `report_text`, `run_id`, `scheduled_for`, `generated_at`) oraz zatwierdzony adres (`recipient`, `recipient_group`). Bieżące rekordy nie są odpytywane ponownie.
- Workflow działa jako właściciel harmonogramu, wczytany na nowo z bieżącego konta (dezaktywacja i zmiana roli działają także w tle aplikacji Studio). Przed wykonaniem Runtime ponownie sprawdza dostęp do strony raportu i READ encji. Odebrane uprawnienia kończą zadanie błędem bez wysyłki.
- Treść e-maila pokazuje etykietę drugiego poziomu grupowania (`series_key`) i ostrzeżenie, gdy migawka zawiera tylko pierwsze 100 grup.
- Wysyłkę wykonuje istniejący krok `integration_call` z akcją SMTP (allowlista serwera, weryfikowany TLS, połączenie z Connection Managera). Dane logowania SMTP pozostają sekretami połączenia, poza Blueprintem i logami.
- Adresaci (decyzja Igora z 2026-12-11):
  - administrator wdrożenia trzyma grupy adresów w prywatnym pliku hosta `report-recipients.json`; każda grupa wskazuje role, które mogą jej użyć;
  - brak pliku oznacza wyłączoną wysyłkę, a pusta lista grup nie pozwala wybrać nikogo; niepoprawny plik zatrzymuje start Runtime;
  - harmonogram wybiera do 5 grup (`recipient_groups`). Backend sprawdza wybór przy utworzeniu (`POST /reports/schedules`) i każdej edycji (`PUT /reports/schedules/{id}/recipients`) względem roli właściciela;
  - sam dostęp READ do raportu nie wystarcza: rola musi być wpisana w grupie;
  - przy zakończeniu przebiegu i tuż przed wywołaniem SMTP Runtime ponownie sprawdza, czy grupa nadal obejmuje rolę i adres. Cofnięcie zatwierdzenia zatrzymuje także zakolejkowane zadania;
  - workflow może wysłać migawkę tylko akcją e-mail na `trigger.params.recipient`;
  - audyt (`GET /reports/delivery-audit`, tylko administrator) zapisuje ustawienie i zmianę grup, wyłączenie harmonogramu, każdą zakolejkowaną wysyłkę (adres, grupa, id zadania) oraz pominięte wysyłki z powodem. Wynik wysyłki to status zadania workflow o tym id;
  - lista grup dla roli (`GET /reports/recipient-groups`) pokazuje nazwę i liczbę adresów, bez samych adresów.
- Ponawianie dziedziczy semantykę ENG-04:
  - tymczasowa odmowa przed wysłaniem treści jest ponawiana przez kolejkę;
  - utrata odpowiedzi po wysłaniu treści daje `unknown_effects` bez automatycznego ponowienia.
- Wartości `trigger.params` są maskowane w komunikatach błędów workflow; test sprawdza, że treść raportu i hasło nie trafiają do logów.
- Testy: `backend/tests/test_report_snapshot_delivery.py`, tylko z lokalnym syntetycznym sinkiem SMTP na SQLite i lokalnie na PostgreSQL 16. Obejmują:
  - jedną wysyłkę migawki, a nie stanu późniejszego;
  - brak duplikatu przy ponownym sygnale zakończenia;
  - brak automatycznego ponowienia po nieznanym skutku;
  - ponowienie po odmowie 450;
  - brak wysyłki bez READ albo po nieudanym przebiegu;
  - brak treści raportu i hasła w logach;
  - raport o tym samym id na dwóch stronach;
  - serię i ostrzeżenie o obcięciu w treści;
  - bieżące konto w schedulerze w tle;
  - kontrakt Blueprintu.
- Testy allowlisty: `backend/tests/test_report_recipient_allowlist.py` obejmują:
  - walidację pliku i jego praw;
  - wybór grup tylko dla roli przy utworzeniu i edycji, także przez administratora;
  - brak wyboru bez skonfigurowanej listy;
  - audyt zmian i wysyłek;
  - jedno zadanie na adres;
  - brak wysyłki bez grup;
  - cofnięcie grupy przed wysyłką i przy następnym przebiegu;
  - odmowę wysyłki na adres spoza harmonogramu.
- Ograniczenia:
  - historyczna notatka: brak triggera `report.completed` został rozwiązany przez #309; Runtime UI nadal nie ma konfiguracji odbiorców — otwarte #269;
  - plik `report-recipients.json` edytuje administrator na hoście; nie ma do tego UI, a zmiana wymaga restartu Runtime;
  - brak testu z prawdziwym serwerem SMTP i na Raspberry Pi;
  - treść to zwykły tekst, bez załącznika PDF/XLSX;
  - ręczne ponowienie po nieznanym skutku (`confirm_unknown_effects`) nie było osobno testowane dla tego wyzwalacza.

## 11.11a — ograniczony cache zapytań analitycznych

- Runtime buforuje wyniki interaktywnych endpointów agregacji, eksportu danych grupowanych, porównań okresów i metryk wyliczanych. Odpowiedzi HTTP nadal mają `Cache-Control: no-store`; cache działa wyłącznie po stronie procesu Runtime.
- Klucz zawiera fingerprint pełnego Blueprintu, nazwę encji i jej generację danych, użytkownika, rolę, flagę konta, nadpisania uprawnień, zakres `all/own` i komplet parametrów zapytania wraz z filtrami oraz granicami okresu.
- Generacja danych jest przechowywana osobno dla każdej encji w tabeli `business_studio_analytics_generation`. Runtime zwiększa ją w tej samej transakcji co zmianę rekordu. Blokada wiersza serializuje zapisy tej samej encji, a różne encje nie blokują się wzajemnie; sam maksymalny identyfikator audytu nie dawałby gwarancji przy transakcjach zatwierdzanych w innej kolejności niż rozpoczęte. Create, batch import, zmieniony update, delete oraz odpowiadające im operacje workflow zmieniają generację. Delete uwzględnia także encje zmieniane przez relacje `cascade` i `set_null`. Wycofana transakcja nie pozostawia nowej generacji. Wpisy bez możliwości bezpiecznej serializacji lub przekraczające limit rozmiaru nie są zapisywane.
- Cache LRU jest ograniczony do 64 wpisów, 32 KiB na wynik i 1 MiB łącznie; domyślny TTL wynosi 5 sekund. Ustawienia można zmienić w środowisku procesu Runtime przez `BUSINESS_STUDIO_ANALYTICS_CACHE_TTL_SECONDS`, `BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_ENTRIES`, `BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_ENTRY_BYTES` i `BUSINESS_STUDIO_ANALYTICS_CACHE_MAX_BYTES`. Wartość 0 wyłącza cache; limity maksymalne są walidowane przy starcie.
- Granice: cache jest lokalny dla jednego procesu i nie obejmuje bezpośrednich zmian SQL wykonanych poza Runtime. Przy wielu workerach każdy ma odrębny cache, a wspólna generacja encji w bazie powoduje, że po zatwierdzonym zapisie worker wybiera nowy klucz. Snapshoty harmonogramów raportów pozostają poza tym interaktywnym cache.
- Testy sprawdzają izolację principal/own i nadpisań, unieważnienie po create/update/delete, TTL, LRU, limity pamięci, konfigurację środowiska oraz brak współdzielenia odpowiedzi HTTP przez klienta.

