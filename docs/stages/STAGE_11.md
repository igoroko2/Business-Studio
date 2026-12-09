# Etap 11 — Business Intelligence & Reporting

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
3. **11.4 Dashboard Designer:** filtry globalne i synchronizacja komponentów na istniejącym Canvas.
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
- Runtime TypeScript umie serializować filtry; następnym krokiem jest wizualny edytor filtrów w Inspectorze i powiązanie konfiguracji widgetów z tym kontraktem.
- Weryfikacja gałęzi 11.2a lokalnie: pełny backend **427 passed, 6 skipped**, Vitest **271 passed**, TypeScript czterech projektów, buildy Buildera i Runtime UI, Ruff, `pip check` i `git diff --check` zaliczone. Pominięte testy wymagają PostgreSQL; CI dla tej gałęzi jest uruchamiane po otwarciu PR.
