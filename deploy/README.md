# Deployment Manager

Deployment Manager jest częścią Studio API. Tworzy wersjonowane wydania Blueprintu,
buduje obraz Runtime i uruchamia każdą aplikację w osobnym projekcie Docker Compose
z osobną bazą PostgreSQL 16.

## Wymagania serwera Studio

- Docker Engine i Docker Compose v2 z dostępem konta Studio do demona Dockera.
- Python 3.12 i zbudowane lokalnie Studio API.
- Dla backupów i aktualizacji istniejących wdrożeń: `age`, `age-keygen` oraz prywatny
  klucz odbiorcy z prawami `0600`.
- Plik trust store z kluczami publicznymi Ed25519 wystawcy licencji (eksport z narzędzia
  wystawcy). Klucze prywatne i backupy kluczy pozostają poza tym repozytorium.

Konto z dostępem do demona Dockera może uruchamiać kontenery i ma uprawnienia zbliżone
do roota na serwerze. Ogranicz dostęp do procesu Studio i jego API.

## Konfiguracja

| Zmienna | Wymagana | Znaczenie |
|---|---:|---|
| `BUSINESS_STUDIO_DEPLOYMENT_KEY` | tak | Klucz API do endpointów wdrożeń; co najmniej 32 znaki |
| `BUSINESS_STUDIO_DATA_ROOT` | nie | Katalog rejestru wdrożeń i konfiguracji; domyślnie `~/.business-studio` |
| `BUSINESS_STUDIO_LICENSE_TRUST_STORE` | tak | Ścieżka do pliku trust store z kluczami publicznymi wystawcy (`export-public`) |
| `BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256` | nie | Przypięty skrót SHA-256 pliku trust store; zalecany |
| `BUSINESS_STUDIO_DEPLOY_BIND_HOST` | nie | Adres, na którym nasłuchują wdrożone aplikacje; domyślnie `127.0.0.1` |
| `BUSINESS_STUDIO_DEPLOY_PUBLIC_HOST` | nie | Host używany w zwracanych linkach; domyślnie `127.0.0.1` |
| `BUSINESS_STUDIO_BACKUP_AGE_IDENTITY` | dla backupów | Ścieżka do prywatnego klucza age |
| `BUSINESS_STUDIO_BACKUP_AGE_RECIPIENT` | dla backupów | Odbiorca age; musi odpowiadać kluczowi prywatnemu |

API wdrożeń jest wyłączone, jeśli brak `BUSINESS_STUDIO_DEPLOYMENT_KEY`. Każde żądanie
do `/api/deployment/**` wymaga nagłówka `X-Deployment-Key`. Domyślnie aplikacje są
dostępne tylko lokalnie. Aby udostępnić je w LAN/Tailscale, ustaw adres wiązania na
interfejs serwera i host osiągalny z komputera. Endpoint zwraca HTTP; terminację TLS
i publiczną domenę należy skonfigurować przed wystawieniem aplikacji do Internetu.

Każde żądanie do API wdrożeń (także odrzucone) jest zapisywane w tabeli `release_audit`
rejestru `deployment-registry.sqlite3`: czas, metoda, szablon trasy, `app_id`, wersja,
wynik (`ok`, `denied`, `rejected`, `rate_limited`, `error`), kod HTTP i adres klienta.
Audyt nie zawiera klucza, treści Blueprintu ani licencji. Odczyt: `GET /api/deployment/audit?limit=100`
(wymaga klucza). Po 10 błędnych kluczach z jednego adresu w ciągu 5 minut API zwraca
temu adresowi 429 do końca okna, także przy poprawnym kluczu. Licznik jest w pamięci
procesu i znika po restarcie; adres klienta to bezpośredni adres połączenia
(`X-Forwarded-For` nie jest brany pod uwagę), więc za reverse proxy wszyscy klienci
dzielą jeden licznik. Audyt nie jest automatycznie przycinany.

## Cykl wydania

1. `POST /api/deployment/apps` z polem `blueprint` i opcjonalnym `change_note` tworzy
   aplikację oraz wersję Draft. Odpowiedź zawiera `app_id` i `installation_id`.
2. Wystaw licencję przypisaną do `installation_id`. `POST /api/deployment/apps/{id}/license`
   weryfikuje ją i zapisuje na potrzeby kolejnego wdrożenia. Alternatywnie możesz
   przekazać licencję bezpośrednio przy wdrożeniu. Odnowienie licencji w już działającej
   aplikacji wykonaj jako administrator przez `/api/runtime/license`.
3. `POST /api/deployment/apps/{id}/versions/{version}/publish` ponownie waliduje
   Blueprint i zamraża opublikowaną wersję. Opublikowanego dokumentu nie można edytować;
   zmiany tworzą kolejną wersję Draft.
4. `POST /api/deployment/apps/{id}/deployments?version=N` buduje i uruchamia Runtime.
   Po pierwszym wdrożeniu odpowiedź zawiera jednorazowe linki logowania dla ról. Zapisz je
   w menedżerze haseł. Studio przechowuje tylko skróty tokenów.
5. `GET /api/deployment/apps/{id}` zwraca aktualny adres, wersje Blueprintu i Runtime,
   stan licencji, ostatni zapisany wynik kontroli zdrowia (`health`, `health_checked_at`)
   oraz historię wdrożeń. Odczyt nie odpytuje Runtime; świeżą kontrolę wykonuje
   `POST /api/deployment/apps/{id}/health-check` (zapisuje wynik `healthy`/`unhealthy`,
   404, gdy brak aktywnego wdrożenia).

Odpowiedzi API (`GET /apps/{id}`, `deployments`, `deployment-rollback`, `health-check`)
zawierają publiczny widok wdrożenia: `deployment_id`, `version`, `app_version`, `status`,
`health`, `health_checked_at`, `license_state`, `url`, `runtime_version`, `has_backup`,
`last_update`. Ścieżki plików Compose/`.env`/kopii, nazwy projektu i usługi Compose oraz
znacznik aktywacji zostają tylko w rejestrze Studio.

Endpointy wersjonowania:

- `POST /api/deployment/apps/{id}/versions` tworzy Draft z nowego Blueprintu.
- `GET /api/deployment/apps/{id}/versions` zwraca historię, sumy SHA-256, notatki,
  wersje Blueprintu i komponentów oraz statusy Draft/Published.
