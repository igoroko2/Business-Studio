# ADR-0008: Serwerowy PDF raportów przez ReportLab

**Status:** przyjęte (wyjątek zależności zaakceptowany przez Codex/Igora 2026-12-11) · **Data:** 2026-12-11

## Kontekst

Etap 11 wymaga PDF generowanego po stronie serwera dla raportów grupowanych i migawek harmonogramu. Wymagania Igora:

- autoryzacja, filtry i zakres `own` jak w eksporcie XLSX;
- ograniczone wejście i zużycie pamięci;
- biblioteka działająca na AMD64 i ARM64 (Raspberry Pi 5);
- bez zewnętrznej usługi;
- bez dowolnego HTML.

Python ze stdlib nie potrafi osadzić czcionki TrueType. Bez osadzonej czcionki polskie znaki (ą, ę, ł, ś, ź, ż, ć, ń) nie są dostępne w 14 czcionkach bazowych PDF.

## Decyzja

- **Biblioteka:** `reportlab==5.1.3`, licencja BSD, wheel `py3-none-any`. Zależności przechodnie: `pillow` (MIT-CMU, wheele manylinux x86_64 i aarch64) i `charset-normalizer` (MIT).
  - Alternatywa `fpdf2` (LGPL-3.0) też wymaga Pillow oraz fontTools.
  - Generatory HTML→PDF (WeasyPrint, Chromium) odpadają: przetwarzają HTML/CSS i mają ciężkie zależności systemowe.
- **Tylko canvas.** Używamy wyłącznie niskopoziomowego API `reportlab.pdfgen.canvas` (`drawString`, `drawRightString`, `line`). Nie używamy `Paragraph`, `platypus`, parsera znaczników ReportLab ani `rl_safe_eval`. Dane raportu są zawsze zwykłym tekstem. To zamyka klasę błędów znanych z parsera znaczników ReportLab (np. CVE-2023-33733).
- **Czcionka:** dołączona, niemodyfikowana `DejaVuSans.ttf` (`backend/runtime/fonts/`, licencja Bitstream Vera i zmiany DejaVu w domenie publicznej, plik `DejaVuSans-LICENSE.txt`). ReportLab osadza tylko użyty podzbiór. Nie zależymy od pakietów czcionek systemu, więc zachowanie jest takie samo w CI, Dockerze i na Windows.
- **Limity:**
  - ≤ 1000 wierszy (endpointy dają ≤ 100 grup);
  - etykiety ≤ 200 znaków, komórki ≤ 1000 znaków przed przycięciem do szerokości kolumny;
  - ≤ 50 stron, plik ≤ 5 MiB;
  - generowanie w pamięci, `invariant=1` (bez znaczników czasu i losowych ID).
- **API:** `format=pdf` na istniejących endpointach eksportu (`/analytics/{entity}/export`, `/reports/schedules/{id}/runs/{run_id}/export`). XLSX pozostaje domyślny. Ścieżka autoryzacji, `own`, filtrów i walidacji migawki jest wspólna z XLSX.
- **Testy:** `pypdf==7.3.1` (BSD) wyłącznie w `requirements-dev.txt`, do odczytu tekstu PDF w testach.

## Weryfikacja platform i zależności (2026-12-11)

- **AMD64, lokalnie:** obraz Runtime zbudowany z gałęzi PR (Python 3.12.16, użytkownik 10001). `backend/scripts/pdf_smoke.py` przechodzi zarówno zwykle, jak i z `--read-only`, `--cap-drop ALL`, `no-new-privileges` oraz `--network none`.
- **AMD64 w CI:** krok „PDF smoke test in the Runtime image” w zadaniu `runtime-image`.
- **ARM64:**
  - `pip download --platform manylinux_2_28_aarch64 --python-version 3.12` pobiera `reportlab` (py3-none-any), `pillow` i `charset-normalizer` (wheele aarch64), bez kompilacji;
  - krok „PDF smoke test ARM64” w `build-multiarch.yml` uruchamia ten sam skrypt w obrazach arm64 pod QEMU;
  - QEMU nie jest testem na fizycznym Raspberry Pi 5.
- **Audyt:** `pip-audit` dla `reportlab 5.1.3`, `pillow 13.0.0`, `charset-normalizer 3.5.3` i `pypdf 7.3.1` nie zwrócił znanych podatności. Bieżące zadanie `security-scan` raportuje wszystkie zależności z `requirements-dev.txt`.

## Konsekwencje

- Obraz Runtime i Studio rośnie o ReportLab, Pillow (natywne biblioteki obrazów) i czcionkę (ok. 0,75 MB).
- `pillow` i `charset-normalizer` nie są przypięte w `requirements.txt`; wersję wybiera pip zgodnie z wymaganiami ReportLab. Ich aktualizacje trzeba obserwować w raporcie `pip-audit`. Przypięcie (lub plik constraints) wymagałoby osobnej decyzji o polityce zależności.
- PDF obejmuje tylko tabelę grupową. Wykresy, PDF listy rekordów i porównania okresów nie są objęte.
- Znaki spoza pokrycia DejaVu Sans (np. CJK, emoji) renderują się jako puste glify.
- Akceptacja biblioteki nie oznacza zatwierdzenia PR do scalenia ani odbioru ręcznego.
