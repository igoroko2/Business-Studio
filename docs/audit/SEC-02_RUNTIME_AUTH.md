# SEC-02 — konta i sesje Runtime (częściowa implementacja)

## Status

Backendowy fundament został scalony do `main` w PR #148 (merge commit
`60ed755f5a952b534b1ad4cc99389d66b7560d11`; head `c3cf0a07e1b98c105a3cb522e4cdecd7f2a2aa98`).
Standardowe CI oraz integracja PostgreSQL przeszły dla tego PR. Zmiana nie została
wdrożona na istniejących instalacjach. SEC-02 pozostaje częściowe, otwarte i blokuje
wdrożenie produkcyjne do czasu spełnienia kryteriów poniżej.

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
- Zgodnościowe tokeny ról przechowywane w bazie jako skróty, z administracyjnym
  unieważnieniem bez ponownego wdrożenia.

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

Stary token roli nadal tworzy principal ze starym `user_id`. Użytkownicy korzystający z
tego tokenu nadal współdzielą jego tożsamość. Nie przypisujemy automatycznie istniejących
rekordów do nowych kont: wymagałoby to reguł właściciela danych i mogłoby zmienić dostęp
do danych klienta. Potrzebna jest jawna decyzja i test migracji przed zamknięciem SEC-02.

## Przepływ pierwszego uruchomienia

1. Zbuduj i uruchom testowe wdrożenie Runtime zawierające ten przyrost.
2. `GET /api/runtime/auth/status` sprawdza, czy utworzono pierwsze konto.
3. `POST /api/runtime/auth/bootstrap` wymaga aktywnego starego Bearera administratora;
   tworzy pierwsze konto administratora i sesję. Bootstrap można wykonać tylko raz.
4. Administrator tworzy konta przez `POST /api/runtime/auth/invites`. Odpowiedź zawiera
   token ważny 48 godzin; przekaż go użytkownikowi bezpiecznym kanałem.
5. Użytkownik przyjmuje zaproszenie przez `POST /api/runtime/auth/accept-invite`, ustawia
   własne hasło i otrzymuje sesję.
6. Zweryfikuj zachowanie uprawnień `own`, role, wyłączenie konta, sesje i audyt na danych
   syntetycznych.

Używaj HTTPS także w sieci prywatnej, nie wyłączaj `Secure` cookies w środowisku TLS i
nie przekazuj tokenów w URL. Odpowiedzi endpointów auth nie powinny być buforowane.

## Ograniczenia i ryzyka, które nadal blokują produkcję

- Runtime UI nie ma jeszcze formularzy logowania, bootstrapu, zarządzania kontami ani
  sesjami. Obecny interfejs korzysta z tokenu Bearer przekazywanego w fragmencie URL.
- Tokeny ról pozostają wsteczną ścieżką dostępu do chwili jawnego unieważnienia. Nie mają
  automatycznego czasu wygaśnięcia; brak indywidualnej identyfikacji pozostaje przy tej
  ścieżce.
- Nie ma UI ani SMTP do dostarczenia zaproszenia i resetu. API zwraca ich jednorazowy
  sekret w odpowiedzi administratorowi. Nie zapisuj tej odpowiedzi w logach.
- Uprawnienia kont są przypisywane przez role Blueprintu; nie ma osobnych wyjątków
  uprawnień przypisanych pojedynczemu użytkownikowi ani MFA.
- Stare rekordy `own` nie są mapowane z tożsamości roli na UUID konta. Historia działań
  sprzed migracji nie może zostać przypisana do konkretnej osoby.
- Nie ma jeszcze testu wdrożenia/rollbacku na Raspberry Pi ani testu odzyskiwania konta
  przez użytkownika nietechnicznego.
- Sesje i tokeny są per instalacja, lecz brak automatycznego czyszczenia wszystkich
  wygasłych rekordów oraz polityki retencji audytu.
- Reset hasła unieważnia aktywne sesje; użytkownik musi zalogować się ponownie. Nie jest
  to jeszcze pełny przepływ samoobsługowego odzyskiwania konta w Runtime UI.

## Kryteria zamknięcia SEC-02

SEC-02 można zamknąć dopiero po dostarczeniu UI użytkownika, decyzji i przetestowaniu
migracji starych rekordów i tokenów, potwierdzeniu rotacji/wygaśnięcia/unieważniania,
sprawdzeniu pełnego audytu aktorów i działania na PostgreSQL, a także przeprowadzeniu
testowego rollout/rollback/odzyskiwania konta na izolowanym środowisku. Przegląd kodu
i zielone testy API same nie spełniają tych kryteriów.