- `POST /api/deployment/apps/{id}/rollback/{version}` tworzy nowy Draft z treścią
  wcześniejszej opublikowanej wersji (`change_type: "rollback"`); po publikacji (z ponowną
  walidacją) można go wdrożyć jak każdą wersję.
- `POST /api/deployment/apps/{id}/deployment-rollback/{version}` przełącza na
  poprzednie wdrożenie i jego zachowaną bazę.

### Tryb symulacji (tylko testy E2E)

`BUSINESS_STUDIO_DEPLOY_SIMULATION=1` przełącza Deployment Manager w tryb bez Dockera:
polecenia `docker compose` są tylko zapisywane w
`$BUSINESS_STUDIO_DATA_ROOT/simulation/commands.jsonl`, kopie PostgreSQL nie są tworzone
(wynik oznaczony `simulated`), a kontrola zdrowia zwraca `healthy`, chyba że istnieje plik
`$BUSINESS_STUDIO_DATA_ROOT/simulation/unhealthy` (wtedy wdrożenie kończy się błędem
kontroli zdrowia z automatycznym powrotem do poprzedniego Runtime, a `health-check` zwraca
`unhealthy`). Odpowiedzi mają `"simulated": true`.

Zabezpieczenia: Studio nie startuje w symulacji bez `BUSINESS_STUDIO_DEPLOYMENT_KEY`, a
`BUSINESS_STUDIO_DEPLOY_BIND_HOST` i `BUSINESS_STUDIO_DEPLOY_PUBLIC_HOST` muszą być adresami
loopback. Licencja jest weryfikowana normalnie: test generuje własny klucz Ed25519 i magazyn
zaufania (`BUSINESS_STUDIO_LICENSE_TRUST_STORE`). Jedyne złagodzenie to pominięcie wymogu
grupy innej niż root dla pliku sekretów webhooków, bo w symulacji nic go nie montuje.
Nigdy nie włączaj symulacji na serwerze z prawdziwymi aplikacjami.

## Integracje REST we wdrożeniu

Podczas wdrożenia Studio rozwiązuje wyłącznie połączenia `production` wskazanego projektu,
których logiczna nazwa i przypięty identyfikator oraz wersja integracji występują w
Blueprint. Połączenie musi być aktywne i zgodne z bieżącym manifestem. Brak połączenia,
allowlisty HTTPS albo aktualnej wersji blokuje wdrożenie. Preview nadal używa wyłącznie
środowiska `test`.

Runtime dostaje publiczne manifesty i allowlistę w prywatnym pliku konfiguracyjnym.
Sekrety nie trafiają do Blueprintu, żądania ani odpowiedzi API, plików Compose ani logów.
Studio zapisuje użyte poświadczenia jako osobny snapshot per deployment pod
`BUSINESS_STUDIO_DATA_ROOT/apps/<app-id>/runtime-secrets/`. Na Linuxie katalog ma tryb
`0700`, plik `0640`, a Runtime dostaje go przez montowanie tylko do odczytu i ograniczoną
grupę systemową. Na Windows tryby POSIX nie obowiązują. Konto Studio i Docker Engine
mają dostęp do tych jawnych plików i należy je traktować jak sekrety produkcyjne.

Zmiana, wyłączenie lub usunięcie połączenia w Studio nie zmienia już działającego
Runtime. Nowe poświadczenia są aktywowane po kolejnym wdrożeniu; rollback przywraca
snapshot poprzedniego wdrożenia. Po wycieku natychmiast unieważnij stary token u
dostawcy, a dopiero potem wdrażaj rotację. Nie używaj rollbacku do snapshotu z
unieważnionym tokenem.

Ogranicz dostęp do `BUSINESS_STUDIO_DATA_ROOT` i obejmij ten katalog zabezpieczonym
backupem konfiguracji serwera. Snapshoty przechowują jawne sekrety potrzebne do
wykonania połączenia; zabezpieczenie ich zależy od uprawnień hosta, grupy kontenera i
bezpieczeństwa kopii zapasowej.

## Aktualizacje i rollback

Aktualizacja istniejącej aplikacji buduje obraz kandydata, a następnie zatrzymuje jej
Runtime, aby żadne zapisy nie ominęły kopii. Baza PostgreSQL pozostaje uruchomiona,
podczas gdy Studio tworzy zaszyfrowany `pg_dump`. W czasie kopii, odtwarzania i migracji
Runtime jest niedostępny. Studio sprawdza odbiorcę age, odszyfrowuje kopię do tymczasowej
bazy testowej i wykonuje pełne `pg_restore`. Dopiero zweryfikowany plik `.dump.age` jest
publikowany bez nadpisywania istniejących kopii. Domyślna retencja wynosi 90 dni.

Compose projektu kandydata dostaje własny wolumen PostgreSQL. Studio odtwarza do niego
ostatni backup, uruchamia Runtime bez schedulera, wykonuje migracje i czeka na `/healthz`.
Po pomyślnym sprawdzeniu aktywuje scheduler kandydata. Zaplanowane workflow nie
wykonują się w kandydacie przed przełączeniem. Błąd kopii, migracji lub health checku
usuwa kandydata i uruchamia poprzedni Runtime z jego bazą. `deployment-rollback` uruchamia
zachowany projekt i jego punkt w czasie; baza nowszego projektu także zostaje zachowana.
Nieobsługiwane zmiany schematu są odrzucane przez Runtime bez usuwania danych.

Jeśli Studio zatrzyma się w trakcie wdrożenia lub rollbacku (restart, awaria zasilania),
po ponownym starcie w tle kończy przerwaną operację. Kandydat jest zatrzymywany bez
usuwania wolumenów, jego plik połączeń jest usuwany, a dotychczasowy Runtime zostaje
uruchomiony i sprawdzony. Dopiero wtedy kandydat jest oznaczany jako nieudany. Wynik
widać w logu Studio i w stanie zdrowia wdrożenia. Wolumeny przerwanego kandydata usuń
ręcznie, jeśli nie są potrzebne. Mechanizm zakłada jeden proces Studio na
`BUSINESS_STUDIO_DATA_ROOT`.

Ręczny backup:

- `POST /api/deployment/apps/{id}/backups` tworzy zweryfikowaną kopię aktywnej bazy.
- `GET /api/deployment/apps/{id}/backups` pokazuje tylko kopie, których suma SHA-256
  nadal pasuje do manifestu.

