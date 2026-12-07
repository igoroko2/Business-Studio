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

## Etapy realizacji

Każdy etap to osobny Pull Request — kompletny i gotowy do rozbudowy.

| Etap | Zakres | Stan |
|---|---|---|
| 1 | Fundament projektu i architektura | gotowe (PR #1) |
| 2 | App Blueprint v1 i rejestr komponentów | gotowe (PR #2) |
| 3 | Builder UI i wizualny edytor | gotowe (PR #3) |
| 4 | Data Model Builder, Runtime Engine, uprawnienia | — |
| 5 | Workflow Engine | — |
| 6 | Live Preview i licencjonowanie | — |
| 7 | Deployment Manager, wersjonowanie, kopie zapasowe | — |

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

### Stan testów

Testy są napisane, ale **nie zostały jeszcze uruchomione** — limit GitHub Actions
na koncie się skończył, a na komputerze deweloperskim obowiązuje zasada braku
instalacji bibliotek. CI w `.github/workflows/ci.yml` jest gotowe i wykona je,
gdy limit wróci.

Dopóki to nie nastąpi, kod należy traktować jako niezweryfikowany uruchomieniem.
Sprawdzone zostało tylko parsowanie plików (`python -m py_compile`, `json.load`).

| Zestaw | Liczba testów | Uruchomione |
|---|---|---|
| backend (`backend/tests/`) | 44 | nie |
| frontend (`frontend/**/*.test.ts`) | 54 | nie |

## Dokumentacja

- [Architektura](docs/ARCHITEKTURA.md)
- [Decyzje architektoniczne (ADR)](docs/adr/)
