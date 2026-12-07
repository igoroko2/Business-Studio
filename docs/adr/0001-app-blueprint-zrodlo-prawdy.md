# ADR-0001: App Blueprint jako jedyne źródło prawdy

**Status:** przyjęte · **Data:** 2026-12-07

## Problem

Jak opisać aplikację klienta tak, żeby dała się edytować wizualnie i uruchomić bez pisania kodu dla każdego klienta osobno?

## Rozważane opcje

1. **Generator kodu** — Builder tworzy pliki Pythona i TypeScriptu, które potem się buduje.
2. **Blueprint interpretowany w czasie działania** — jeden silnik wczytuje JSON i wykonuje go.
3. **Konfiguracja gotowej aplikacji** — jak CCRM: przełączanie modułów i nazw.

## Decyzja

Opcja 2. Aplikacja jest w całości opisana dokumentem **App Blueprint** (wersjonowany JSON). Runtime Engine to interpreter, nie generator.

## Dlaczego

- Generowany kod trzeba ręcznie poprawiać, a wtedy Builder i kod się rozjeżdżają i nie da się już wrócić do edycji wizualnej.
- Jeden silnik dla wszystkich klientów oznacza, że poprawka błędu trafia do wszystkich naraz.
- Konfiguracja gotowej aplikacji nie jest Low-Code. Nie powstanie z niej aplikacja o innej strukturze danych.

## Konsekwencje

- Jeśli czegoś nie da się zapisać w Blueprincie, to nie da się tego zbudować w Builderze. Format musi być przemyślany i rozszerzalny.
- Blueprint potrzebuje `format_version` i migracji między wersjami formatu.
- Runtime jest wolniejszy niż kod kompilowany pod konkretny przypadek. Przy aplikacjach CRM/ERP to nie ma znaczenia.
- Potrzebna jest ucieczka awaryjna na później: miejsce na własny kod dla przypadków, których Blueprint nie obejmuje.