Jeśli próba odtworzenia się nie powiedzie (błąd `createdb`, `pg_restore`, odszyfrowania,
przekroczenie czasu albo brak możliwości usunięcia tymczasowej bazy `backup_check_*`),
kopia nie jest publikowana, a zaszyfrowany plik `.partial` jest usuwany. Zwracany jest
błąd wdrożenia zamiast niezłapanego wyjątku procesu.

### Weryfikacja backupu i odtwarzania (test)

`backend/tests/test_backup_restore_postgres.py` uruchamia prawdziwy `BackupManager` na
tymczasowej bazie PostgreSQL 16 z danymi syntetycznymi: `pg_dump -Fc`, szyfrowanie `age`
świeżym kluczem, próbę odtworzenia, manifest z SHA-256 i `pg_restore --clean` do innej
bazy z nieaktualnymi danymi. Test porównuje wszystkie wiersze wszystkich tabel (dane,
migracje, audyt), sprawdza sekwencje, uprawnienia plików, odrzucenie zmienionego archiwum
oraz sprzątanie po nieudanej próbie. Zamiast `docker compose exec -T db` używa testowej
nakładki `docker`, która przyjmuje tylko ten kształt polecenia i narzędzia `pg_dump`,
`pg_restore`, `createdb`, `dropdb`.

Uruchomienie lokalne (potrzebne `age`, `age-keygen`, `pg_dump`/`pg_restore` 16 i lokalny
serwer PostgreSQL 16 z bazą o nazwie kończącej się na `_test`):

```bash
TEST_DATABASE_URL=postgresql+psycopg://studio:studio@localhost:5432/business_studio_test \
  python -m pytest -q backend/tests/test_backup_restore_postgres.py
```

W CI (`ci-postgres.yml`) narzędzia PostgreSQL uruchamiane są w kontenerze `postgres:16`
przez `TEST_POSTGRES_DOCKER_CONTAINER`, a brak `age` kończy test błędem zamiast pominięcia.

Czego test nie sprawdza: prawdziwego `docker compose` ani pliku compose wdrożenia, obrazu
na Raspberry Pi/ARM, kopii `BUSINESS_STUDIO_DATA_ROOT` (rejestr wydań, klucze, tokeny,
stan licencji, sekrety webhooków i integracji) ani przechowywania kopii poza serwerem.
Klucz age leży na tym samym serwerze co kopie; jego utrata oznacza utratę wszystkich kopii.

Kopie chronią bazę PostgreSQL. Katalog `BUSINESS_STUDIO_DATA_ROOT` zawiera również
rejestr wydań, klucze konfiguracji, skróty tokenów i klucz HMAC limitowania logowania —
uwzględnij go w osobnej kopii serwera i zabezpiecz ją co najmniej tak samo jak kopie baz.

### Kopia `BUSINESS_STUDIO_DATA_ROOT`

Narzędzie `tools/data_root_backup` (uruchamiane z katalogu repozytorium na serwerze Studio)
tworzy zaszyfrowaną `age` kopię katalogu danych: rejestru wydań, projektów, połączeń,
stanu licencji, snapshotów sekretów Runtime i sekretów webhooków.

```bash
# klucz prywatny wygeneruj i przechowuj poza serwerem; na serwer trafia tylko age1...
age-keygen -o data-root.agekey

python -m tools.data_root_backup create --output /srv/kopie-data-root --recipient age1...
python -m tools.data_root_backup verify /srv/kopie-data-root/data-root-<czas>.tar.gz.age \
  --identity data-root.agekey
python -m tools.data_root_backup restore /srv/kopie-data-root/data-root-<czas>.tar.gz.age \
  --identity data-root.agekey --target /srv/nowy-data-root --allow-owner 10001:10001
# ćwiczenie odzyskania klucza: czy klucz odtworzony z miejsca poza serwerem pasuje
python -m tools.data_root_backup check-key --identity data-root.agekey --recipient age1...
```

- Archiwum powstaje strumieniowo do `age`; jawna kopia sekretów nie jest zapisywana na
  dysk. Pliki SQLite są snapshotowane przez API kopii SQLite (spójnie także w trybie WAL).
  Przed kopiowaniem narzędzie dwukrotnie sprawdza inwentarz i metadane plików, a po
  snapshotach sprawdza je ponownie, łącznie z plikami WAL/SHM/journal. Jeśli wykryje
  dodanie, usunięcie lub zmianę pliku podczas operacji, przerywa kopię i usuwa plik
  tymczasowy zamiast publikować archiwum. Zmiany w `-shm` i pojawienie się pustego
  `-wal` są pomijane: to ulotny indeks blokad i pusty plik bez ramek danych, które SQLite
  może utworzyć przy samym odczycie bazy. Nie blokuje zapisów Studio; dla logicznie
  spójnej kopii zmian obejmujących kilka plików zatrzymaj Studio albo wstrzymaj zapisy
  na czas kopii. Plik kopii i manifest mają tryb `0600`, katalog kopii `0700` i nie może
  leżeć w katalogu danych.
- Domyślnie pomijane jest `apps/*/backups/` (osobno szyfrowane kopie PostgreSQL);
  `--include-db-backups` je dołącza. Dowiązania symboliczne w katalogu danych przerywają
  kopię.
- `verify` sprawdza SHA-256 zaszyfrowanego pliku z jawnym manifestem, odszyfrowuje,
  porównuje SHA-256 każdego pliku z manifestem wewnątrz archiwum i uruchamia
  `PRAGMA integrity_check` dla baz SQLite.
- `restore` zapisuje tylko do nowego lub pustego katalogu i odrzuca ścieżki absolutne,
  `..`, dowiązania oraz pliki specjalne. Pliki trafiają najpierw do katalogu
  tymczasowego obok celu i są synchronizowane z dyskiem; dopiero kompletny katalog jest
  przenoszony pod docelową nazwę. Na POSIX zastąpienie istniejącego pustego katalogu jest
  atomowe. Windows nie pozwala zastąpić katalogu przez `os.replace`: narzędzie najpierw
  przenosi pusty cel na losową nazwę tymczasową, publikuje przygotowane drzewo, a przy
  błędzie przywraca pierwotny pusty katalog. Jeśli odzyskanie ścieżki również zawiedzie,
  komunikat podaje obie ścieżki odzyskiwania i zachowuje staging. Przerwane odtworzenie
  (brak miejsca, uprawnienia, przerwanie procesu) nie zostawia połowicznego katalogu
  danych i można je powtórzyć.
  Tryb pliku jest ustawiany przed jego synchronizacją. Przed przeniesieniem
  synchronizowany jest każdy katalog (od najgłębszych), a po nim
  katalog nadrzędny celu i każdy katalog nadrzędny utworzony przez `restore`.
