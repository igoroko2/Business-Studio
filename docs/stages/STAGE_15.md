# Etap 15 — Product Maturity & Continuous Improvement

**Aktualny status (2026-12-12, `main` po PR #311):** Etap 15 nie jest rozpoczęty jako etap produktowy. W repozytorium istnieją wcześniejsze audyty i dokumentacja, ale brakuje pełnego audytu etapów 1–14, utrzymywanego rejestru długu, końcowego raportu dojrzałości i kompletnego procesu wydań. Ten plik jest kryteriami przyszłej pracy, nie zleceniem przebudowy. Etapy 8–15 są zatwierdzone; produkcja, dane klientów, nieodwracalne operacje, nowe koszty i duże decyzje architektoniczne wymagają zgody Igora. Aktualny status projektu: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md).

## Podetapy, zadania i kryteria

### 15.1 — audyt etapów 1–14 i rejestr długu technicznego
- Audyt: architektura, kod, dokumentacja, UX, wydajność, bezpieczeństwo, moduły, integracje, raporty, wdrożenia, licencje, utrzymanie, testy.
- Punkt wyjścia: `docs/audit/` (m.in. `FINDINGS_REGISTER.md`, `CODE_QUALITY.md`, `PERFORMANCE_AUDIT.md`).
- Rejestr długu `TECHNICAL_DEBT.md`: opis, wpływ, ryzyko, priorytet, koszt względny, rozwiązanie. Bez refaktoringu bez uzasadnienia.
- Kryterium: każda pozycja ma właściciela i priorytet.

### 15.2 — komponenty według potrzeb pilotażu
- Kandydaci z roadmapy: zaawansowane tabele, Kanban, kalendarz, harmonogram, Gantt, formularze wieloetapowe, kreatory, mapy, galerie, dokumenty.
- Stan `main`: katalog komponentów ma m.in. tabelę, formularz, wykres, wskaźnik, raport, filtry, przycisk i kontener; brak Kanbanu, kalendarza i załączników. Blueprint nie ma typu pola dla plików.
- Kolejność wynika z luk raportu pilotażu (Etap 13), nie z listy.
- Kryterium dla każdego komponentu: kontrakt w katalogu Blueprintu, walidacja backendu, renderer, Inspector, Vitest i E2E.

### 15.3 — mobile i PWA
- Responsywność, dotyk, instalacja, aparat, zdjęcia, skanowanie, powiadomienia.
- Offline tylko z bezpieczną synchronizacją i rozwiązywaniem konfliktów (wymaga ADR).
- Kryterium: E2E na emulowanych urządzeniach oraz ręczny test na telefonie wykonany przez Igora.

### 15.4 — opcjonalny Module SDK
- Kontrakty, manifesty, dokumentacja, przykładowy moduł, kompatybilność, walidacja, wersjonowanie, rejestracja, bezpieczeństwo.
- Bez wykonywalnych hooków i niezweryfikowanych rozszerzeń (zgodnie z ADR-0006).
- Opcjonalne: realizować, gdy pilotaż lub kolejne wdrożenia pokażą potrzebę własnych modułów.

### 15.5 — opcjonalny AI Assistant
- Propozycje Blueprintu, modeli, formularzy, dashboardów, workflow; diagnostyka, dokumentacja, pomoc.
- Bez samodzielnych wdrożeń, działań destrukcyjnych, omijania uprawnień, dowolnego kodu i przekazywania danych poufnych bez zgody. Każda propozycja przechodzi walidację Blueprintu; platforma działa bez AI.
- Wymaga zgody Igora: nowe koszty (model AI) i przekazywanie danych do zewnętrznej usługi.

### 15.6 — skalowalność i internacjonalizacja
- Pomiary na Raspberry Pi (wykonuje Igor), ścieżka migracji na PC/serwer/VPS/Docker, rozdzielenie bazy, workerów i Runtime tylko z uzasadnieniem pomiarowym.
- Polski i angielski: daty, strefy, waluty, liczby, dokumenty; osobne tłumaczenia Buildera i aplikacji.
- Kryterium: raport pomiarów z opisem sprzętu; testy formatów dla obu języków.

### 15.7 — dokumentacja i release management
- Dokumentacja: architektura, instalacja, konfiguracja, Builder, Runtime, Blueprint, moduły, integracje, API, wdrożenia, licencje, backup, bezpieczeństwo, awarie, aktualizacje, rozszerzenia. Bez duplikowania istniejących plików w `docs/`.
- Release management: SemVer, changelog, `RELEASE_NOTES.md`, migracje, testy regresji, kompatybilność, wydania stabilne i testowe, tagi, wycofywanie wadliwych wydań.
- Kryterium: nowa sesja AI lub nowy członek zespołu odtwarza instalację i wydanie wyłącznie z dokumentacji.

## Kryterium akceptacji Etapu 15 (z roadmapy)

Stabilny, udokumentowany produkt umożliwia tworzenie, ponowne użycie modułów, testowanie, publikowanie, wdrażanie, licencjonowanie, aktualizowanie, monitoring, backup, odtwarzanie i utrzymanie wielu klientów bez ciągłej przebudowy.
