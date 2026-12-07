# ADR-0004: Runtime schema i egzekwowanie uprawnień

**Status:** przyjęte · **Data:** 2026-12-07

## Kontekst

Blueprint opisuje encje i pola klienta. Runtime musi przekładać ten model na
prawdziwe tabele PostgreSQL, udostępniać rekordy przez API i egzekwować RBAC po
stronie backendu. Zmiana Blueprintu nie może po cichu usuwać ani przekształcać
istniejących danych.

## Decyzja

- Runtime buduje schemat przez SQLAlchemy Core. Nazwy tabel i kolumn pochodzą z
  identyfikatorów sprawdzonych w Blueprincie, a wartości rekordów są bindami SQL.
- Automatyczna migracja tworzy tabele i może dodać nullable column bez
  ograniczeń do istniejącej tabeli. Usunięcia, zmiany typów, relacje i nowe
  ograniczenia wymagają jawnej, osobnej migracji.
- `business_studio_schema_migrations` zapisuje hash Blueprintu i czas
  zastosowania migracji.
- Każdy rekord ma `created_at`, `updated_at` i `created_by`. Zakres `own` filtruje
  odczyt, aktualizację i usuwanie po `created_by`; nie jest sprawdzany wyłącznie
  przez interfejs.
- Runtime przyjmuje `RuntimePrincipal` od uwierzytelnionej warstwy hosta przez
  dependency FastAPI. Nie ufa nagłówkom z rolą lub identyfikatorem użytkownika.
- Każde wdrożenie klienta ma własną bazę danych, zgodnie z ADR-0002.

## Konsekwencje

- Runtime nie wykonuje niejawnych, destrukcyjnych zmian schematu.
- Migracje relacji i zmian typów będą wymagać planu, kopii zapasowej oraz
  kontroli przed zastosowaniem.
- Warstwa uwierzytelniania pozostaje dostarczana przez hosta Runtime; brak
  uwierzytelnionego principal blokuje API kodem 401.