- Wersja manifestu 2 zapisuje tryby oraz UID/GID plików, katalogów i katalogu głównego.
  Na Linuxie `restore` odtwarza je tylko dla dozwolonych par UID:GID. Domyślnie dozwolona
  jest wyłącznie para bieżącego procesu; dodaj `--allow-owner UID:GID` dla każdego
  właściciela zaufanej kopii (np. `10001:10001` dla katalogu Runtime na Pi). Nie dodawaj
  `0:0`, chyba że archiwum rzeczywiście zawiera pliki root-owned i świadomie chcesz je
  odtworzyć jako root. Brak uprawnień do ustawienia dozwolonego właściciela przerywa
  odtworzenie w katalogu tymczasowym i nie publikuje celu. Manifesty wersji 1 pozostają
  obsługiwane; nie mają UID/GID i zachowują dotychczasowe tryby plików.
- `restore` odrzuca UID/GID spoza allowlisty, błędne lub niepełne identyfikatory, specjalne
  bity `setuid`/`setgid`/sticky, tryby spoza `0o777`, niekanoniczne ścieżki i ścieżki z
  separatorami Windows lub strumieniami ADS. Na Windows POSIX-owe UID/GID i tryby nie są
  zapisywane ani deklarowane; pliki dziedziczą ACL systemu, a nowe elementy mają bezpieczne
  tryby domyślne.
- Jeśli po przeniesieniu nie uda się potwierdzić zapisu wpisów katalogów, `restore`
  kończy się błędem, ale **nie usuwa** odtworzonego katalogu: treść plików jest już
  zsynchronizowana. Nie kasuj go; uruchom `sync`, sprawdź dysk, a ponowne `restore` rób
  do innego pustego katalogu.
- `create` wymaga `age-keygen`. Gdy w katalogu danych jest plik z kluczem prywatnym
  `age`, a nie da się go sprawdzić, kopia jest przerywana zamiast powstać bez kontroli
  klucza.
- Jawny manifest kopii zapisuje klucz publiczny odbiorcy (`recipient`) oraz listę plików
  kluczy prywatnych `age` skopiowanych z katalogu danych (`age_identities_in_backup`,
  np. klucz kopii PostgreSQL). `verify` i `restore` od razu wskazują, którego klucza
  wymaga kopia, jeśli podany klucz nie pasuje.
- `create` odmawia, gdy klucz prywatny pasujący do `--recipient` leży w kopiowanym
  katalogu danych: po utracie serwera taka kopia byłaby nie do odszyfrowania. Klucz
  prywatny kopii przechowuj poza serwerem (np. menedżer haseł i wydruk w sejfie) i
  okresowo sprawdzaj go poleceniem `check-key`.
- Plik kopii i manifest są synchronizowane z dyskiem przed opublikowaniem pod końcową
  nazwą. `age` zapewnia poufność i wykrywa uszkodzenia, ale nie uwierzytelnia autora:
  każdy, kto zna klucz publiczny, może utworzyć kopię, którą da się odtworzyć. Kopie
  przechowuj w miejscu z kontrolą zapisu i odtwarzaj tylko z zaufanego źródła.
- `restore` przywraca bezpiecznie dozwolone tryby oraz właścicieli plików i katalogów.
  Po odtworzeniu zatrzymaj Studio, podmień katalog danych i uruchom Studio ponownie.
- Katalog danych musi wrócić pod **pierwotną ścieżkę** `BUSINESS_STUDIO_DATA_ROOT`.
  Rejestr wdrożeń i pliki Compose zawierają ścieżki absolutne; Studio uruchomione na
  odtworzonym katalogu pod inną ścieżką odmawia startu, zamiast zatrzymywać, nadpisywać
  i uruchamiać pliki starej instalacji. Ćwiczenie odtworzenia (kopia → odtworzenie →
  podmiana → status i rollback wdrożenia) sprawdza `backend/tests/test_data_root_dr_drill.py`.
- Kontrola wykrywa widoczne zmiany inwentarza, identyfikatora pliku, rozmiaru, trybu i
  znaczników czasu (w tym pliku bazy SQLite, niepustego WAL i journal; pomija `-shm`
  i pusty WAL);
  nie tworzy blokady współdzielonej z procesami zapisującymi. Przy
  operacjach obejmujących kilka plików zatrzymaj Studio albo wstrzymaj zapisy, aby
  uzyskać logicznie spójny stan. Narzędzie nie wysyła kopii poza serwer i nie ma retencji —
  przenieś kopie i klucz prywatny `age` w osobne miejsce.

## Uwierzytelnianie wdrożeń — migracja SEC-02 w toku

Tokeny ról opisane poniżej pozostają ścieżką zgodności wstecznej, a ograniczenia nadal
obowiązują dla każdej instancji, która nie została zaktualizowana do Runtime z
`RuntimeAuthManager`. Migracja SEC-02 jest częściowa; nie traktuj jej jako gotowej do
produkcji. Wymagania i bieżące braki: `docs/audit/CODEX_HANDOFF.md`, szczegóły API:
`docs/audit/SEC-02_RUNTIME_AUTH.md`, rejestr: `docs/audit/FINDINGS_REGISTER.md`.

### Co działa w obecnym kodzie

Opis istniejących tokenów wynika z `backend/studio/deployments.py` (`_prepare_auth`) i
`backend/studio/deployed_runtime.py`. Nowy mechanizm kont działa w warstwie Runtime i
jest opisany niżej; nie zastępuje automatycznie tokenów zapisanych w istniejących
wdrożeniach.

- Dla każdej roli Blueprintu powstaje **jeden** legacy token (`secrets.token_urlsafe(32)`) i
  **jeden** `user_id` (UUID). Studio zapisuje tylko skrót SHA-256 tokenu.
