# Etap 14 — Client Management Center

**Aktualny status (2026-12-12, `main` po PR #311):** Etap 14 nie jest rozpoczęty; nie ma implementacji Client Management Center. Zakres w tym pliku pozostaje propozycją roadmapy zależną od wyników Etapu 13. Etapy 8–15 są zatwierdzone do realizacji, ale wdrożenie produkcyjne, dane klientów, nieodwracalne operacje, nowe koszty i duże decyzje architektoniczne nadal wymagają zgody Igora. Aktualny status projektu: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md).

Client Management Center to centralny panel firmy Igora, nie panel użytkowników klientów. Zasada nadrzędna: **awaria centrum nie może zatrzymać żadnej instalacji klienta**.

## Elementy istniejące, na których Etap 14 się opiera

- Offline'owa weryfikacja licencji Ed25519 w Runtime (`backend/runtime/licensing.py`) i osobne narzędzie wydawcy (`tools/license_issuer`). Runtime nie potrzebuje sieci do weryfikacji.
- Rejestr wydań i Deployment Manager (`backend/studio/deployments.py`), health check i rollback (Etap 8 i 12).
- Backup i DR katalogu danych (`tools/data_root_backup`, Etap 12).

## Decyzje architektoniczne do podjęcia (wymagają zgody Igora jako duże decyzje architektoniczne)

- Model zaufania zdalnego zarządzania (uwierzytelnienie instalacji, podpis poleceń, ochrona przed replay) wymaga decyzji architektonicznej i ADR.
- Zakres telemetrii: tylko dane techniczne, bez danych biznesowych. Lista pól jest częścią decyzji o przepływie danych klientów.
- Gdzie działa centrum (osobna instalacja, nie Studio klienta) i jak jest backupowane.

## Podetapy, zadania i kryteria

### 14.1 — Client Registry i Installation Registry
- Rejestr klientów: ID, nazwa, kontakt, status, projekty, aplikacje, instalacje, licencje, umowy, historia, notatki.
- Rejestr instalacji: ID, klient, aplikacja, środowisko, adres, wersje Runtime/Blueprintu/modułów, status, daty wdrożenia i aktualizacji, licencja, backup, ostatni kontakt, zasoby.
- Kryterium: CRUD z audytem zmian; dane syntetyczne w testach; brak sekretów w rejestrze.

### 14.2 — License Center
- Tworzenie, przypisanie, termin, przedłużenie, odnowienie, kontrolowane unieważnienie, historia, przypomnienia, eksport administracyjny.
- Podpisywanie licencji zostaje poza serwerem centrum albo za jawnie zatwierdzonym modelem ochrony klucza.
- Kryterium: licencja wydana w centrum weryfikuje się w Runtime offline; niedostępność centrum nie zmienia statusu ważnej licencji.

### 14.3 — Fleet Monitoring
- Dostępność, status, wersje, błędy, backupy, licencje, zasoby, aktualizacje.
- Tylko niezbędna telemetria; bez automatycznego przesyłania danych biznesowych.
- Kryterium: test izolacji pokazujący, że raport instalacji nie zawiera rekordów biznesowych.

### 14.4 — Remote Management i Update Center
- Uwierzytelnienie instalacji, szyfrowanie, ograniczone uprawnienia, podpisane polecenia, audyt, wygasanie, ochrona przed replay, odłączenie. Bez terminala i bez dowolnych poleceń.
- Update Center: wersje, kompatybilność, planowanie, wybór instalacji, backup przed aktualizacją, zatwierdzenie, wdrożenie, monitoring, rollback; aktualizacje etapowe.
- Kryterium: testy odrzucenia powtórzonego, przeterminowanego i niepodpisanego polecenia; rollback po nieudanej aktualizacji etapowej.

### 14.5 — Support Center i Commercial Management
- Zgłoszenia: priorytety, statusy, przypisania, historia, notatki, powiązane instalacje; pakiety diagnostyczne bez zbędnych danych poufnych.
- Terminy licencji, odnowienia, zakres wdrożenia, pakiety utrzymania, usługi, rozliczenia i przypomnienia; bez pełnej księgowości.
- Kryterium: pakiet diagnostyczny przechodzi test maskowania sekretów i danych osobowych.

### 14.6 — dashboard właściciela (UI, Agent B)
- Klienci, aplikacje, instalacje, licencje aktywne i wygasające, niedostępne instalacje, aktualizacje, zgłoszenia, nieudane backupy, ostatnie wdrożenia.
- Wspólny Design System; E2E headless na danych syntetycznych.
- Kryterium: każdy kafelek ma źródło danych z API centrum i test E2E stanu pustego, błędu i danych.

## Kryterium akceptacji Etapu 14 (z roadmapy)

Zarządzanie wieloma niezależnymi instalacjami; awaria centrum nie zatrzymuje aplikacji klientów.

## Czego nie robić

- Bez zdalnego terminala i wykonywania arbitralnych poleceń.
- Bez przesyłania danych biznesowych klientów do centrum.
- Bez prawdziwych danych klientów w testach.
