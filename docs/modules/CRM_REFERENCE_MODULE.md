# Moduł referencyjny CRM

## Wersja i instalacja

- Identyfikator: `business.crm`.
- Manifesty CRM są dostępne w wersjach od `1.0.0` do `1.4.0`. Minimalna wersja Runtime to `0.2.0`.
- Manifesty są przechowywane jako osobne, niezmienne pliki w `backend/studio/module_manifests/`; wersja `1.0.0` jest w `business-crm.json`, nowsze wersje mają nazwę zawierającą numer wersji.
- Wersja `1.2.0` dodaje opcjonalne, typowane listy tagów do firm, kontaktów, aktywności i szans sprzedaży. Aktualizacja dodaje wyłącznie nullable kolumny JSON, zachowuje dotychczasowe rekordy i nie usuwa wkładów ani konfiguracji.
- Wersja `1.3.0` dodaje na stronie kontaktów tabelę aktywności kontaktu. Użytkownik wybiera kontakt, a Runtime pobiera wyłącznie powiązane aktywności i sortuje je malejąco po terminie (`due_at`). Filtr jest wymagany: przed wyborem kontaktu tabela nie pokazuje żadnych aktywności.
- Instalacja przez Builder dodaje encje, strony, role i dokładny pin manifestu do nowej rewizji szkicu. Moduł nie wykonuje kodu, poleceń SQL ani migracji.
- Blueprint aplikacji i testowy Runtime są walidowane istniejącym rejestrem komponentów, walidatorem Blueprintu i API Runtime.

## Dostarczone możliwości

- Firmy: dane kontaktowe, adres, status, NIP z walidacją formatu i unikalnością oraz notatki.
- Kontakty powiązane z firmami: dane kontaktowe, stanowisko, status i notatki.
- Aktywności: zadania, telefony, e-maile, spotkania i notatki z terminem oraz relacją do firmy i opcjonalnego kontaktu.
- Szanse sprzedaży: etap, wartość, prawdopodobieństwo, planowana data zamknięcia oraz relacje z firmą i kontaktem.
- Pięć stron Runtime: pulpit, firmy, kontakty, aktywności/zadania i szanse sprzedaży. Strony zawierają działające tabele, wyszukiwanie i formularze zapisu; Runtime umożliwia edycję i usuwanie zgodnie z uprawnieniami.
- Akcja „Oś czasu” w tabeli kontaktów otwiera wspólną historię zmian i aktywności. W wersjach modułu z tabelą aktywności kontaktu oś można też otworzyć po wybraniu kontaktu w filtrze. Tabela aktywności nadal pokazuje terminy, statusy i szczegóły.
- Role deklaratywne: `crm_manager` ma CRUD, `crm_sales` może odczytywać/tworzyć/edytować, a `crm_viewer` ma tylko odczyt. API backendowe egzekwuje uprawnienia.
- Pola własne dodaje się do encji CRM w Modelu danych Buildera, a potem wybiera jako kolumny tabel i pola formularza. Zmiany trafiają do Blueprintu i kontrolowanego planu migracji Runtime; nie ma odrębnego typu pola własnego CRM. Test Live Preview pokrywa pole `industry_segment` od ponownego odczytu szkicu po utworzenie i odczyt rekordu.
- Relacje oraz ograniczenia unikalności i wartości są sprawdzane przez Runtime i bazę danych.
- Tagi mają ograniczenie 50 unikalnych (bez rozróżniania wielkości liter) etykiet na pole, po 64 znaki każda. Runtime sprawdza typ i zawartość po stronie serwera; formularze Buildera i Runtime pozwalają je dodawać oraz usuwać. Tabela może filtrować po dokładnej wartości tagu bez rozróżniania wielkości liter (przynależności do listy); sortowanie po polu tagów pozostaje wyłączone.

## Bezpieczeństwo i zakres danych

Role w dostarczonym manifeście używają zakresu `all` dla dozwolonych akcji. Runtime obsługuje indywidualne konta i egzekwuje zakres `own` zgodnie z uprawnieniami wdrożenia. Odbiór SEC-02 jest warunkiem wdrożenia produkcyjnego.

`crm_activity` przechowuje aktywności wprowadzone przez użytkownika. Wspólna oś wyświetla je według czasu utworzenia razem ze zdarzeniami CRUD kontaktu, od najnowszego wpisu. Każda strona pokazuje do 20 spośród 5020 najnowszych wpisów. Aktywność pokazuje temat, a wpis historii pokazuje typ zdarzenia i czas. Zakres podsumowania wyklucza identyfikatory aktorów, migawki i wartości pól kontaktu.

Runtime sprawdza `READ` i `own` oddzielnie dla kontaktu i aktywności. Usunięcie kontaktu odpina aktywności. Zdarzenia ostatniego kontaktu o danym ID pozostają dostępne przez API zgodnie z uprawnieniami. Jeśli SQLite ponownie przydzieli to samo ID, oś zaczyna historię od utworzenia nowego kontaktu. Szczegóły wartości przed i po zmianie są dostępne z akcji „Historia” dla uprawnionych użytkowników. Pełny odbiór tożsamości i audytu pozostaje w zakresie SEC-02.

## Ograniczenia i brakujące funkcje

- osobny, zarządzany katalog/słownik tagów — obecnie listy tagów są wartościami wpisywanymi w rekordach;
- import/eksport CSV, XLSX i JSON;
- przypisanie opiekuna do rekordu i zakres danych `own`;
- powiadomienia i trwałe przypomnienia. Termin aktywności jest zapisany, ale moduł nie wysyła alertu;
- reguła sprawdzająca, czy wybrany kontakt należy do tej samej firmy co aktywność albo szansa.

Te ograniczenia wynikają z obecnych kontraktów Blueprint/Runtime. Manifest nie przedstawia ich jako działających funkcji. Dodanie ich wymaga osobnych, wspólnych mechanizmów danych, bezpieczeństwa lub automatyzacji i testów regresji.

## Weryfikacja

`backend/tests/test_crm_module.py` instaluje manifest do szkicu, dodaje własne pole CRM, zapisuje i ponownie odczytuje Blueprint, uruchamia odizolowany proces Live Preview i wykonuje CRUD wyłącznie na syntetycznych rekordach. Sprawdza też wyszukiwanie, filtrowanie aktywności po kontakcie, kolejność terminów, ograniczenia relacji, unikalność/zakresy, role, bezpośrednią trasę strony i sprzątanie instancji Preview. Testy renderera sprawdzają, że wymagany filtr relacji nie pokazuje nieprzefiltrowanych wyników przed wyborem.

Testy API w `backend/tests/test_runtime.py` sprawdzają zakres obu źródeł, usunięcie kontaktu i stabilne stronicowanie. E2E `e2e/crm-template.spec.ts` dodaje aktywność i edytuje kontakt w Live Preview, następnie sprawdza kolejność i brak powtórzeń między stronami osi.

Ręcznego odbioru wizualnego nie wykonano, ponieważ użytkownik zastrzegł samodzielną obsługę przeglądarki.