- Runtime mapuje skrót tokenu na rolę i `user_id`. Wszyscy, którzy znają token danej roli,
  działają jako ta sama „osoba”.
- Zakres `own` dotyczy więc **całej roli**: rekordy utworzone przez jedną osobę z tą rolą
  są „własne” dla wszystkich pozostałych osób z tym samym tokenem.
- Brak indywidualnej identyfikacji użytkowników. Nie da się ustalić, kto wykonał operację.
- Legacy tokeny nie wygasają automatycznie. Starszy Runtime bez `RuntimeAuthManager` nie
  potrafi unieważnić tokenu bez wdrożenia. Runtime z nowym mechanizmem importuje stare
  skróty do bazy i udostępnia administratorowi jawne unieważnienie tokenu bez wdrożenia.
- Rejestr (`runtime-token-registry.json` w katalogu aplikacji pod
  `BUSINESS_STUDIO_DATA_ROOT`) **dodaje tylko brakujące role**. Istniejące role zachowują
  token i `user_id` przy kolejnych wdrożeniach. Nowe rejestry zawierają też klucz HMAC
  limitów logowania. Rejestr jest zapisywany dopiero po udanym wdrożeniu i musi być
  chroniony jako sekret.
- Token w linku logowania (`#runtime_token=...`) jest zwracany jednorazowo, przy wdrożeniu,
  w którym rola dostaje token po raz pierwszy.

### Generowanie tokenów

Tokeny powstają automatycznie podczas wdrożenia (`POST /api/deployment/apps/{id}/deployments`)
dla ról, których nie ma jeszcze w rejestrze. Odpowiedź zawiera `login_urls` oraz
`credentials_returned_once`. Odpowiedzi nie da się odtworzyć: zapisz linki od razu
w menedżerze haseł. Jeśli wdrożenie nie zwróciło linku dla roli, Studio nie ma jak go
odzyskać (przechowuje tylko skrót).

### Rotacja tokenu roli

Runtime z `RuntimeAuthManager` umożliwia administratorowi obrócenie legacy tokenu bez
edycji pliku rejestru ani ponownego wdrożenia:

1. Zaloguj się do Runtime na indywidualne konto administratora i otwórz „Konto i dostęp” →
   „Tokeny zgodności”.
2. Sprawdź, które integracje używają tokenu, i wybierz „Obróć token”. Potwierdź dopiero po
   przygotowaniu aktualizacji tych integracji.
3. Runtime natychmiast unieważnia stary token i pokazuje jego zamiennik tylko raz. Zapisz
   nowy sekret w menedżerze haseł i przekaż go wyłącznie do uprawnionych integracji.
4. Nowy token zachowuje dotychczasową rolę i przejściowy `user_id`, aby sama rotacja nie
   zmieniała zakresu `own` istniejących rekordów. Nadal jest to wspólna tożsamość roli, a
   nie indywidualne konto użytkownika.
5. Zamiennik wygasa po 90 dniach. Zaktualizuj integracje do logowania kontami/sesjami przed
   tym terminem. Sprawdź działanie integracji i odczyt starym tokenem (`401`).

Poświadczenie można też jawnie unieważnić bez wydawania zamiennika. Odzyskanie starszej
bazy lub wydania sprzed rotacji może przywrócić aktywny wpis starego tokenu; po odtworzeniu
sprawdź listę tokenów i ponownie go unieważnij. Sama rotacja nie jest migracją danych ani
zakończeniem SEC-02.
- Poprzednie wydania zachowują własny `auth.json` ze skrótem starego tokenu, a ich osobne
  bazy mogą też zachować aktywny wpis. `deployment-rollback` do wdrożenia sprzed rotacji
  może przywrócić działanie starego tokenu; po wycieku nie wykonuj takiego rollbacku bez
  ponownego unieważnienia starego tokenu i sprawdzenia dostępu.
- Nie sprawdzono, czy ponowne wdrożenie tej samej wersji jest dozwolone; jeśli nie,
  opublikuj nową wersję i wdróż ją.

### Bezpieczne przechowywanie tokenów

- Linki logowania trzymaj wyłącznie w menedżerze haseł. Nie wysyłaj ich e-mailem, czatem
  ani nie zapisuj w repozytorium, zgłoszeniach i logach.
- Token jest w części `#` adresu. Nie trafia do serwera w żądaniu, ale może zostać
  w historii przeglądarki; po zalogowaniu usuń go z historii i zakładek.
- Ogranicz dostęp do `BUSINESS_STUDIO_DATA_ROOT` (rejestr tokenów i klucz HMAC limitowania
  logowania) oraz do kopii tego katalogu. Skróty tokenów nie są tokenami, a klucz HMAC
  chroni identyfikatory kont i adresów w tabeli limitów logowania.
- Nie udostępniaj jednego tokenu wielu osobom, jeśli rola ma zakres `own` — wszyscy
  widzą wtedy te same rekordy.
- Udostępniaj aplikację tylko w sieci zarządzanej (LAN/Tailscale) albo za TLS.

### Postępowanie przy wycieku tokenu

1. Ustal, której roli dotyczy token, i ogranicz dostęp sieciowy do aplikacji, jeśli to możliwe.
2. Wykonaj rotację tokenu roli (procedura wyżej).
3. Sprawdź, czy poprzedni Runtime został zatrzymany (pole `previous_runtime_stop_warning`
   w odpowiedzi wdrożenia); jeśli nie, zatrzymaj go ręcznie.
4. Przejrzyj zdarzenia bezpieczeństwa i historię audytu. Nowy auth API audytuje część
   zdarzeń kont i sesji, ale starsze działania legacy nie wskazują konkretnej osoby;
   ustalenie zakresu nadużycia może być niemożliwe.
5. Poinformuj klienta i właściciela produktu zgodnie z obowiązującymi zasadami.
6. Zgłoś incydent do backlogu SEC-02.

### Indywidualne konta Runtime — API przejściowe

Runtime z `RuntimeAuthManager` dodaje konta o unikalnych UUID, hasła weryfikowane przez
scrypt, sesje cookie `HttpOnly`/`SameSite=Lax` z domyślną flagą `Secure`, token CSRF,
wygaśnięcie sesji po 12 godzinach lub 30 minutach bezczynności, rotację i wylogowanie.
Administrator może zapraszać konta, przypisywać rolę Blueprintu, blokować konta,
unieważniać sesje i stare tokeny roli. Dostępne są również jednorazowe tokeny zaproszeń
i resetowania hasła (ważne odpowiednio 48 godzin i godzinę), limit prób logowania oraz
zdarzenia bezpieczeństwa. Tabele auth są tworzone przy starcie Runtime w bazie danej
instalacji; nie są współdzielone pomiędzy aplikacjami klientów.

