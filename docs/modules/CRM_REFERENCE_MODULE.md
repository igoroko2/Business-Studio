# Moduł referencyjny CRM

## Wersja i instalacja

- Identyfikator: `business.crm`.
- Wersje manifestu: `1.0.0`, `1.1.0`, `1.2.0` i `1.3.0`; zgodność minimalna: Runtime `0.2.0`.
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
- Strona kontaktów zawiera oś aktywności opartą na `crm_activity`, z wyszukiwaniem, paginacją i wyborem kontaktu. Uprawnienia do odczytu encji nadal sprawdza backend Runtime.
- Role deklaratywne: `crm_manager` ma CRUD, `crm_sales` może odczytywać/tworzyć/edytować, a `crm_viewer` ma tylko odczyt. API backendowe egzekwuje uprawnienia.
- Pola własne dodaje się do encji CRM w Modelu danych Buildera, a potem wybiera jako kolumny tabel i pola formularza. Zmiany trafiają do Blueprintu i kontrolowanego planu migracji Runtime; nie ma odrębnego typu pola własnego CRM. Test Live Preview pokrywa pole `industry_segment` od ponownego odczytu szkicu po utworzenie i odczyt rekordu.
- Relacje oraz ograniczenia unikalności i wartości są sprawdzane przez Runtime i bazę danych.
- Tagi mają ograniczenie 50 unikalnych (bez rozróżniania wielkości liter) etykiet na pole, po 64 znaki każda. Runtime sprawdza typ i zawartość po stronie serwera; formularze Buildera i Runtime pozwalają je dodawać oraz usuwać. Tabela może filtrować po dokładnej wartości tagu bez rozróżniania wielkości liter (przynależności do listy); sortowanie po polu tagów pozostaje wyłączone.

## Bezpieczeństwo i zakres danych

Wszystkie rekordy tego modułu używają zakresu `all` w granicach przypisanej roli. Nie ma jeszcze pełnego modelu indywidualnych kont, mapowania użytkownik–rola ani przydzielania rekordów do właściciela. Zakres `own` i indywidualna identyfikacja użytkowników pozostają nierozwiązane w SEC-02. Nie wystawiać tego modułu produkcyjnie do czasu wdrożenia i weryfikacji docelowego modelu tożsamości oraz uprawnień.

`crm_activity` przechowuje aktywności wprowadzone przez użytkownika, niezależnie od historii zmian rekordów. Runtime udostępnia bazową historię CRUD per rekord z akcji „Historia” tabeli: zdarzenie, zmienione pola, migawki przed/po (jeśli mieszczą się w limicie), czas, rolę i bieżący `RuntimePrincipal.user_id`. Historia respektuje uprawnienie odczytu encji oraz `own`. Panel wyświetla obecnie najwyżej pierwsze 5020 wpisów danej historii. Nie jest to jeszcze audyt konkretnej osoby ani dziennik odporny na manipulację: ograniczenie SEC-02 pozostaje otwarte. Builder nie pokazuje rewizji Blueprintu razem z historią danych.

## Ograniczenia i brakujące funkcje

- osobny, zarządzany katalog/słownik tagów — obecnie listy tagów są wartościami wpisywanymi w rekordach;
- połączenie osi aktywności z historią audytową zmian rekordu kontaktu. Historia CRUD pozostaje dostępna osobno z akcji „Historia” tabeli; oś na stronie kontaktów pokazuje wyłącznie wpisy `crm_activity`, sortowane po `due_at`;
- import/eksport CSV, XLSX i JSON;
- przypisanie opiekuna do rekordu i zakres danych `own`;
- powiadomienia i trwałe przypomnienia. Termin aktywności jest zapisany, ale moduł nie wysyła alertu;
- reguła sprawdzająca, czy wybrany kontakt należy do tej samej firmy co aktywność albo szansa.

Te ograniczenia wynikają z obecnych kontraktów Blueprint/Runtime. Manifest nie przedstawia ich jako działających funkcji. Dodanie ich wymaga osobnych, wspólnych mechanizmów danych, bezpieczeństwa lub automatyzacji i testów regresji.

## Weryfikacja

`backend/tests/test_crm_module.py` instaluje manifest do szkicu, dodaje własne pole CRM, zapisuje i ponownie odczytuje Blueprint, uruchamia odizolowany proces Live Preview i wykonuje CRUD wyłącznie na syntetycznych rekordach. Sprawdza też wyszukiwanie, filtrowanie aktywności po kontakcie, kolejność terminów, ograniczenia relacji, unikalność/zakresy, role, bezpośrednią trasę strony i sprzątanie instancji Preview. Testy renderera sprawdzają, że wymagany filtr relacji nie pokazuje nieprzefiltrowanych wyników przed wyborem.

Ręcznego odbioru wizualnego nie wykonano, ponieważ użytkownik zastrzegł samodzielną obsługę przeglądarki.
