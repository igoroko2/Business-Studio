# ADR-0005: Osobny rejestr szkiców Buildera

**Status:** przyjęte · **Data:** 2026-12-08

## Problem

Builder dotąd trzymał edytowany Blueprint wyłącznie w pamięci. Potrzebne jest trwałe zapisywanie wielu projektów, autosave, historia i ochrona przed równoległym nadpisaniem, bez łączenia danych klientów z konfiguracją Studio.

## Decyzja

Szkice i ich rewizje przechowujemy w lokalnym SQLite zarządzanym przez `ProjectStore`. Ścieżkę wskazuje `BUSINESS_STUDIO_PROJECTS_DB` albo `BUSINESS_STUDIO_DATA_ROOT`; domyślnie używamy `~/.business-studio/projects.sqlite3`. Kontener testowy montuje trwały `/var/lib/business-studio`.

Każdy zapis zmienia numer rewizji. Rewizje są niezmienne; przywracanie zapisuje treść starej rewizji jako nową. Oczekiwana rewizja blokuje zapis na podstawie nieaktualnych danych. Archiwizacja jest odwracalna i nie kasuje Blueprintu.

## Konsekwencje

- PostgreSQL pozostaje bazą danych aplikacji klientów. SQLite służy wyłącznie metadanym i Blueprintom Buildera oraz małym rejestrom operacyjnym Studio.
- Wydania publikowane i wdrożenia pozostają pod kontrolą istniejącego Deployment Managera.
- Dane Studio muszą zostać ujęte w procedurach backupu i odtwarzania; trwały wolumen sam w sobie nie jest kopią zapasową.
- API projektów korzysta na razie z tego samego ograniczenia sieciowego co Builder. Przed wystawieniem poza zaufaną sieć wymaga uwierzytelniania i autoryzacji.
- Schemat rejestru ma numer `PRAGMA user_version`; przyszłe zmiany wymagają migracji w przód i testów.
