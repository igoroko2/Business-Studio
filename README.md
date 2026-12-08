# Business Studio

Platforma Low-Code do wizualnego tworzenia aplikacji CRM/ERP bez programowania każdej z nich od podstaw.

## Idea

Cała aplikacja klienta jest opisana jednym dokumentem **App Blueprint** (wersjonowany JSON).

```
Builder UI ──edytuje──▶ App Blueprint ──publikuj──▶ Runtime Engine ──▶ Aplikacja klienta
```

- **Builder** — wizualny konfigurator: Canvas, drzewo strony, panel właściwości.
- **Runtime Engine** — jedna ogólna usługa, która wczytuje Blueprint i tworzy z niego tabele, API, walidacje, uprawnienia i workflow.
- **Client Applications** — niezależne wdrożenia dla poszczególnych klientów.

Builder i Runtime używają **tej samej biblioteki komponentów i tego samego Renderera**, więc podgląd w edytorze wygląda dokładnie jak gotowa aplikacja.

## Stos technologiczny

| Część | Technologia |
|---|---|
| Backend (Studio API, Runtime) | Python 3.12, FastAPI, SQLAlchemy 2.0, PostgreSQL 16, Pydantic |
| Builder, Renderer, komponenty | TypeScript, React, Vite |
| Format Blueprintu | JSON Schema (`format_version`) |
| Wdrożenia | Docker Compose, Caddy, obrazy ARM64 |
| Jakość | ruff, pytest, vitest, GitHub Actions |

## Docelowe środowisko

Studio działa na **Raspberry Pi**, dostęp z komputera przez LAN i Tailscale.

Builder jest budowany do plików statycznych, które wystawia backend Studia — na Pi nie działa żaden serwer deweloperski Node. Buduje się go raz, na komputerze lub w CI.

## Struktura repozytorium

```
blueprint/          format App Blueprint — JSON Schema i przykłady
backend/
  core/             model Blueprintu, walidacja, migracje formatu
  studio/           API Buildera: projekty, wersje, publikacja, licencje, wdrożenia
  runtime/          silnik: schemat bazy, API rekordów, workflow, uprawnienia, licencja
  tests/
frontend/
  packages/components/   Component Library + rejestr metadanych
  packages/renderer/     Blueprint → UI (wspólny dla Canvas i Runtime)
  apps/builder/          Builder UI
  apps/runtime-ui/       interfejs aplikacji klienta
deploy/             Dockerfile i pliki Compose
docs/adr/           zapis decyzji architektonicznych
```

> **Uwaga o statusie etapów:** „gotowe” w tabeli oznacza, że historyczny PR danego etapu został scalony. Nie oznacza spełnienia wszystkich kryteriów komercyjnej gotowości. Bieżące działanie funkcji, luki i wyniki testów opisuje [ponowny audyt etapów 1–7](docs/audit/STAGES_1_7_REAUDIT.md).

## Etapy realizacji

Każdy etap to osobny Pull Request — kompletny i gotowy do rozbudowy.

| Etap | Zakres | Stan |
|---|---|---|
| 1 | Fundament projektu i architektura | gotowe (PR #1) |
| 2 | App Blueprint v1 i rejestr komponentów | gotowe (PR #2) |
| 3 | Builder UI i wizualny edytor | gotowe (PR #3) |
| 4 | Data Model Builder, Runtime Engine, uprawnienia | gotowe (PR #4) |
| 5 | Workflow Engine | gotowe (PR #5) |
| 6 | Live Preview i licencjonowanie | gotowe (PR #6) |
| 7 | Deployment Manager, wersjonowanie, kopie zapasowe | gotowe (PR #7) |
| 8 | Professional Builder & UI/UX | w toku — 8.7 testy użytkowe i odbiór |
| 9–15 | Moduły, integracje, BI, bezpieczeństwo, pilotaż, centrum klientów i dojrzałość produktu | zaplanowane |

## Workflow Engine

Blueprinty mogą wyzwalać workflow po zmianie rekordu, ręcznie lub według
interwału. Runtime interpretuje ograniczone kroki danych: warunki IF/ELSE,
zmienne, zapytania, pętle, CRUD, obsługę błędów i hostowe integracje. Limity
wykonania oraz API opisuje [dokumentacja Workflow](docs/WORKFLOWS.md).

## Praca z kodem

```bash
# backend
ruff check backend
pytest

# frontend
npm install
npm run typecheck
npm test
npm run build
```

### Ostatnia lokalna weryfikacja Etapu 8 (8.1–8.6)

| Zestaw | Wynik |
|---|---|
| Ruff | wszystkie kontrole zaliczone |
| backend (`backend/tests/`) | 185 passed, 5 skipped (wymagają PostgreSQL przez `TEST_DATABASE_URL`) |
| frontend (Vitest) | 103 passed |
| TypeScript | cztery pakiety bez diagnostyk |
| build Builder i Runtime UI | oba buildy Vite zaliczone |

Testy backendu wymagające loopback uruchomiono w lokalnym środowisku testowym. `npm` nie jest zainstalowany; Vitest, TypeScript i Vite uruchomiono bezpośrednio z `node_modules/.bin`. Nie wykonano interaktywnego odbioru w przeglądarce ani testu na fizycznym Raspberry Pi.

Obraz `deploy/Dockerfile.runtime` jest budowany przez job `runtime-image` w GitHub Actions.
Na lokalnym komputerze Docker nie jest zainstalowany.

## Dokumentacja

- [Architektura](docs/ARCHITEKTURA.md)
- [Status projektu](docs/PROJECT_STATUS.md)
- [Plan Etapu 8](docs/stages/STAGE_08.md)
- [Wdrożenia, wersjonowanie i backupy](deploy/README.md)
- [Instalacja testowa na Raspberry Pi](deploy/studio/README.md)
- [Workflow Engine](docs/WORKFLOWS.md)
- [Live Preview](docs/LIVE_PREVIEW.md)
- [Licencjonowanie Runtime](docs/LICENCJE.md)
- [Decyzje architektoniczne (ADR)](docs/adr/)