Publiczne ścieżki API:

- `GET /api/runtime/auth/status` — informacja, czy skonfigurowano pierwsze konto.
- `POST /api/runtime/auth/bootstrap` — jednorazowe utworzenie pierwszego administratora;
  wymaga aktywnego legacy Bearer z rolą administratora i danych `email`, `display_name`,
  `password`.
- `POST /api/runtime/auth/login` — logowanie konta przez `email` i `password`; Runtime
  ustawia sesyjne cookies.
- `POST /api/runtime/auth/accept-invite` — przyjęcie jednorazowego zaproszenia i ustawienie
  hasła.
- `POST /api/runtime/auth/password-reset` — użycie jednorazowego tokenu resetu.
- `POST /api/runtime/auth/legacy/password-reset` — awaryjne wydanie tokenu resetu przez
  aktywny legacy Bearer administratora.

Pozostałe trasy wymagają sesji lub — wyłącznie w okresie migracji — działającego tokenu
Bearer. Dla zapisu przez sesję wymagany jest nagłówek `X-CSRF-Token` równy wartości
cookie `business_studio_csrf`. Odpowiedzi auth mają `Cache-Control: no-store`.
`BUSINESS_STUDIO_AUTH_COOKIE_SECURE` domyślnie ma wartość `true`; nie ustawiaj `false`
przy HTTPS ani na serwerze. Wartość `false` jest przeznaczona wyłącznie do lokalnych
testów po HTTP.
Administrator korzysta z `GET /api/runtime/auth/users`, `POST .../invites`,
`PATCH .../users/{user_id}`, `POST .../users/{user_id}/password-reset`,
`GET .../legacy-tokens`, `POST .../legacy-tokens/{token_id}/rotate`,
`DELETE .../legacy-tokens/{token_id}` i `GET .../security-events`. Runtime UI udostępnia
ekrany kont, użytkowników, sesji, tokenów zgodności i zdarzeń bezpieczeństwa.

Tokeny zaproszenia i resetu są zwracane jednorazowo w treści odpowiedzi administracyjnej;
nie wysyłamy ich e-mailem. Przekazuj token odbiorcy poza repozytorium, logami i
niezabezpieczonym czatem. Nie zapisuj odpowiedzi w logach. Token legacy może pozostać
aktywny do chwili jawnego unieważnienia; nie ma automatycznego wygaśnięcia. Po jego
unieważnieniu stare integracje używające Bearera przestaną działać.

Uprawnienia kont wynikają z przypisanej roli Blueprintu. `own` dla nowych rekordów
korzysta z UUID zalogowanego użytkownika. Nie przypisujemy automatycznie starych rekordów
zapisanych pod wspólnym `user_id` roli do nowego konta, ponieważ wymaga to decyzji
właściciela danych. Do czasu ustalenia i przetestowania tej migracji stare i nowe rekordy
mogą mieć różne zachowanie zakresu `own`.

Ten przyrost nie obejmuje jeszcze ekranu logowania, UI administracyjnego, e-mailowego
odzyskiwania kont, MFA, indywidualnych nadpisań uprawnień, automatycznego terminu
wygaśnięcia tokenów legacy ani migracji właścicieli starych danych. SEC-02 pozostaje
otwarte i blokuje produkcję. Szczegóły oraz procedury: `docs/audit/SEC-02_RUNTIME_AUTH.md`.

## Obraz Runtime

`Dockerfile.runtime` buduje statyczny Runtime UI w Node 22, a następnie kopiuje je do
minimalnego obrazu Python 3.12. Kontener działa jako nieuprzywilejowany UID 10001.
Compose nie publikuje portu PostgreSQL. Runtime przyjmuje losowy port hosta, domyślnie
wiązany z loopback, i wymaga tokenu Bearer wygenerowanego dla roli Blueprintu.

Studio powinno być uruchomione z katalogiem repozytorium dostępnym jako kontekst Docker
oraz z dostępem do tego samego katalogu wdrożeń z poziomu demona Docker. Deployment
Manager nie buduje jeszcze konfiguracji Caddy ani certyfikatów TLS.

Ograniczenia kontenerów w generowanym Compose (SEC-06):

- Runtime: system plików tylko do odczytu (`read_only`), `/tmp` jako `tmpfs` 64 MiB
  (`noexec,nosuid,nodev`), `cap_drop: [ALL]`, `no-new-privileges`, `mem_limit: 768m`,
  `pids_limit: 256`. Zapis stanu idzie wyłącznie na wolumin `/state`.
- PostgreSQL: `read_only`, `tmpfs` dla `/tmp` (64 MiB) i `/var/run/postgresql` (8 MiB),
  `cap_drop: [ALL]` z `cap_add` ograniczonym do `CHOWN`, `DAC_OVERRIDE`, `SETGID`,
  `SETUID` (entrypoint startuje jako root, poprawia właściciela katalogów, wchodzi do
  istniejącego katalogu danych `0700` i obniża uprawnienia przez gosu; bez
  `DAC_OVERRIDE` restart na istniejącym woluminie się nie udaje), `no-new-privileges`
  i `pids_limit: 512`. Bez limitu pamięci, bo nie został zmierzony.
- Oba kontenery: rotacja logów `json-file` (5 × 10 MB).

Kontener Studio (`deploy/studio/compose.yaml`) działa jako `10001:10001` z `read_only`,
`/tmp` jako `tmpfs` 64 MiB, `cap_drop: [ALL]`, `no-new-privileges` i rotacją logów. Pisze
wyłącznie do `BUSINESS_STUDIO_DATA_ROOT`. Limitów pamięci i PID nie ustawiono, bo nie
zostały zmierzone (Live Preview uruchamia osobne procesy).

