# Etap 9 — Business Modules & Template Library

**Status:** w toku · **Bieżący podetap:** 9.2 — katalog modułów w Builderze.

## Kolejność prac

1. **9.1 Rejestr manifestów** — ścisły kontrakt, katalog zaufanych manifestów, kompatybilność Runtime, dokładne zależności, walidacja wkładu Blueprintu i API podglądu. Bez wykonywania kodu modułu.
2. **9.2 Katalog w Builderze** — wyszukiwanie, kategorie, wersje, kompatybilność, zależności, zakres zmian i wyraźne stany pusty/błąd.
3. **9.3 Cykl życia projektu** — transakcyjna instalacja wkładu do szkicu, zapis przypiętych wersji, konfiguracja bez sekretów, aktywacja/dezaktywacja bez kasowania danych i jawne usuwanie po analizie zależności.
4. **9.4 CRM referencyjny** — kompletny moduł biznesowy oparty wyłącznie na funkcjach wspieranych przez Blueprint i Runtime, z testami od modelu do Live Preview.
5. **9.5 Biblioteka szablonów** — szablony z pinned modules i walidacją przed utworzeniem projektu.
6. **9.6 Import i eksport** — zapis projektu jako szablonu oraz walidowany import/eksport z usuwaniem danych i sekretów.
7. Kolejne moduły realizować według wartości biznesowej i zależności.

## 9.1 — zrealizowane na bieżącej gałęzi

- Dodano ścisły manifest JSON `manifest_version: 1`: ID, SemVer, opis, kategoria, ikona, zakres Runtime, dokładne zależności, niesekretna konfiguracja, deklaratywne zasoby CRUD, możliwości Runtime oraz wkłady encji, stron, ról i workflow.
- Wkład modułu i wszystkich jego zależności jest walidowany istniejącym walidatorem Blueprintu. Rejestr wykrywa brakujące manifesty, cykle, konflikt dwóch wersji tej samej zależności, niezgodność Runtime i brak możliwości.
- Katalog czyta wyłącznie dołączone manifesty JSON. Nie uruchamia kodu, poleceń SQL ani zewnętrznych paczek. Dla pustego katalogu zwraca pustą listę, bez modułów demonstracyjnych.
- Dodano API tylko do odczytu: lista katalogu, dokładny manifest i kolejność planu instalacyjnego. `changes_data: false` informuje, że plan nie wykonuje operacji.
- Dodano widok katalogu do narzędzi Buildera: karty, wyszukiwanie bez polskich znaków, kategorie, wersja, zakres Blueprintu, zgodność Runtime, zależności i podgląd kolejności instalacji.
- Pusty katalog wyjaśnia, że nie ma jeszcze ukończonych modułów; ekran nie pokazuje danych demonstracyjnych. Nie ma przycisku „Instaluj”, bo trwała instalacja nie jest jeszcze zaimplementowana.
- Dodano ADR-0006 i testy kontraktu, konfiguracji, SemVer, zależności, walidacji wkładu, API, filtrowania i stanów widoku.

### Ograniczenia 9.1

- W repozytorium nie ma jeszcze ukończonego modułu biznesowego; katalog produkcyjny jest pusty.
- Ręcznego odbioru widoku w przeglądarce nie wykonano zgodnie z prośbą użytkownika, który zastrzegł samodzielne klikanie.
- Endpoint planu nie instaluje modułów i nie zmienia Blueprintu ani bazy.
- Brak migracji wykonywanych przez moduły. Zmiany schematu pozostają pod kontrolą istniejącego modelu Blueprint/Runtime.
- Wersje są dokładnymi pinami, ale jeszcze nie są zapisywane w niezmiennym wydaniu aplikacji.

### Weryfikacja 9.1

- `pytest backend/tests/test_modules.py backend/tests/test_foundation.py -q`: **32 passed**.
- Pełny backend `pytest -q`: **255 passed, 5 skipped**; 5 pominiętych testów wymagają `TEST_DATABASE_URL` dla PostgreSQL.
- Frontend Vitest: **204 passed** w 28 plikach.
- TypeScript wszystkich czterech projektów (Builder, Runtime UI, renderer, komponenty) i produkcyjny build Buildera: zaliczone.
- Ruff dla całego backendu i `git diff --check`: zaliczone.
- CI, ARM64, wizualny odbiór i fizyczne wdrożenie: **jeszcze niewykonane**.
- Pytest zgłasza dwa istniejące ostrzeżenia deprecacyjne z OpenTelemetry i `starlette.testclient`/httpx.
- Testy zgłaszają istniejące ostrzeżenia deprecacyjne OpenTelemetry i `starlette.testclient`/httpx.

## Kryteria końcowe Etapu 9

- Builder pozwala znaleźć moduły, sprawdzić wersje i zakres zmian oraz bezpiecznie instalować je do projektu.
- Moduły są przypięte do wersji wydania, kompatybilne z Runtime i aktualizowane bez niejawnej zmiany aplikacji klienta.
- CRM jest rzeczywistym, przetestowanym modułem referencyjnym.
- Szablony i import/eksport nie zawierają danych klientów, sekretów, licencji produkcyjnych ani prywatnych adresów.
- Działający projekt można uruchomić w Live Preview i wdrożyć przez istniejący proces bez kodowania aplikacji od zera.

## Otwarte ryzyka

- Integracja modułów z Runtime wymaga jawnego modelu ownership zmian, aby aktualizacja standardowego modułu nie nadpisywała konfiguracji klienta.
- Własne rozszerzenia modułów i migracje danych nie mogą być sprowadzone do bezpiecznego manifestu bez osobnego kontraktu. Nie dodawać w tej iteracji wykonywalnych hooków.
- Brak wdrożenia testowego i odbioru użytkownika oznacza, że etap nie jest ukończony po 9.1.
