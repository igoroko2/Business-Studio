# ADR-0003: Builder w React i TypeScript, budowany do plików statycznych

**Status:** przyjęte · **Data:** 2026-12-07

## Problem

Istniejące systemy (Smart Home Registry, CCRM) używają Jinja2 i czystego JavaScriptu. Czy Builder ma trzymać się tego stosu?

Dodatkowe ograniczenie: Studio ma działać na Raspberry Pi.

## Decyzja

Builder, Renderer i biblioteka komponentów powstają w **TypeScripcie i React** (budowane przez Vite). Backend zostaje w Pythonie i FastAPI.

Frontend jest budowany do **plików statycznych wystawianych przez backend Studia**. Na Raspberry Pi nie działa żaden serwer deweloperski Node — budowanie odbywa się na komputerze albo w CI.

## Dlaczego React i TypeScript

- Wizualny edytor to stan złożony: zaznaczenie, przeciąganie, cofanie zmian, drzewo komponentów, podgląd na żywo. W czystym JavaScripcie szybko staje się nie do utrzymania.
- Ten sam Renderer działa w Canvas i w aplikacji klienta. W Jinja2 oznaczałoby to dwie oddzielne implementacje każdego komponentu.
- Rejestr komponentów ze schematami właściwości potrzebuje typów, żeby panel właściwości dał się generować bezpiecznie.

## Dlaczego pliki statyczne

- Pi obsługuje wtedy tylko Pythona — mniej pamięci, mniej procesów, prostsze uruchamianie.
- Dostęp z komputera przez LAN i Tailscale nie wymaga niczego poza przeglądarką.
- Jedna usługa do wystawienia zamiast dwóch.

## Konsekwencje

- Repozytorium ma dwa stosy i dwa zestawy narzędzi jakości (ruff i pytest, vitest i tsc).
- Zmiana we frontendzie wymaga przebudowy przed wdrożeniem na Pi. CI musi budować obrazy ARM64.
- Nie da się edytować frontendu bezpośrednio na Pi. To zamierzone.
- Aplikacje klientów też dostają interfejs w React (`apps/runtime-ui`), a nie szablony serwerowe.
