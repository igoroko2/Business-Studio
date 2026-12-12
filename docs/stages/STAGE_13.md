# Etap 13 — Pilot Deployment & Real Business Validation

**Aktualny status (2026-12-12, `main` po PR #311):** Etap 13 nie jest rozpoczęty jako pełny pilotaż. Jest jeden syntetyczny E2E wycinek (#233) i podstawowy ręczny odbiór Buildera/CRM na Pi, ale brak pełnego zakresu pilotażu, UAT ról, wdrożenia testowego i ćwiczenia odtworzenia. Etapy 8–15 są zatwierdzone; SEC-02 blokuje produkcję i użycie prawdziwych danych, lecz nie syntetyczne prace przygotowawcze. Nie traktuj tabeli zależności jako zgody na produkcję. Stan etapów 8–12: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md); aktualne zadania: tracker #229.

## Zależności techniczne (stan na `main`)

| Bramka | Stan na `main` | Źródło |
| --- | --- | --- |
| Etap 8: Builder/Runtime akceptacja | Pi: Builder, projekty, autosave, przełączanie projektów i podstawowa trwałość po restarcie kontenera potwierdzone; pełny odbiór i wdrożenie/rollback niepotwierdzone | `STAGE_08.md` |
| Etap 9: moduły i szablony | CRM 1.4, szablon w Runtime i katalog importu są w `main`; częściowy odbiór CRM na Pi; brak pełnego wdrożeniowego UAT | `STAGE_09.md` |
| Etap 10: integracje i ENG-04 | trwała kolejka, REST, webhooki, SMTP, import idempotentny i odzyskiwanie dispatchu (#295/#299/#300/#310); brak gwarancji exactly-once i ręcznego odbioru integracji na Pi | `STAGE_10.md` |
| Etap 11: raporty | backend dostawy migawek i Designer trigger istnieją (#242/#309); Runtime UI odbiorców #269 i katalog szablonów #270 pozostają otwarte | `STAGE_11.md` |
| Etap 12: SEC-02 | **blokuje** pracę z prawdziwymi użytkownikami i danymi; nie blokuje pilotażu na danych syntetycznych; nadal wymaga realizacji i odbioru według bieżącej kolejki | `STAGE_12.md`, `docs/audit/FINDINGS_REGISTER.md` |
| Sprzęt | Ręczne smoke testy Buildera/CRM i restartu kontenera wykonane przez Igora; brak host reboot, backup restore, pełnego Live Preview oraz wdrożenia/rollbacku na Pi | [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) |

## Zakres pilotażu (dane wyłącznie syntetyczne)

CRM/ERP firmy usługowo-handlowej: klienci, kontakty, zlecenia, zadania, produkty, magazyn, oferty, dokumenty, dashboard, raporty, role (administrator, właściciel, biuro, handlowiec, magazynier, serwisant) i powiadomienia.

## Luki platformy znane przed startem (zweryfikowane w kodzie `main`)

Każdą lukę trzeba zaplanować jako zadanie platformy albo jawnie odnotować w raporcie pilotażu. Nie wolno jej obchodzić osobną aplikacją.

- **Moduły (stan bazowy 2026-12-11; ponownie sprawdzić przed implementacją):** `business.crm` ma wersje do 1.4.0; brak kompletnych referencyjnych modułów produktów/magazynu, ofert oraz zleceń serwisowych.
- **Dokumenty:** Blueprint nie ma typu pola dla plików lub załączników (`FieldType`: text, long_text, integer, decimal, boolean, date, datetime, email, phone, enum, relation, tags).
- **Powiadomienia:** brak ogólnego systemu powiadomień w aplikacji. Dostawa tekstowej migawki raportu przez workflow istnieje backendowo; konfiguracja odbiorców Runtime UI pozostaje w #269. Nie zakładaj załączników PDF/XLSX.
- **Konfiguracja modułów:** manifesty CRM mają puste `configuration`.
- **Konta użytkowników:** pełny UAT na sześciu rolach z rozróżnieniem `own` wymaga SEC-02.

## Podetapy, zadania i kryteria

### 13.0 — audyt bazowy i plan pilotażu
- Spisać procesy, role, modele danych, strony, workflow, integracje i raporty pilotażu. Każdy element ma kryterium odbioru.
- Przypisać każdą lukę z listy wyżej do: zadania platformy, obejścia konfiguracją albo ograniczenia pilotażu.
- Kryterium: plan przedstawiony Igorowi do odbioru. Odbiór planu nie blokuje dalszych prac na danych syntetycznych.

### 13.1 — budowa pilotażu przez Business Studio
- Budowa wyłącznie przez Builder: moduły, szablony, Canvas, model danych, workflow, motyw, Integration Hub i Report Builder.
- Dziennik każdej konieczności ręcznego kodowania lub edycji JSON (co, dlaczego, ile czasu).
- E2E (headless, Agent B): scenariusz budowy pilotażu jako rozszerzenie `e2e/mini-crm-full-flow.spec.ts` na nowe encje i role.
- Kryterium: pilotaż zbudowany bez edycji Blueprintu ręcznie albo każda edycja udokumentowana jako luka.

#### Postęp 13.1 (2026-12-11): pierwszy wycinek pilotażu w E2E

`e2e/pilot-service-build.spec.ts`, headless, dane syntetyczne. Uzupełnia `mini-crm-full-flow.spec.ts` (osobny plik zamiast rozbudowy, bo startuje z szablonu CRM, a nie z pustego projektu). Całość przez Builder:
- projekt z szablonu „CRM dla firmy usługowej”;
- encje „Produkt” (cena dziesiętna i stan magazynowy, minimum 0) i „Zlecenie serwisowe” (relacje do firmy i produktu, status z listy wyboru);
- workflow „Po utworzeniu rekordu” dla zlecenia tworzy aktywność CRM dla firmy ze zlecenia (wartość z danych wyzwalacza);
- strony „Magazyn” i „Zlecenia serwisowe” z formularzem i tabelą;
- role „Magazynier” i „Serwisant”, rozszerzenie roli szablonu „CRM — kierownik”;
- zapis i ponowne otwarcie projektu, potem Live Preview: dodawanie rekordów, utworzona aktywność i uprawnienia obu ról.

Dziennik luk z tego wycinka:
- **Ręczna edycja JSON ani kod nie były potrzebne.**
- Szablon CRM nie ma roli administratora; Live Preview startuje jako „CRM — kierownik”.
- Role szablonu mają jawną listę stron i uprawnień, więc strony i encje dodane później są dla nich niewidoczne. Trzeba je nadać w „Uprawnieniach” (Builder, bez JSON). Do decyzji: czy to zamierzone, czy szablon powinien mieć rolę administratora.

Poza zakresem tego wycinka (otwarte):
- oferty, dokumenty (brak typu pola dla plików), ruchy magazynowe, pulpit i raporty pilotażu, motyw i widok mobilny;
- pozostałe role pilotażu (właściciel, biuro, handlowiec) oraz zakres `own` (SEC-02);
- ręczny odbiór przez Igora.

### 13.2 — UAT ról i scenariuszy błędów
- Scenariusze dla każdej z sześciu ról, uprawnienia (odczyt, zapis, `own`), widok mobilny i scenariusze błędów (walidacja, brak dostępu, błąd integracji, ponowienie workflow).
- E2E tylko w zakresie możliwym w Preview. Zakres `own` między rolami wymaga SEC-02.
- **Ręczny UAT wykonuje Igor**; agent przygotowuje listę kroków i oczekiwanych wyników.
- Kryterium: protokół UAT z wynikiem każdego scenariusza.

### 13.3 — test wdrożenia, aktualizacji i rollbacku
- Wdrożenie: wydanie, środowisko, baza, migracje, Runtime, licencja, health check, backup, odtworzenie.
- Aktualizacja: nowe pole, widok, workflow, wersja modułu, migracja; zachowanie danych i konfiguracji; rollback aplikacji oddzielony od odtworzenia danych.
- Środowisko: prawdziwy Docker (nie tylko symulacja Deployment Managera). **Test na fizycznym Pi wykonuje Igor.**
- Kryterium: zapis każdego kroku z wynikiem; brak utraty danych po aktualizacji i rollbacku.

### 13.4 — test licencji w izolacji
- Stany z `backend/runtime/licensing.py`: aktywna, przypomnienie (14 dni), tylko do odczytu, odnowienie.
- Czas sterowany wyłącznie w izolowanym środowisku testowym, nigdy przez zmianę zegara produkcji.
- Kryterium: blokada zapisu przez API, formularze, workflow, integracje, import, scheduler i moduły; odczyt danych zachowany.

### 13.5 — dokumentacja klienta i pomiary
- Dokumentacja klienta: logowanie, obsługa, funkcje, role, administracja, backup, zgłoszenia.
- Pomiary: czas budowy, operacje ręczne, braki, zmiany kodu, ergonomia, wydajność, stabilność, koszt utrzymania.
- Plan realnego wdrożenia: odbiór, ochrona danych, licencje, wsparcie, awarie.
- Kryterium: raport pilotażu z uczciwym opisem środowiska testów.

## Kryterium akceptacji Etapu 13 (z roadmapy)

Pilotaż zbudowany przez platformę, niezależnie wdrażalny, aktualizowalny, licencjonowany, monitorowany i odtwarzalny; braki udokumentowane; brak krytycznych blokad.

## Czego nie robić

- Bez wdrożenia produkcyjnego i bez importu realnych danych klientów bez zgody.
- Bez zmiany zegara produkcji przy testach licencji.
- Bez obchodzenia luk platformy osobną aplikacją.