CI (`runtime-image`) wykonuje prawdziwe wdrożenie wygenerowanym Compose na danych
syntetycznych (`backend/tests/test_compose_hardening.py`, `BUSINESS_STUDIO_DOCKER_SMOKE=1`)
i sprawdza ograniczenia przez `docker inspect`, odpowiedź API Runtime, zapis stanu
licencji oraz `pg_dump`, próbę odtworzenia i restart PostgreSQL z odebranymi capabilities.
Test Studio (`test_studio_install.py`) uruchamia kontener z opcjami z `compose.yaml`. Limit 768 MiB nie był mierzony na Raspberry Pi pod obciążeniem.

Obrazy bazowe są przypięte digestem indeksu wieloarchitekturowego (amd64 i arm64):
`node:22-bookworm-slim` i `python:3.12-slim` w obu Dockerfile oraz `postgres:16` w
generowanym Compose (`POSTGRES_IMAGE` w `backend/studio/deployments.py`) i w teście
ARM64 (`build-multiarch.yml`). Test `backend/tests/test_image_pinning.py` pilnuje, by
żaden `FROM` ani obraz bazy nie wrócił do pływającego tagu.

Nowe digesty dla tych samych tagów proponuje Dependabot (`.github/dependabot.yml`, co
tydzień). Grupa `base-images` ma `group-by: dependency-name`, więc aktualizacja jednego
obrazu ze wszystkich katalogów (`/deploy`, `/deploy/studio`, `/deploy/postgres`) trafia
do jednego PR-a, a różne obrazy do osobnych PR-ów: zwykle do trzech (`node`, `python`,
`postgres`). Dzięki temu `python:3.12-slim` i `node:22-bookworm-slim` zmieniają się w
obu Dockerfile naraz.

Jeśli mimo to ten sam obraz przyjdzie w dwóch PR-ach (GitHub tworzy osobne PR-y m.in.
przy niezgodnych ograniczeniach wersji), test `test_same_base_image_digest_in_every_dockerfile`
będzie czerwony w obu. Procedura: wybierz jeden z PR-ów, ręcznie wpisz ten sam digest
w drugim Dockerfile na jego gałęzi, poczekaj na zielone CI, scal go i zamknij drugi PR
(Dependabot sam zamyka PR, którego zmiana jest już w `main`). Zmiany wersji głównej i pomocniczej (np. `postgres:17`,
`python:3.13`) są pomijane i pozostają świadomą, ręczną zmianą. Obraz PostgreSQL jest
zapisany w pliku referencyjnym `deploy/postgres/Dockerfile`, którego nikt nie buduje:
Dependabot nie zmienia kodu Pythona. Gdy jego PR podbije ten plik, test
`test_image_pinning.py` padnie, dopóki w tym samym PR nie zostaną zaktualizowane
`POSTGRES_IMAGE` i dwa wpisy w `build-multiarch.yml`. Scalenie dopiero po zielonym CI
(`runtime-image`, `backend-postgres`, ARM64 smoke). Istniejące wdrożenia dostają nowy
obraz bazy dopiero przy kolejnym wdrożeniu.

## Budowa na ARM64 (Raspberry Pi 5)

Środowiskiem docelowym jest Raspberry Pi 5 (`linux/arm64`). Workflow
`.github/workflows/build-multiarch.yml` buduje oba Dockerfile'e (`deploy/Dockerfile.runtime`
i `deploy/studio/Dockerfile`) dla `linux/amd64` i `linux/arm64` oraz uruchamia prosty
smoke test obrazu arm64 przez QEMU. Obrazy nie są publikowane w rejestrze.

**Uwaga:** emulacja QEMU NIE jest pełnym potwierdzeniem działania na fizycznym
Raspberry Pi 5. Sprawdza tylko, że obraz się buduje i że podstawowe zależności się
importują. Wydajność, pamięć, obsługa dysku NVMe i zachowanie PostgreSQL pod obciążeniem
wymagają testu na prawdziwym urządzeniu.

## Odbiorcy migawek raportów e-mailem (#242)

Migawki raportów są wysyłane wyłącznie do adresów zatwierdzonych przez administratora
wdrożenia. Listę trzyma prywatny plik
`$BUSINESS_STUDIO_DATA_ROOT/apps/<app_id>/report-recipients.json`. Deployment Manager
tworzy go przy pierwszym wdrożeniu jako pustą listę (`{"version": 1, "groups": []}`,
wysyłka wyłączona), montuje go do Runtime tylko do odczytu i przekazuje jego GID
(`group_add`). Wymagania co do praw są takie same jak dla `webhook-secrets.json`:
`0640`, prywatna grupa, bez dowiązań symbolicznych.

```json
{
  "version": 1,
  "groups": [
    {
      "id": "zarzad",
      "label": "Zarząd",
      "addresses": ["zarzad@example.test"],
      "roles": ["kierownik"]
    }
  ]
}
```

- Do 32 grup, do 50 adresów w grupie. Adresy to zwykłe adresy ASCII bez nazwy
  wyświetlanej.
- `roles` to role Blueprintu, które mogą wybrać grupę w harmonogramie. Sam dostęp do
  raportu (READ) nie wystarcza.
- Niepoprawny plik (nieznana wersja lub pole, zły adres, nieznana rola, pusta grupa)
  zatrzymuje start Runtime. Komunikat nie zawiera adresów.
- Po zmianie pliku uruchom ponownie Runtime. Usunięcie grupy albo roli zatrzymuje także
  wysyłki, które już czekają w kolejce.
- Dane logowania SMTP są konfigurowane osobno, jako sekrety połączenia integracji,
  nigdy w tym pliku, w Blueprincie ani w logach.
- Audyt zmian i wysyłek: `GET /api/runtime/reports/delivery-audit` (administrator).

## Webhooki przychodzące — konfiguracja tymczasowa

Wersja 10.5 obsługuje tylko przychodzące webhooki uruchamiające workflow. Każdy workflow
musi mieć trigger `webhook`, unikalny `webhook_id`, zadeklarowane parametry i jawny
`run_as_role`. Blueprint zawiera identyfikator i schemat parametrów, ale nigdy sekret.

