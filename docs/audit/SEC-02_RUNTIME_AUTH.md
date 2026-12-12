# SEC-02 — konta i sesje Runtime (implementacja; odbiór pozostaje otwarty)

> **Uwaga o aktualności:** opis implementacji poniżej jest historycznym dziennikiem zmian zaczynającym się od PR #148. Nie jest samodzielnym ani aktualnym statusem SEC-02. Stan zweryfikowany do PR #271, pozostałe kryteria oraz produkcyjny bloker są podsumowane w [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) i [`CODEX_HANDOFF.md`](CODEX_HANDOFF.md); sprawdź świeży `main` przed podejmowaniem decyzji.

## Status

Backendowy fundament został scalony do `main` w PR #148 (merge commit
`60ed755f5a952b534b1ad4cc99389d66b7560d11`; head `c3cf0a07e1b98c105a3cb522e4cdecd7f2a2aa98`).
Standardowe CI oraz integracja PostgreSQL przeszły dla tego PR. Aktualizacja przeglądu i
handoff Claude’a została scalona w PR #149. PR #150 dodał Runtime UI logowania, bootstrap
administratora, zaproszenia, zmianę/reset hasła, zarządzanie sesjami, kontami i tokenami
legacy. Linux CI PR #150 — backend, frontend, E2E, security scan, runtime image i PostgreSQL
integration — przeszło. Testy auth (8/8), Vitest (399/399), Ruff, TypeScript i build Runtime UI
przeszły lokalnie. Pełny backend na Windows: 611 passed, 23 skipped, 8 failed i 10 errors w
testach zależnych od `icacls`/subprocess; te błędy sandboxa nie powtórzyły się w Linux CI.
SEC-02 pozostaje otwarte i blokuje wdrożenie produkcyjne do czasu spełnienia kryteriów poniżej.
PR #157 dodaje administracyjną rotację i jednorazowe 90-dniowe wygaśnięcie tokenów legacy;
PR #160 zachowuje historyczne `created_by` bez automatycznego przypisania do nowej osoby;
PR #161 chroni dane i unieważnienia tokenów podczas rollbacku; PR #162 ogranicza
współbieżne kosztowne weryfikacje haseł. PR #166 dodał zbiorczy, tylko do odczytu widok
historii operacji CRUD opisany w `SEC-02_RECORD_AUDIT_UI.md`. Ówczesne rozszerzenie SEC-02
dodaje jawne wyjątki uprawnień dla kont, zarządzane przez administratora.

## Co obejmuje przyrost

- Oddzielne konta dla instalacji, unikalny UUID i unikalny adres e-mail.
- Hasła weryfikowane przez `hashlib.scrypt`; API przyjmuje hasła o długości 12–128 znaków.
- Cookie sesyjne `HttpOnly`, `SameSite=Lax`, domyślnie `Secure`; osobny cookie CSRF i
  kontrola `X-CSRF-Token` przy zapisach.
- Bezwzględny czas życia sesji 12 godzin i limit bezczynności 30 minut; endpointy rotacji,
  wylogowania, listowania i unieważniania sesji.
- Zaproszenia i reset hasła jako losowe tokeny jednorazowe, przechowywane po stronie bazy
  wyłącznie jako SHA-256, z terminami 48 godzin i 1 godziny.
- Ograniczanie błędnych logowań dla pary konto/adres oraz adresu; audyt zdarzeń
  uwierzytelniania i zmian kont. Identyfikatory limitów są HMAC-SHA-256 z kluczem
  konkretnej instalacji, więc sama kopia bazy nie pozwala łatwo odgadywać e-maili i IP.
- Administrowanie rolą Blueprintu i aktywnością użytkowników, ochrona przed wyłączeniem
  lub degradacją ostatniego administratora oraz unieważnienie sesji po zmianie roli lub
  dezaktywacji konta.
- Administrator może ustawiać dla nieadministracyjnego konta wyjątki `allow`/`deny` dla
  odczytu/zapisu encji i dostępu do stron. Reguła encji `allow` określa zakres `own` albo
  `all`; wyjątek zastępuje decyzję roli dla danej akcji. Zmiana zapisuje poprzedni i nowy
  stan do dziennika bezpieczeństwa i unieważnia aktywne sesje konta. Zmiana roli czyści
  wyjątki, aby nie przenieść ich niejawnie do innego profilu.
- Trwałe workflow i zaplanowane raporty konta ponownie pobierają aktualną rolę oraz wyjątki
  przed wykonaniem. Nieaktywne konto lub odmowa dostępu kończy zadanie bez retry; legacy
  zadania bez indywidualnego konta zachowują przejściową tożsamość tokenu roli.
- Zgodnościowe tokeny ról przechowywane w bazie jako skróty, z administracyjnym
  unieważnieniem bez ponownego wdrożenia.
- Przy pierwszym utworzeniu rejestru wszystkie aktywne tokeny legacy bez terminu dostają
  jednorazowe, 90-dniowe okno migracji. Ponowne uruchomienie Runtime nie przesuwa terminu.
