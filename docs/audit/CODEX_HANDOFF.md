# Przekazanie do Codex — elementy audytu wymagające implementacji

**Claude nie implementuje tych elementów równolegle.** Poniższe pozycje są zarezerwowane
dla Codex. Ten dokument opisuje wymagania docelowe, a nie stan obecny. Stan ustaleń:
`docs/audit/FINDINGS_REGISTER.md`.

Poniższe wymagania SEC-02 nie są zaimplementowane ani zweryfikowane jako kompletna funkcja. Runtime ma bazową historię CRUD z Etapu 9.8, lecz nie zapewnia indywidualnej identyfikacji osób, odporności dziennika na modyfikację ani pełnego modelu sesji/tokenów opisanego poniżej.

## SEC-02 — uwierzytelnianie i autoryzacja użytkowników Runtime

**Termin:** najpóźniej w etapie 12, **przed wdrożeniem produkcyjnym u pierwszego klienta**.

**Stan obecny (z odczytu kodu):** jeden token i jeden `user_id` na rolę, zakres `own` dotyczy
całej roli, brak identyfikacji osób, brak wygasania i unieważniania tokenów
(`backend/studio/deployments.py` `_prepare_auth`, `backend/studio/deployed_runtime.py`).
Tymczasowe ograniczenie ryzyka opisano w `deploy/README.md`.

**Wymagania docelowe:**

1. Indywidualne konta użytkowników.
2. Unikalny `user_id` dla każdego użytkownika (nie dla roli).
3. RBAC i uprawnienia na poziomie użytkownika.
4. Prawidłowy zakres `own`: rekordy należą do konkretnego użytkownika, nie do całej roli.
5. Wygasanie, rotacja i unieważnianie tokenów (z możliwością unieważnienia bez wdrożenia).
6. Zarządzanie sesjami (tworzenie, wygasanie, wylogowanie, unieważnienie przy zmianie uprawnień).
7. Audyt działań: kto, co i kiedy zrobił; odporny na modyfikację przez zwykłych użytkowników.

Do rozstrzygnięcia przez właściciela produktu: sposób migracji rekordów utworzonych pod
dotychczasowymi `user_id` ról oraz model kont (lokalny czy zewnętrzny dostawca tożsamości).

## ENG-04 — trwała kolejka zadań i niezawodne wykonywanie workflow

**Termin:** etap 10.

**Stan obecny (z odczytu kodu):** harmonogram działa z gwarancją co najwyżej raz. Wiersz jest
przejmowany, zanim workflow się wykona; awaria procesu po przejęciu gubi uruchomienie,
nie ma nadrabiania zaległych (`backend/runtime/workflows.py` ok. 421-457).

**Wymagania docelowe:**

1. Trwała kolejka zadań (przeżywa restart procesu i kontenera).
2. Stany zadania: `pending`, `running`, `completed`, `failed`.
3. Kontrolowane ponawianie z exponential backoff (limit prób, jitter, rozróżnienie błędów
   przejściowych i trwałych).
4. Klucze idempotentności (idempotency keys) dla zadań i operacji.
5. Odzyskiwanie po awarii: zadania w stanie `running` po restarcie są wykrywane i wznawiane
   lub oznaczane jako `failed`.
6. Timeout wykonania i heartbeat; brak heartbeatu oznacza przejęcie zadania.
7. Obsługa zaległych uruchomień harmonogramu (polityka: nadrabiaj, pomiń lub scal).
8. Dead letter queue lub odpowiednik dla zadań, które wyczerpały ponowienia.
9. Ochrona przed wielokrotnym wykonaniem skutków operacji biznesowych przez idempotencję
   i deduplikację przy ponowieniu oraz przejęciu zadania. Nie zakładaj gwarancji
   dokładnie-jednego wykonania; zdefiniuj i testuj semantykę efektów biznesowych.

**Powiązanie z PERF-03:** workflow wykonują się dziś synchronicznie w żądaniu HTTP (do 100
zdarzeń i 500 kroków). Rekomendacją PERF-03 jest przeniesienie ciężkich workflow do kolejki
w tle (etap 10). ENG-04 i PERF-03 należy zrealizować wspólnym projektem kolejki: wykonanie
w tle z trwałymi stanami rozwiązuje oba ustalenia. Dotyczy to też semantyki ENG-01
(workflow uruchamiany po commicie, bez outboxa i ponawiania).

## Status realizacji — aktualizacja po PR #63 i #122 (2026-12-10)

- SEC-02 pozostaje otwarty i blokuje produkcję. Indywidualne konta, unikalny user_id, własność own per user, sesje, wygasanie/rotacja/unieważnianie tokenów i audyt osoby są zarezerwowane dla Codex, najpóźniej przed wdrożeniem produkcyjnym.
- PR #63 z trwałą kolejką workflow jest scalony do main; to nie zamyka ENG-04. Implementacja ma trwałe stany, dzierżawy, retry z backoff/jitter, przejęcie i klucze idempotencji dla zapisów Runtime.
- Pozostaje weryfikacja awarii i odzyskiwania running job, skutków zewnętrznych gdy provider nie deduplikuje klucza, retry operatora/audytu oraz odbiór end-to-end na aktualnym main. Nie deklarować exactly-once.
- Dokumentacja nie zastępuje implementacji ani testów. PR-y scala ręcznie właściciel repozytorium.

## SEC-02 — kolejna aktualizacja (2026-12-10)

Gałąź `codex/stage-12-sec02-auth` zawiera pierwszy backendowy przyrost migracji:
indywidualne konta Runtime, sesje cookie z CSRF, hasła scrypt, zaproszenia i jednorazowe
resetowanie haseł, limitowanie prób logowania, unieważnianie sesji i zgodnościowych
tokenów roli oraz zdarzenia bezpieczeństwa. Zmiany oczekują na testy CI i nie są jeszcze
częścią `main` ani wdrożonych Runtime.

**SEC-02 pozostaje otwarte i blokuje produkcję.** Ten przyrost nie dodaje ekranu logowania
i zarządzania kontami do Runtime UI; nie zapewnia jeszcze pełnego odbioru przepływu dla
użytkownika nietechnicznego. Stare tokeny roli nadal działają do unieważnienia, nie mają
automatycznego terminu wygaśnięcia i nie identyfikują osoby. Nie ma jeszcze procedury
przypisania istniejących rekordów ze starych `user_id` do konkretnych kont. Zakres `own`
dla nowo zalogowanych kont wykorzystuje UUID użytkownika i `created_by`, lecz rekordy
zapisane wcześniej wymagają jawnej decyzji migracyjnej. Patrz
`docs/audit/SEC-02_RUNTIME_AUTH.md` oraz tymczasowe ograniczenia w `deploy/README.md`.

Nie zamykać SEC-02 przed implementacją i weryfikacją UI logowania/zarządzania kontami,
polityki migracji starych rekordów i tokenów, pełnego audytu aktorów, testów PostgreSQL,
wygaśnięcia/rotacji/unieważniania oraz testu wdrożenia i odzyskiwania konta.