Sekret konfiguruje administrator instalacji na serwerze w pliku:
`$BUSINESS_STUDIO_DATA_ROOT/apps/<app_id>/webhook-secrets.json` (domyślny katalog danych:
`~/.business-studio`). Deployment Manager tworzy plik przy pierwszym wdrożeniu i montuje go
tylko do odczytu do Runtime. Na systemie Linux plik musi mieć uprawnienia `0640`, prywatną
grupę o GID różnym od `0`, a katalog aplikacji pozostaje `0700`. Compose dodaje GID pliku
do kontenera Runtime (UID `10001`), aby mógł odczytać sekret. Nie udostępniaj tej grupy ani
katalogu danych innym kontom.
Runtime odrzuca dowiązania symboliczne i wymaga, aby wskazany plik sekretów znajdował się
w tym samym katalogu `/config`, co pliki wdrożeniowe.
Mechanizm praw POSIX został zaprojektowany pod docelowe wdrożenia Linux/ARM64 i Linux/AMD64;
wdrożenie przez Docker Desktop na Windows nie zostało jeszcze zweryfikowane.

Przykład zawartości (wygeneruj własny sekret, nie używaj przykładowego):

```json
{
  "customer_created": {
    "secret": "<co najmniej 32 znaki losowego sekretu>",
    "timestamp_tolerance_seconds": 300,
    "rate_limit_per_minute": 120
  }
}
```

Po zmianie pliku uruchom ponownie Runtime, aby wczytał konfigurację. Zachowaj jego
uprawnienia i grupę; po zmianie GID trzeba ponownie wdrożyć aplikację, aby odświeżyć
`group_add`. W razie wycieku natychmiast wymień sekret (bez okresu nakładania), zatrzymaj
lub ogranicz endpoint i sprawdź audyt zewnętrznej usługi. Nie zapisuj sekretu w Git,
Blueprint, zgłoszeniu ani logach. Mechanizm nie ma UI do zarządzania sekretami ani
rotacji bez restartu.

### Kontrolowana rotacja sekretu (#247)

Do planowej rotacji służy wersjonowany format pliku (`format_version: 2`). Przez krótki,
jawnie ograniczony czas Runtime przyjmuje podpis nowym albo poprzednim sekretem.
Dotychczasowy format (mapa `webhook_id` → konfiguracja) nadal działa, ale nie przyjmuje pól
rotacji.

```json
{
  "format_version": 2,
  "webhooks": {
    "customer_created": {
      "secret": "<nowy sekret, co najmniej 32 znaki>",
      "previous_secret": "<dotychczasowy sekret>",
      "previous_secret_expires_at": "2026-12-14T12:00:00+01:00",
      "timestamp_tolerance_seconds": 300,
      "rate_limit_per_minute": 120
    }
  }
}
```

Zasady sprawdzane przy starcie Runtime (błąd zatrzymuje start, a komunikat nie zawiera
wartości sekretów):

- `previous_secret` i `previous_secret_expires_at` występują razem.
- Termin ma strefę czasową i jest najwyżej 7 dni od momentu wczytania pliku.
- Poprzedni sekret różni się od bieżącego.
- Nieznana wersja formatu, nieznane pola i pola rotacji w starym formacie są odrzucane.
- Plik nadal musi być zwykłym plikiem `0640` z prywatną grupą, bez dowiązań symbolicznych.

Kolejność rotacji:

1. Wygeneruj nowy sekret. W pliku ustaw go jako `secret`, a dotychczasowy przenieś do
   `previous_secret` z terminem `previous_secret_expires_at` (np. za 24 godziny).
2. Uruchom ponownie Runtime. Od tej chwili przyjmowane są podpisy oboma sekretami.
3. Przełącz nadawcę webhooka na nowy sekret przed upływem terminu i sprawdź historię
   dostarczeń (`GET /api/runtime/webhooks/<webhook_id>/deliveries`).
4. Po terminie poprzedni sekret jest odrzucany (`401`) także bez restartu.
5. Usuń `previous_secret` i `previous_secret_expires_at` z pliku i ponownie uruchom
   Runtime, aby stary sekret nie leżał na dysku.

Wycofanie rotacji przed terminem: przywróć stary sekret jako `secret`, usuń pola
`previous_*` i uruchom ponownie Runtime.

Endpoint przyjmuje wyłącznie `POST /api/runtime/webhooks/<webhook_id>` z
`Content-Type: application/json`, nagłówkiem `Idempotency-Key` (1–128 znaków z zakresu
`A-Z a-z 0-9 . _ ~ : -`), znacznikiem czasu w sekundach Unix w
`X-Business-Studio-Timestamp` i podpisem
`X-Business-Studio-Signature: sha256=<hex HMAC-SHA256>`. Podpis oblicz dla dokładnych bajtów
żądania jako HMAC-SHA256(secret, `timestamp + "." + idempotency_key + "." + raw_body`).
Klucz idempotencji jest częścią podpisu, więc nie można zmienić go przy ponowieniu
przechwyconego żądania. Okno czasu wynosi domyślnie
300 sekund (konfigurowalne 30–3600), treść jest ograniczona do 1 MiB, a żądanie może
zawierać tylko zadeklarowane parametry workflow. Ten endpoint jako jedyny pomija token
Bearer — pozostałe ścieżki Runtime nadal go wymagają. Historia dostarczeń jest dostępna
wyłącznie administratorowi przez `GET /api/runtime/webhooks/<webhook_id>/deliveries`.

Ten sam klucz idempotencji i te same bajty treści zwracają wcześniej utworzone zadanie;
ponowne użycie klucza z inną treścią zwraca `409`. Limity 1–600 żądań/minutę są liczone
per webhook po poprawnej weryfikacji podpisu. Są przechowywane skróty klucza i treści oraz
metadane zadania, nigdy surowy klucz idempotencji, surowe body ani sekret. Zadeklarowane
parametry pozostają w trwałej kolejce do zakończenia zadania, a dane terminalnych zadań
podlegają jej retencji; nie wysyłaj zbędnych danych osobowych. `run_as_role` nie identyfikuje
zewnętrznego użytkownika i nie daje indywidualnego audytu (SEC-02 pozostaje otwarte).

Przed wystawieniem endpointu poza zaufaną sieć skonfiguruj HTTPS/TLS i limitowanie
połączeń według źródłowego IP na reverse proxy. Runtime ma limit per webhook i rozmiaru
treści, ale nie realizuje limitu IP; ochrona przed zalewem nieprawidłowo podpisanych
żądań zależy od proxy. Wychodzące webhooki, UI konfiguracji połączeń, dostarczanie sekretów
bez restartu i produkcyjne odbiory pozostają poza tym podetapem.