- Runtime UI ma ekran konta: przyjęcie zaproszenia, zmianę hasła, sesje i ich rotację;
  administrator może zapraszać konta, zmieniać role/status, wydawać link resetu,
  przeglądać i unieważniać legacy tokeny oraz czytać zdarzenia bezpieczeństwa.
- Runtime prowadzi osobny dziennik CRUD `business_studio_record_audit`. Zbiorczy widok
  admina pokazuje aktora, rodzaj operacji, encję, rekord i zmienione pola; nie pokazuje
  wartości pól. Historia pojedynczego rekordu nadal respektuje `READ` i `own`.

Tabele mają prefiks `business_studio_` i są tworzone w bazie danych konkretnej instalacji
Runtime. Hasła, surowe tokeny sesji, zaproszeń i resetu nie są zapisywane w bazie.
Nowe wdrożenia zapisują klucz HMAC w prywatnym rejestrze tokenów Studio i migawkach
`auth.json`, aby liczniki przetrwały restart Runtime. Traktuj rejestr i backupy jako
sekret. Starsze migawki bez klucza używają klucza losowego na proces; restart zeruje wtedy
powiązanie ze starymi licznikami, ale nie wpływa na konta ani sesje.

## Model uprawnień i dane historyczne

Autoryzacja nadal korzysta z istniejących definicji ról i backendowych kontroli Runtime.
Sesja konta ustawia `RuntimePrincipal.user_id` na UUID użytkownika. Dla nowych rekordów
`created_by` otrzymuje ten UUID, a zakres `own` filtruje po nim.

Wyjątki konta mają pierwszeństwo przed uprawnieniem nieadministracyjnej roli tylko dla
konkretnej pary encja/akcja albo strony. `deny` blokuje akcję; `allow` jawnie nadaje ją
w zakresie `own` lub `all`. Administratorzy zachowują pełny dostęp i nie mogą otrzymać
wyjątków ograniczających. Zapisy wyjątków są atomowe, walidowane względem encji i stron
Blueprintu, audytowane oraz unieważniają aktywne sesje. Przed wykonaniem trwałego workflow
lub zaplanowanego raportu Runtime pobiera bieżącą rolę i wyjątki użytkownika; zmiana
uprawnień nie pozostawia wcześniejszego dostępu w kolejce.

Stary token roli nadal tworzy principal ze starym `user_id`. Użytkownicy korzystający z
tego tokenu nadal współdzielą jego tożsamość. Przyjmujemy zachowawczą politykę dla danych
historycznych: nie zmieniamy istniejącego `created_by` i nie przypisujemy rekordów
administratorowi, pierwszemu kontu ani wszystkim osobom o tej samej roli. Nowe konto z
zakresem `own` nie widzi rekordów starej tożsamości; administrator z zakresem `all` nadal
może je odczytać i poddać przeglądowi. W czasie migracyjnego okna token legacy zachowuje
dotychczasową tożsamość; jego wygaśnięcie nie usuwa ani nie przepisuje danych.

Nie ma obecnie narzędzia do przenoszenia historycznych rekordów. Jeśli klient potrzebuje
przypisać część z nich do użytkowników, właściciel biznesowy musi dostarczyć jawne mapowanie
rekord po rekordzie. Przyszłe narzędzie migracyjne musi najpierw wykonać podgląd, wymagać
kopii zapasowej, zapisywać aktora i poprzedniego właściciela w audycie, działać
transakcyjnie oraz mieć test rollbacku. Nie wolno wyprowadzać właściciela z samej dawnej roli
ani wykonywać bezpośrednich, nieudokumentowanych zmian SQL.

Test regresyjny `test_legacy_own_records_are_preserved_but_not_assigned_to_new_users`
potwierdza zachowanie starego identyfikatora, brak widoczności dla nowego konta `own`
i dostęp administratora. To polityka bez automatycznej migracji, nie dowód, że historyczne
rekordy zostały przypisane do konkretnych osób.

Test `test_deployed_runtime_preserves_account_and_token_state_after_restart` uruchamia
wdrożony Runtime z syntetycznym Blueprintem, licencją i `auth.json`, zakłada konto, obraca
token legacy, a następnie tworzy nową instancję Runtime z tym samym niezmienionym
`auth.json` i trwałą bazą. Sprawdza zachowanie sesji i wpisu audytu, odrzucenie starego
tokenu oraz działanie nowego. To automatyczny test restartu/odtworzenia migawki auth, nie
pełne ćwiczenie `DeploymentManager` rollback, odtworzenie bazy z backupu ani test na Pi.

## Przepływ pierwszego uruchomienia

1. Zbuduj i uruchom testowe wdrożenie Runtime zawierające te zmiany.
2. Runtime UI sprawdza `GET /api/runtime/auth/status` i `/me`; istniejąca sesja otwiera
   aplikację, a brak sesji pokazuje formularz logowania.
3. Przy pierwszym koncie formularz wymaga linku startowego z tokenem administratora.
   Runtime UI usuwa fragment `runtime_token` z adresu przed renderowaniem formularza i
   wysyła token wyłącznie w nagłówku żądania bootstrapu. `POST /api/runtime/auth/bootstrap`
   tworzy konto administratora i sesję; bootstrap można wykonać tylko raz. Token startowy
   pozostaje aktywny jako ścieżka odzyskiwania do czasu jawnego unieważnienia lub wygaśnięcia.
