# ADR-0002: Dane klientów w generowanych tabelach PostgreSQL

**Status:** przyjęte · **Data:** 2026-12-07

## Problem

Gdzie trzymać dane aplikacji klienta, jeśli jej model danych powstaje dopiero w Builderze?

## Rozważane opcje

1. **Uniwersalne tabele z JSONB** — jedna tabela `records` z kolumną JSONB na pola.
2. **Prawdziwe tabele generowane z modelu** — każda encja dostaje własną tabelę z kolumnami.

## Decyzja

Opcja 2. Model danych z Blueprintu jest przekładany na schemat PostgreSQL. Runtime liczy różnicę między wersjami modelu i wykonuje migracje.

## Dlaczego

- Klucze obce i ograniczenia pilnuje baza, nie kod aplikacji.
- Indeksy działają normalnie, zapytania są szybkie przy dużej liczbie rekordów.
- Raporty i analizy to zwykły SQL. Przy JSONB każde zapytanie jest kłopotliwe.
- Kopie zapasowe i odtwarzanie przez `pg_dump` działają bez obejść.

## Konsekwencje

- **Zmiana modelu wymaga migracji.** To główny koszt tej decyzji, dlatego migracje są wbudowane w Runtime, a nie robione ręcznie.
- Niektóre zmiany są nieodwracalne lub ryzykowne (usunięcie pola, zmiana typu). Builder musi ostrzegać przed publikacją.
- Każdy klient ma własną bazę. Nie mieszamy danych klientów w jednym schemacie.
- Migracje wymagają testów na kopii danych przed wdrożeniem.

## Wzorzec

Mechanizm migracji przejmujemy ze Smart Home Registry: ponumerowane kroki, rejestr wykonanych migracji w bazie, sumy kontrolne SHA-256 (`migrations/`, `crm_schema_migrations`). Różnica: u nas kroki powstają automatycznie z różnicy modeli, a nie są pisane ręcznie.
