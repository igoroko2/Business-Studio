# ADR-0006: Deklaratywny rejestr modułów

**Status:** przyjęte · **Data:** 2026-12-09

## Kontekst

Business Studio ma składać indywidualne aplikacje z wersjonowanych modułów, zachowując App Blueprint jako źródło prawdy i wspólny interpreter Runtime. Moduły muszą działać niezależnie od CCRM i Smart Home Registry, a ich katalog nie może stać się mechanizmem uruchamiania niezweryfikowanego kodu.

## Decyzja

- Moduł opisuje ścisły manifest JSON w wersji schematu. Nie ma `entrypoint`, skryptów, kodu Pythona, SQL ani pobierania paczek w czasie działania.
- Manifest zawiera namespaced ID, SemVer, zgodność Runtime, dokładne wersje zależności, deklaratywne pola konfiguracji, API CRUD opisane przez encje, wymagane możliwości Runtime i wkład do istniejących sekcji Blueprintu.
- Wkłady łączone są sprawdzane tym samym walidatorem co aplikacje. Plan zależności jest deterministyczny, wykrywa brakujące moduły, cykle i konflikt pinów.
- Wartości konfiguracji są typowane i ograniczone. Sekrety i poświadczenia nie należą do konfiguracji modułu ani Blueprintu.
- Studio odczytuje maksymalnie 256 manifestów, każdy do 1 MiB, wyłącznie z dołączonego katalogu `backend/studio/module_manifests`. Duplikaty kluczy JSON i dowiązania symboliczne są odrzucane. Katalog nie jest źródłem rozszerzeń użytkownika i nie wykonuje plików.
- API `GET /api/modules` i podgląd planu są tylko do odczytu. Nie instalują modułu ani nie zmieniają Blueprintu, bazy czy danych.
- Migrowanie schematu nadal podlega wersjonowanemu Blueprintowi i istniejącemu mechanizmowi Runtime. Moduł nie dostarcza własnych poleceń migracyjnych.

## Konsekwencje

- Moduł nie może dodawać zachowania, którego nie obsługują obecne komponenty, Blueprint, API i Workflow Engine. Nowe możliwości wymagają jawnej zmiany Business Studio oraz testów.
- Katalog pozostaje pusty, dopóki repozytorium nie zawiera kompletnego, zweryfikowanego modułu. API nie zwraca przykładowych atrap.
- Rejestr i plan instalacji są pierwszym podetapem Etapu 9. Instalacja, konfiguracja projektu, aktywacja, aktualizacja, dezaktywacja, usuwanie i pinowanie wersji w wydaniu wymagają osobnego trwałego cyklu życia.
- Przed integracją z Builderem należy zaprojektować transakcyjne łączenie wkładu z projektem oraz ochronę zmian własnych klienta.

## Odrzucone rozwiązania

- Ładowanie modułów przez dynamiczny import Pythona lub plugin entry points.
- Skrypty SQL albo dowolne migracje wykonywane z manifestu.
- Zakresy wersji zależności rozstrzygane automatycznie podczas wdrożenia.
- Traktowanie przycisku „instaluj” jako instalacji bez trwałego rejestru, podglądu zmian i walidacji Blueprintu.
