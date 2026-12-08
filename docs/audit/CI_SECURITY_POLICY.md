# Polityka bezpieczeństwa CI (OPS-03)

Stan: **tryb raportowania**. Docelowo: **blokowanie nowych podatności HIGH/CRITICAL**.

## 1. Stan obecny (po tym PR)

- Job `security-scan` w `.github/workflows/ci.yml` uruchamia `pip-audit` (zależności Pythona z `requirements-dev.txt`) oraz `npm audit --audit-level=high` (zależności npm).
- Znaleziska **nie blokują** CI. Są zapisywane w podsumowaniu jobu (`$GITHUB_STEP_SUMMARY`) i w artefakcie `security-scan-reports` (30 dni).
- **Awaria samego narzędzia** (brak lub nieczytelny raport JSON) kończy job błędem. Nie ma bezwarunkowego `continue-on-error`.
- Wszystkie akcje są przypięte do pełnych SHA z komentarzem `# vX`. Każdy job ma `timeout-minutes`. Uprawnienia: `contents: read` na poziomie workflow.
- Używamy tylko darmowych narzędzi (pip-audit, npm audit). Nic nie zależy od płatnych usług, więc te same kroki można uruchomić lokalnie lub na własnym runnerze.

## 2. Stan zależności

- **npm**: w repozytorium **nie ma `package-lock.json`**, dlatego CI używa `npm install`, a nie `npm ci`. Skan npm generuje lockfile tylko na runnerze (`--package-lock-only --ignore-scripts`). Wersje w `package.json` są przypięte dokładnie, ale zależności pośrednie nie są. Zalecenie: dodać `package-lock.json` do repozytorium (osobny PR) i przejść na `npm ci`.
- **Python**: `requirements.txt` ma wersje przypięte (`==`) dla `fastapi`, `uvicorn`, `SQLAlchemy`, `psycopg`; zakresy dla `pydantic`, `jsonschema`, `cryptography`. `requirements-dev.txt`: `ruff==` przypięty, `pytest` i `httpx` w zakresach. Niczego nie przepinano. Brak pliku z hashami ani lockfile Pythona.

## 3. Polityka docelowa

1. Nowa podatność **HIGH lub CRITICAL** w zależnościach **blokuje merge** do `main`, chyba że ma aktywny wyjątek (pkt 4).
2. Podatności niższych wag są raportowane i przeglądane co miesiąc.
3. Każda wykryta podatność musi zostać **sklasyfikowana i opisana** (wymóg, pkt 5), zanim skaner zacznie blokować.
4. Wyjątki są jawne, uzasadnione i czasowe.

## 4. Wyjątki (rejestr)

Każdy wpis ma komplet pól. Wyjątek bez daty wygaśnięcia jest nieważny. Maksymalny czas: 90 dni, z możliwością odnowienia po ponownym uzasadnieniu.

| ID | Pakiet | Uzasadnienie | Właściciel | Data wygaśnięcia |
|---|---|---|---|---|
| _(brak wyjątków)_ | | | | |

Po wygaśnięciu wpis jest usuwany, a skaner znów blokuje daną podatność.

## 5. Klasyfikacja i opis znalezisk

Dla każdej wykrytej podatności zapisujemy:

- ID (CVE/GHSA/PYSEC), pakiet, wersja, wersja z poprawką,
- waga według skanera i **ocena własna** (czy podatny kod jest używany, czy dotyczy nas ścieżka ataku),
- decyzja: **napraw** (aktualizacja), **wyjątek** (pkt 4) albo **fałszywy alarm** (z uzasadnieniem),
- właściciel i termin.

Opisy trafiają do `docs/audit/` (lub osobnego pliku klasyfikacji) i są linkowane z PR.

## 6. Plan przejścia: raportowanie → blokowanie

1. **Etap 1 (ten PR)**: skanery w trybie raportowania, raporty w artefaktach.
2. **Etap 2**: przejrzeć pierwsze raporty z CI, sklasyfikować każde znalezisko HIGH/CRITICAL (pkt 5), naprawić lub wpisać wyjątki. Dodać `package-lock.json` i zmienić `npm install` na `npm ci`.
3. **Etap 3**: gdy brak niesklasyfikowanych HIGH/CRITICAL, zmienić krok skanera tak, by kod wyjścia znalezisk (po odjęciu aktywnych wyjątków) kończył job błędem. Dodać `security-scan` do wymaganych sprawdzeń gałęzi `main`.
4. **Etap 4**: automatyczne sprawdzanie dat wygaśnięcia wyjątków w CI.

Kryterium przejścia do etapu 3: raport z kolejnych dwóch przebiegów CI bez niesklasyfikowanych znalezisk HIGH/CRITICAL.

## 7. Lokalne CI/CD w przyszłości

Kroki skanerów to zwykłe polecenia (`pip-audit`, `npm audit`), bez usług płatnych i bez integracji zależnych od GitHub poza uruchomieniem. Można je przenieść do skryptu w `tools/` lub na własny runner (np. act, Gitea Actions) bez zmiany polityki.

## 8. Poza zakresem tego PR

Skanowanie sekretów i obrazów kontenerów (wymienione w OPS-03) nie jest wdrożone. Do rozważenia w osobnym kroku z darmowymi narzędziami (np. gitleaks, Trivy).
