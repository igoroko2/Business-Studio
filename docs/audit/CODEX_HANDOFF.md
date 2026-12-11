# Przekazanie do Codex — elementy audytu wymagające implementacji

**Claude nie implementuje tych elementów równolegle.** Poniższe pozycje są zarezerwowane
dla Codex. Ten dokument opisuje wymagania docelowe, a nie stan obecny. Stan ustaleń:
`docs/audit/FINDINGS_REGISTER.md`.

SEC-02 jest częściowo zaimplementowane, ale nie jest odebrane jako kompletna funkcja. Runtime ma indywidualne konta, sesje, interfejs zarządzania, historię CRUD oraz wyjątki uprawnień dla kont dodane w bieżącym rozszerzeniu. Nadal pozostają decyzje dotyczące historycznych danych i testy operacyjne przed produkcją.

## SEC-02 — uwierzytelnianie i autoryzacja użytkowników Runtime

**Termin:** najpóźniej w etapie 12, **przed wdrożeniem produkcyjnym u pierwszego klienta**.

**Stan podstawowy `main` po PR #237 (2026-12-11):** indywidualne konta, UUID użytkownika, role Blueprintu,
sesje cookie/CSRF z wygasaniem i rotacją, administracyjne unieważnianie sesji oraz legacy
tokenów, zaproszenia, reset hasła i zdarzenia bezpieczeństwa są zaimplementowane. Nowe
rekordy `own` należą do UUID konta. Legacy Bearer pozostaje wspólną tożsamością roli; aktywne
tokeny dostają jednorazowe 90-dniowe okno migracji. PR #157 dodał testy wygaśnięcia na
PostgreSQL i bezpieczną rotację legacy tokenu w Runtime: stary sekret jest natychmiast
unieważniany, zamiennik zachowuje przejściowy `user_id` i wygasa po 90 dniach. PR #166 dodał
admin-only widok zbiorczej historii CRUD z filtrowaniem, a PR #169 i #170 dodały testy
zachowania auth po restarcie Runtime oraz przeglądarkowy test logowania, zaproszeń i resetu.
Bieżące rozszerzenie dodaje wyjątki per konto, ich audyt i ponowną autoryzację trwałych zadań.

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

## Status realizacji — aktualizacja (2026-12-11)

- SEC-02 pozostaje otwarte i blokuje produkcję do czasu odbioru danych historycznych oraz izolowanego rollout/rollback/odzyskiwania. Konta, unikalny `user_id`, `own` dla nowych rekordów, sesje i podstawowy audyt są w `main` (#148, #150); rotacja i wygaśnięcie legacy tokenów są w #157. PR #166, #169 i #170 rozszerzyły widok audytu i testy auth.
- PR #63 z trwałą kolejką workflow jest scalony do main; to nie zamyka ENG-04. Implementacja ma trwałe stany, dzierżawy, retry z backoff/jitter, przejęcie i klucze idempotencji dla zapisów Runtime.
- Pozostaje weryfikacja awarii i odzyskiwania running job, skutków zewnętrznych gdy provider nie deduplikuje klucza, retry operatora/audytu oraz odbiór end-to-end na aktualnym main. Nie deklarować exactly-once.
- Dokumentacja nie zastępuje implementacji ani testów. PR-y scala ręcznie właściciel repozytorium.

## SEC-02 — aktualny stan i pozostałe kryteria (2026-12-11)

PR #148, #150, #157, #160–#162, #166, #169, #170 oraz późniejsze zmiany do PR #237 są scalone. Runtime UI zawiera logowanie, konfigurację pierwszego
administratora, akceptację zaproszenia, zmianę/reset hasła, sesje, administrację kontami,
unieważnianie legacy tokenów i podgląd zdarzeń bezpieczeństwa. Testy API obejmują indywidualne
`own`, aktora CRUD/workflow, CSRF, sesje, rotację sesji oraz jednorazowe tokeny resetu i
zaproszeń. Testy obejmują wygaśnięcie tokenu i jego rotację na PostgreSQL, zachowanie sesji
i unieważnienia po restarcie Runtime oraz ścieżki auth w zbudowanym Runtime UI.

Bieżący kod SEC-02 zawiera admin-only widok zbiorczej historii CRUD, z paginacją oraz
filtrowaniem po aktorze, encji i rodzaju operacji. Zwraca metadane i zmienione pola bez
wartości rekordów; szczegóły pozostają w istniejącej historii per rekord, chronionej przez
uprawnienie READ i zakres `own`.

Rozszerzenie uprawnień kont umożliwia administratorowi nadpisanie dostępu do wybranych
akcji encji (`allow` w zakresie `own`/`all` albo `deny`) oraz dostępu do stron. Zmiany są
walidowane wobec Blueprintu, audytowane i unieważniają sesje celu; zmiana roli usuwa jego
wyjątki. Trwałe workflow i harmonogramy raportów konta odczytują aktualną rolę i wyjątki
przed wykonaniem. Jest to nadal tylko część SEC-02, nie jego zamknięcie.

Nie przypisuj automatycznie historycznych rekordów ze wspólnego `user_id` do konkretnej
osoby. Tożsamość faktycznego twórcy nie jest odtwarzalna z dawnego tokenu; migracja wymaga
reguły właściciela danych i testu zachowania dostępu. Inwentaryzacja starych integracji,
test rollout/rollback/odzyskiwania konta na izolowanym wdrożeniu oraz fizyczny test
docelowego urządzenia pozostają osobnymi czynnościami odbiorowymi. Nie wykonuj wdrożenia
produkcyjnego ani nie oznaczaj SEC-02 jako zamkniętego, dopóki te warunki nie są spełnione.

Pełny zakres i API: `docs/audit/SEC-02_RUNTIME_AUTH.md`; ograniczenia operacyjne i
procedury tokenów: `deploy/README.md`.