4. Zalogowany użytkownik otwiera „Konto i dostęp”, gdzie zmienia hasło, przegląda swoje
   sesje, obraca bieżącą sesję lub unieważnia pozostałe.
5. Zalogowany użytkownik może wylogować się przez Runtime UI; żądanie wysyła token CSRF.
   Podgląd Live Preview zachowuje dotychczasowe uwierzytelnianie izolowanym tokenem Preview.
6. Administrator powinien po bootstrapie przejrzeć tokeny legacy i unieważnić te, które nie
   są już potrzebne. Może zarządzać kontami, generować jednorazowe linki zaproszeń (48 h) i
   resetu hasła (1 h), unieważniać tokeny legacy oraz przeglądać zdarzenia bezpieczeństwa.
   Business Studio nie dostarcza wiadomości e-mail; linki pokaż tylko uprawnionemu adminowi,
   przekaż bezpiecznym kanałem i nie zapisuj ich do logów ani zgłoszeń.
7. Nowa osoba otwiera link zaproszenia, ustawia hasło i otrzymuje indywidualną sesję.
   Po resecie hasła wszystkie sesje tego konta są unieważniane i użytkownik loguje się ponownie.
8. Zweryfikuj zachowanie uprawnień `own`, role, wyłączenie konta, sesje i audyt na danych
   syntetycznych.

Używaj HTTPS także w sieci prywatnej i nie wyłączaj `Secure` cookies w środowisku TLS.
Tokeny zaproszeń i resetu są przekazywane wyłącznie we fragmencie `#...` jednorazowego linku
(nie w ścieżce ani parametrach zapytania); przeglądarka nie wysyła fragmentu w żądaniu HTTP,
a Runtime UI usuwa go z paska przed pokazaniem formularza. Traktuj mimo to link jak sekret:
przekazuj go bezpiecznym kanałem, nie zapisuj w logach ani zgłoszeniach i nie udostępniaj
zrzutów ekranu z linkiem. Odpowiedzi endpointów auth nie powinny być buforowane.

## Ograniczenia i ryzyka, które nadal blokują produkcję

- Kod kont, sesji, rotacji legacy tokenów, zachowania właścicieli i odzyskiwania po rollbacku
  jest w `main` po PR #148, #150, #157, #160 i #161; współbieżność logowania jest ograniczona
  po PR #162. Każdy nowy przyrost nadal wymaga testów i przeglądu CI.
- Niewykorzystane tokeny legacy wygasną 90 dni po pierwszym uruchomieniu wersji wdrażającej
  migrację. Administrator może je unieważnić wcześniej. Trzeba zinwentaryzować integracje,
  które nadal używają tokenów ról, przed aktualizacją klienta.
- Nie ma UI ani SMTP do wysyłania zaproszeń i resetu. Jednorazowy sekret wyświetla się
  administratorowi; Business Studio nie może go logować ani odkładać do trwałego storage.
- Indywidualne wyjątki dotyczą akcji encji i dostępu do strony; nie obejmują jeszcze
  uprawnień do poszczególnych pól ani arbitralnych reguł dostępu do pojedynczych rekordów.
  MFA nie jest dostępne.
- Stare rekordy `own` nie są mapowane z tożsamości roli na UUID konta. Historia działań
  sprzed migracji nie może zostać przypisana do konkretnej osoby.
- Nie wykonano testu wdrożenia/rollbacku na fizycznym Raspberry Pi ani testu odzyskiwania
  konta przez użytkownika nietechnicznego.
- Sesje i tokeny są per instalacja, lecz brak automatycznego czyszczenia wszystkich
  wygasłych rekordów oraz polityki retencji audytu. Wpisy audytu nie są kryptograficznie
  odporne na administratora bazy danych ani osobę mającą dostęp do hosta.
- Reset hasła unieważnia aktywne sesje; użytkownik musi zalogować się ponownie. Link wydaje
  administrator poza kanałem e-mail, więc odzyskiwanie pozostaje zależne od obsługi admina.

## Kryteria zamknięcia SEC-02

SEC-02 można zamknąć dopiero po ręcznym odbiorze UI użytkownika, testach uprawnień kont
na PostgreSQL 16 w CI, potwierdzeniu zachowawczej
polityki danych historycznych (oraz wykonaniu jawnej migracji, jeżeli wymaga jej klient),
inwentaryzacji zewnętrznych integracji legacy przed ich wyłączeniem, potwierdzeniu
rotacji/wygaśnięcia/unieważniania, sprawdzeniu pełnego audytu aktorów na PostgreSQL,
a także przeprowadzeniu testowego rollout/rollback/odzyskiwania konta na izolowanym
środowisku. Historycznych
rekordów `own` nie wolno automatycznie przypisywać administratorowi ani pierwszemu
użytkownikowi. Przegląd kodu i zielone testy API same nie spełniają tych kryteriów.
