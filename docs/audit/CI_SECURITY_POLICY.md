# Polityka bezpieczeństwa CI (OPS-03)

> **Status wdrożenia do ponownej weryfikacji:** opis poniżej odzwierciedla konfigurację po PR #27. Przed zmianą CI sprawdź aktualne workflow, ich uprawnienia, pinowane SHA, timeouty, lockfile i wyniki skanerów; ten dokument nie dowodzi, że konfiguracja nadal odpowiada kodowi.

Stan: **tryb raportowania**. Docelowo: **blokowanie nowych podatności HIGH/CRITICAL**.

## 1. Stan obecny (po tym PR)

- Job `security-scan` w `.github/workflows/ci.yml` uruchamia przypięty `pip-audit==2.10.1` dla zależności z `requirements-dev.txt` oraz `npm audit` dla wszystkich poziomów z repozytoryjnego `package-lock.json`.
- Znaleziska **nie blokują** CI. Są zapisywane w podsumowaniu jobu (`$GITHUB_STEP_SUMMARY`) i w artefakcie `security-scan-reports` (30 dni).
- **Awaria samego narzędzia** (brak lub nieczytelny raport JSON) kończy job błędem. Kod wyjścia oznaczający znalezione podatności jest jawnie przechwytywany wyłącznie po zapisaniu poprawnego JSON, aby tryb raportowania nie blokował CI; nie używamy bezwarunkowego continue-on-error.
- Wszystkie akcje są przypięte do pełnych SHA z komentarzem `# vX`. Każdy job ma `timeout-minutes`. Uprawnienia: `contents: read` na poziomie workflow.
- Używamy tylko darmowych narzędzi (pip-audit, npm audit). Nic nie zależy od płatnych usług, więc te same kroki można uruchomić lokalnie lub na własnym runnerze.

## 2. Stan zależności

- **npm**: `package-lock.json` jest wersjonowany. CI i oba obrazy budują frontend poleceniem `npm ci`, więc instalują dokładne wersje bez modyfikowania lockfile. `npm audit` skanuje ten sam lockfile.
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

1. **Etap 1 (PR #22)**: dodano skanery raportujące do podsumowania i artefaktu; ten tryb nadal obowiązuje.
2. **Etap 2 (ten follow-up)**: sklasyfikowano bazowe advisories, zaktualizowano vite, vitest i plugin React, dodano package-lock.json, a CI i obrazy przeszły na npm ci. Skan na aktualnych wersjach wykazał zero podatności npm i pip-audit.
3. **Etap 3 (przyszły)**: po co najmniej dwóch kolejnych przebiegach CI bez niesklasyfikowanych HIGH/CRITICAL zdecydować o blokowaniu nowych znalezisk (po odjęciu aktywnych wyjątków) i dodać security-scan do wymaganych sprawdzeń gałęzi main. Skanery pozostają raportujące do jawnej zmiany tej polityki.
4. **Etap 4 (przyszły)**: automatycznie sprawdzać daty wygaśnięcia wyjątków w CI.

Kryterium przejścia do etapu 3: dwa kolejne przebiegi CI na lockfile z repozytorium bez niesklasyfikowanych znalezisk HIGH/CRITICAL.

## 7. Lokalne CI/CD w przyszłości

Kroki skanerów to zwykłe polecenia (`pip-audit`, `npm audit`), bez usług płatnych i bez integracji zależnych od GitHub poza uruchomieniem. Można je przenieść do skryptu w `tools/` lub na własny runner (np. act, Gitea Actions) bez zmiany polityki.

## 8. Poza zakresem tego PR

Skanowanie sekretów i obrazów kontenerów (wymienione w OPS-03) nie jest wdrożone. Do rozważenia w osobnym kroku z darmowymi narzędziami (np. gitleaks, Trivy).
