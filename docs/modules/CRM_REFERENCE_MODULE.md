# Moduł referencyjny CRM

## Wersja i instalacja

- Identyfikator: `business.crm`.
- Wersje manifestu: `1.0.0`, `1.1.0` i `1.2.0`; zgodność minimalna: Runtime `0.2.0`.
- Manifest znajduje się w `backend/studio/module_manifests/business-crm.json` i jest ładowany przez zaufany katalog Studio.
- Wersja `1.2.0` dodaje opcjonalne, typowane listy tagów do firm, kontaktów, aktywności i szans sprzedaży. Aktualizacja dodaje wyłącznie nullable kolumny JSON, zachowuje dotychczasowe rekordy i nie usuwa wkładów ani konfiguracji.
- Instalacja przez Builder dodaje encje, strony, role i dokładny pin manifestu do nowej rewizji szkicu. Moduł nie wykonuje kodu, poleceń SQL ani migracji.
- Blueprint aplikacji i testowy Runtime są walidowane istniejącym rejestrem komponentów, walidatorem Blueprintu i API Runtime.

## Dostarczone możliwości

- Firmy: dane kontaktowe, adres, status, NIP z walidacją formatu i unikalnością oraz notatki.
- Kontakty powiązane z firmami: dane kontaktowe, stanowisko, status i notatki.
- Aktywności: zadania, telefony, e-maile, spotkania i notatki z terminem oraz relacją do firmy i opcjonalnego kontaktu.
- Szanse sprzedaży: etap, wartość, prawdopodobieństwo, planowana data zamknięcia oraz relacje z firmą i kontaktem.
- Pięć stron Runtime: pulpit, firmy, kontakty, aktywności/zadania i szanse sprzedaży. Strony zawierają działające tabele, wyszukiwanie i formularze zapisu; Runtime umożliwia edycję i usuwanie zgodnie z uprawnieniami.
- Role deklaratywne: `crm_manager` ma CRUD, `crm_sales` może odczytywać/tworzyć/edytować, a `crm_viewer` ma tylko odczyt. API backendowe egzekwuje uprawnienia.
- Relacje oraz ograniczenia unikalności i wartości są sprawdzane przez Runtime i bazę danych.
- Tagi mają ograniczenie 50 unikalnych (bez rozróżniania wielkości liter) etykiet na pole, po 64 znaki każda. Runtime sprawdza typ i zawartość po stronie serwera; formularze Buildera i Runtime pozwalają je dodawać oraz usuwać. Tagi można pokazywać w tabelach, ale obecnie nie można po nich sortować ani ustawiać filtra tabeli.

## Bezpieczeństwo i zakres danych

Wszystkie rekordy tego modułu używają zakresu `all` w granicach przypisanej roli. Nie ma jeszcze pełnego modelu indywidualnych kont, mapowania użytkownik–rola ani przydzielania rekordów do właściciela. Zakres `own` i indywidualna identyfikacja użytkowników pozostają nierozwiązane w SEC-02. Nie wystawiać tego modułu produkcyjnie do czasu wdrożenia i weryfikacji docelowego modelu tożsamości oraz uprawnień.

`crm_activity` przechowuje aktywności wprowadzone przez użytkownika, niezależnie od historii zmian rekordów. Runtime udostępnia bazową historię CRUD per rekord z akcji „Historia” tabeli: zdarzenie, zmienione pola, migawki przed/po (jeśli mieszczą się w limicie), czas, rolę i bieżący `RuntimePrincipal.user_id`. Historia respektuje uprawnienie odczytu encji oraz `own`. Panel wyświetla obecnie najwyżej pierwsze 5020 wpisów danej historii. Nie jest to jeszcze audyt konkretnej osoby ani dziennik odporny na manipulację: ograniczenie SEC-02 pozostaje otwarte. Builder nie pokazuje rewizji Blueprintu razem z historią danych.

## Funkcje, których moduł obecnie nie zapewnia

- wyspecjalizowane zarządzanie słownikami tagów i filtrowanie rekordów według tagów;
- automatyczna oś kontaktów łącząca historię CRM z aktywnościami;
- import/eksport CSV, XLSX i JSON;
- przypisanie opiekuna do rekordu i zakres danych `own`;
- powiadomienia i trwałe przypomnienia. Termin aktywności jest zapisany, ale moduł nie wysyła alertu;
- reguła sprawdzająca, czy wybrany kontakt należy do tej samej firmy co aktywność albo szansa.

Te ograniczenia wynikają z obecnych kontraktów Blueprint/Runtime. Manifest nie przedstawia ich jako działających funkcji. Dodanie ich wymaga osobnych, wspólnych mechanizmów danych, bezpieczeństwa lub automatyzacji i testów regresji.

## Weryfikacja

`backend/tests/test_crm_module.py` instaluje manifest do szkicu, waliduje Blueprint, uruchamia odizolowany proces Live Preview i wykonuje CRUD wyłącznie na syntetycznych rekordach. Sprawdza też wyszukiwanie, ograniczenia relacji, unikalność/zakresy, role, bezpośrednią trasę strony i sprzątanie instancji Preview.

Ręcznego odbioru wizualnego nie wykonano, ponieważ użytkownik zastrzegł samodzielną obsługę przeglądarki.
