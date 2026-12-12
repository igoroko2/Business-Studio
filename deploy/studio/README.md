# Testowa instalacja Business Studio na Raspberry Pi

Ten pakiet uruchamia Builder na `127.0.0.1:8770` i jeden aktywny Live Preview na
`127.0.0.1:8790`. Studio jest dostępne przez Tailscale Serve na porcie 8444, a podgląd
pod stałym adresem HTTPS na porcie 8445. Rejestr projektów Buildera i historia szkiców
trafiają do `/var/lib/business-studio/projects.sqlite3`; nie jest potrzebna osobna baza
PostgreSQL dla samego Studio ani dostęp do gniazda Dockera. Każdy podgląd używa oddzielnej,
tymczasowej bazy SQLite. Wdrożone aplikacje klientów nadal korzystają z PostgreSQL.

Kontener montuje trwały `/var/lib/business-studio`, aby zachować projekty po aktualizacji
obrazu. Uwzględnij `projects.sqlite3` w backupie Studio. Nie kopiuj aktywnego pliku bazy
zwykłym `cp`; do kopii SQLite użyj API backupu SQLite lub zatrzymaj Studio na czas kopii.

Kontener korzysta z sieci hosta, aby proces podglądu mógł słuchać na loopback i działać
z Tailscale Serve. Nie publikuje portów na LAN ani w Internecie. W Compose nie ma montowania
Docker socketu ani klucza Deployment Managera.

Builder nie ma własnego logowania. Przed włączeniem Tailscale Serve ogranicz regułami ACL
dostęp do tego Raspberry Pi do swoich urządzeń/konta Tailscale. Nie włączaj Tailscale Funnel.

## Wymagania

- Raspberry Pi OS 64-bit, Docker Engine z Compose v2 oraz działający Tailscale.
- Repozytorium pobrane na Pi do `/opt/business-studio`.
- Wolne lokalne porty 8770 i 8790.

Obraz buduje na Pi interfejs Buildera i Runtime UI dla jego architektury ARM64.

## Pierwsze wdrożenie przez Git

Jeśli repozytorium nie jest jeszcze na Pi:

```bash
sudo git clone https://github.com/igoroko2/Business-Studio.git /opt/business-studio
sudo chown -R "$USER":"$(id -gn)" /opt/business-studio
```

Przy kolejnych wdrożeniach:

```bash
cd /opt/business-studio
git fetch origin
git switch main
git pull --ff-only origin main
```

Wygeneruj klucz Live Preview i utwórz lokalny plik środowiska:

```bash
cd /opt/business-studio
cp deploy/studio/.env.example deploy/studio/.env
openssl rand -hex 32
nano deploy/studio/.env
```

Wklej wynik `openssl rand -hex 32` jako wartość `BUSINESS_STUDIO_PREVIEW_KEY`.
Wartość `BUSINESS_STUDIO_PREVIEW_PUBLIC_URL` ustaw na adres MagicDNS tego Raspberry Pi,
na przykład `https://raspberrypi.twoja-siec.ts.net:8445`. Plik `.env` jest ignorowany
przez Git i nie należy go commitować.

## Connection Manager — konfiguracja opcjonalna

Menedżer połączeń integracji jest domyślnie wyłączony. Włącz go tylko na zaufanym
środowisku Buildera dostępnym przez HTTPS i ograniczonym regułami Tailscale ACL. Nie
udostępniaj portu Buildera publicznie ani nie włączaj Funnel. Panel używa wspólnego,
administracyjnego klucza dostępu; do wdrożenia SEC-02 nie ma indywidualnych kont ani
identyfikacji użytkownika w audycie. Każdy posiadacz tego klucza może zarządzać połączeniami
wszystkich projektów tej instalacji. To rozwiązanie nie jest mechanizmem uwierzytelniania
dla aplikacji klientów.

Wygeneruj oddzielny klucz dostępu oraz klucz Fernet. Pole `FERNET_KEYS` przyjmuje klucze
oddzielone przecinkami; pierwszy jest używany do nowych zapisów, pozostałe służą wyłącznie
do odczytu podczas rotacji:

```bash
openssl rand -hex 32
python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())'
```

Wpisz je lokalnie do `deploy/studio/.env`:

```dotenv
BUSINESS_STUDIO_CONNECTIONS_ACCESS_KEY=<oddzielny-losowy-klucz>
BUSINESS_STUDIO_CONNECTIONS_FERNET_KEYS=<klucz-fernet>
```

Nie używaj klucza Preview ani klucza GitHub jako któregokolwiek z tych sekretów. Ogranicz
dostęp do `.env` (np. `chmod 600 deploy/studio/.env`), zachowaj kopię klucza Fernet w
menedżerze sekretów lub zaszyfrowanym backupie poza Raspberry Pi i nigdy nie zapisuj go
w repozytorium, Blueprint, logach ani zgłoszeniach. Utrata wszystkich kluczy Fernet oznacza
trwałą utratę zapisanych poświadczeń integracji. Backup bazy `integration-connections.sqlite3`
i kluczy szyfrujących musi być wykonywany razem i przechowywany z ograniczonym dostępem.

## Konektor REST — tylko Live Preview testowe

Podetap 10.4 udostępnia deklaratywne akcje HTTPS przez rzeczywisty Runtime w Live Preview.
Na tym etapie nie traktuj ich jako konfiguracji produkcyjnej wdrożenia klienta.
Do wykonania przepływu trzeba mieć aktywne połączenie `test` w projekcie oraz wskazać
jego nazwę w kroku REST. Poświadczenia `production` nigdy nie trafiają do Live Preview.

Origin jest konfiguracją administratora serwera i nie może pochodzić z Blueprintu.
Ustaw dokładną mapę `integration-id@version` do HTTPS originu w `.env`, np.:

```dotenv
BUSINESS_STUDIO_REST_ORIGIN_ALLOWLIST={"vendor.crm@1.2.3":"https://api.vendor.example"}
```

Origin nie może zawierać ścieżki, query, poświadczeń ani wildcardów. Konektor odrzuca
adresy prywatne/loopback/link-local i DNS, w którym choć jedna odpowiedź nie jest publiczna.
Formy IPv6 zawierające adres IPv4 (`::ffff:a.b.c.d`, NAT64 `64:ff9b::/96`, przestarzałe
`::a.b.c.d`, 6to4) są oceniane także po tym adresie IPv4, a multicast jest zawsze blokowany.

Usługę self-hosted w sieci prywatnej (#257) dopuszcza wyłącznie jawny wpis z dokładnymi
adresami IP tej usługi (do 16, bez zakresów CIDR):

```dotenv
BUSINESS_STUDIO_REST_ORIGIN_ALLOWLIST={"vendor.crm@1.2.3":{"origin":"https://crm.firma.lan:8443","private_addresses":["10.0.0.5"]}}
```

Zatwierdzenie dotyczy tylko tego originu: inna integracja nie dostanie się pod ten adres,
a nazwa hosta rozwiązana do innego adresu prywatnego jest nadal odrzucana. Loopback,
link-local (w tym metadane chmury `169.254.169.254`), multicast i adresy nieokreślone
nie mogą zostać zatwierdzone. Dla prywatnego adresu IP jako originu podaj go także w
`private_addresses`.
Po sprawdzeniu DNS łączy się z przypiętym adresem IP, a TLS nadal weryfikuje nazwę hosta.
Nie używa proxy ze zmiennych środowiska, nie podąża za przekierowaniami, ogranicza timeout,
żądania/minutę i wielkość request/response, i nie ponawia automatycznie operacji.
Odpowiedź HTTP błędu nie jest logowana ani zwracana; workflow otrzymuje jedynie bezpieczny
komunikat o klasie błędu/statusie.

### Poczta SMTP (podetap 10.6)

Produkcyjny provider e-mail (`business-studio.email-smtp`) wysyła wiadomości wyłącznie do
serwera wskazanego przez administratora instalacji. Adres serwera nie może pochodzić z
Blueprintu. Ustaw w `.env` dokładną mapę `integration-id@version` na adres serwera:

```dotenv
BUSINESS_STUDIO_SMTP_SERVER_ALLOWLIST={"business-studio.email-smtp@1.0.0":"smtps://smtp.example.com"}
```

- Dozwolone są tylko `smtps://host[:port]` (TLS od początku, domyślnie port 465) i
  `smtp+starttls://host[:port]` (STARTTLS, domyślnie 587). Czysty `smtp://`, ścieżki,
  query, poświadczenia w adresie i wildcardy są odrzucane. Certyfikat serwera i nazwa
  hosta są zawsze weryfikowane.
- Poświadczenia trzymaj w połączeniu `production` w Connection Managerze, nigdy w
  Blueprincie ani w `.env`: `from_address` (wymagany), oraz `username` i `password`
  (oba albo żadne). Login i hasło mogą zawierać wyłącznie znaki ASCII; inne znaki są
  odrzucane przy walidacji połączenia, bez ujawniania wartości.
- W Live Preview i w środowisku testowym akcja e-mail trafia wyłącznie do testowego
  sinka i nie otwiera połączeń sieciowych.
- Ruch wychodzący: Studio działa z `network_mode: host`, a Runtime musi móc połączyć się
  z serwerem SMTP na wskazanym porcie. Polityka egress (firewall) jest po stronie
  administratora serwera.
- Semantyka dostawy: wysyłka jest co najwyżej jednokrotna. Błąd przed wysłaniem treści
  wiadomości (odmowa połączenia, timeout, TLS, odpowiedź 4xx, także na polecenie `DATA`)
  jest ponawiany przez kolejkę z backoffem. Odpowiedź 5xx przed treścią kończy job bez
  ponawiania. Brak odpowiedzi po rozpoczęciu wysyłania treści oznacza wynik nieznany: job
  kończy się `failed` z `unknown_effects`, a ponowienie wymaga potwierdzenia administratora.
  Cała wymiana SMTP, od DNS i połączenia po `DATA`, mieści się w jednym limicie czasu
  (maks. 20 s z manifestu i pozostały czas workflow). Po jego upływie połączenie jest
  zamykane, a treść nie jest wysyłana.

Podczas uruchamiania preview wybrane sekrety `test` są odczytywane po stronie serwera,
przekazywane tylko do dedykowanego procesu Runtime i przechowywane w jego prywatnym katalogu
tymczasowym. Zatrzymanie lub sprzątnięcie preview usuwa ten katalog. Na Linux plik jest
tworzony z uprawnieniami `0600`; na Windows ochrona opiera się na ACL katalogu tymczasowego
bieżącego użytkownika. Nie wysyłaj kluczy w Blueprintie, zgłoszeniach ani logach.

Przykładowy wpis (własny, zaufany manifest serwera) używa deklaracji bez base URL-a:

```json
{
  "id": "vendor.crm",
  "version": "1.2.3",
  "type": "rest",
  "rest_auth": {"method": "bearer", "api_key_field": "token"},
  "actions": [{
    "id": "get_customer",
    "name": "Pobierz klienta",
    "inputs": [{"id": "customer_id", "label": "ID klienta", "required": true}],
    "outputs": [{"id": "label", "label": "Nazwa"}],
    "rest": {
      "method": "GET",
      "path": "/customers/{customer_id}",
      "response_fields": {"label": "/data/name"}
    }
  }]
}
```

Kompletny manifest wymaga też `manifest_version`, `category`, `compatibility`,
`auth_methods`, `credential_fields` i pozostałych wymaganych pól schematu. Allowlista hostów
pozostaje poza manifestem i Blueprintem. Paginacja kursorem ograniczona jest do 100 stron,
10 000 elementów i 4 MiB danych.

Rotacja klucza Fernet:

1. Zrób zaszyfrowany backup bazy Connection Manager i zachowaj stary klucz.
2. Wygeneruj nowy klucz Fernet i tymczasowo ustaw listę `NOWY,STARY` w `.env`.
3. Uruchom ponownie Studio i wywołaj `POST /api/connections/encryption/rotate` z nagłówkiem
   `X-Studio-Connections-Key` ustawionym na klucz administracyjny. Odpowiedź `rotated` podaje
   liczbę ponownie zaszyfrowanych połączeń, bez ujawniania poświadczeń.
4. Sprawdź połączenia testowe, wykonaj backup, a następnie usuń stary klucz z listy i uruchom
   Studio ponownie. Nie usuwaj starego klucza z kopii zapasowych, dopóki nie upłynie ich
   retencja.

Rotacja poświadczeń dostawcy nie unieważnia starego tokena u dostawcy. Unieważnij go osobno
w panelu dostawcy po zapisaniu i zweryfikowaniu nowej wartości. Wyłączenie połączenia blokuje
użycie w Business Studio, ale również nie odwołuje tokena zewnętrznego. Test połączenia jest
dostępny wyłącznie dla środowiska `test`; poświadczeń `production` nie wolno wysyłać do
test adaptera. Do czasu wdrożenia trwałego zarządzania sekretami, indywidualnej identyfikacji
użytkowników i bezpiecznych konektorów nie podłączaj panelu do rzeczywistych danych klientów.

## Backup i odinstalowanie panelu CCRM

Port 8444 prowadzi do całego Centrum Wydawcy. Najpierw wykonaj jego zaszyfrowany eksport
i zapisz obecne przekierowania Tailscale Serve:

```bash
sudo mkdir -p /root/ccrm-backup
sudo ccrm-centrum eksport /root/ccrm-backup/centrum-before-business-studio.ccrm-kopia
sudo chmod 600 /root/ccrm-backup/centrum-before-business-studio.ccrm-kopia
sudo tailscale serve status
```

Po potwierdzeniu, że kopia istnieje, zatrzymaj usługi starego centrum, konfiguratora i
podglądu, usuń ich jednostki systemd oraz skrót:

```bash
sudo systemctl disable --now ccrm-konfigurator.service ccrm-podglad.service ccrm-centrum.service
sudo rm -f /etc/systemd/system/ccrm-konfigurator.service /etc/systemd/system/ccrm-podglad.service /etc/systemd/system/ccrm-centrum.service /usr/local/bin/ccrm-centrum
sudo rm -rf /var/lib/ccrm-podglad
sudo systemctl daemon-reload
```

To usuwa aktywne usługi całego panelu wydawcy CCRM oraz jego konfiguratora i podglądu.
Kasuje wyłącznie dedykowany katalog izolowanego podglądu CCRM (`/var/lib/ccrm-podglad`)
wraz z jego testowym CRM-em i bazą. Nie kasuje `/opt/ccrm` ani `/var/lib/ccrm-wydawca`;
mogą tam być potrzebne pliki źródłowe, klucze i dane obsługi klientów. Produkcyjne CRM-y
na portach 443/8443 nie są zatrzymywane ani modyfikowane.

## Uruchomienie Business Studio

Po zwolnieniu portów 8770 i 8790 zbuduj i uruchom Studio:

```bash
cd /opt/business-studio
sudo bash deploy/studio/prepare-data-root.sh
sudo docker compose --env-file deploy/studio/.env -f deploy/studio/compose.yaml up -d --build
```

Helper ustawia właściciela `10001:10001` i tryb `0750` zarówno dla katalogu danych
(`/var/lib/business-studio`), jak i `previews`. Nie zmienia rekurencyjnie właścicieli
istniejących plików. Domyślna ścieżka jest celowo stała; opcjonalny argument helpera służy
testom i dopuszcza wyłącznie `/var/lib/business-studio` albo katalog pod `/tmp`.
Uruchamiaj helper również przed aktualizacją Compose; ponowne uruchomienie przywraca
właściciela i tryb samych katalogów, jeśli zostały zmienione, bez przepisywania właścicieli
plików z danymi.

Sprawdź usługę oraz dostęp Buildera do bazy projektów:

```bash
curl --fail http://127.0.0.1:8770/healthz
curl --fail http://127.0.0.1:8770/api/projects
sudo docker compose --env-file deploy/studio/.env -f deploy/studio/compose.yaml logs --tail=80
```

`/api/projects` powinno zwrócić HTTP 200 (przy świeżej instalacji pustą listę). Następnie
utwórz pierwszy projekt w Builderze, odśwież listę i otwórz projekt ponownie. CI dodatkowo
uruchamia obraz Studio na pustym katalogu z właścicielem `10001:10001`, zapisuje przykładowy
Blueprint, restartuje kontener i sprawdza, że projekt nadal można odczytać.

## Przełączenie adresów Tailscale

Ogranicz dostęp regułami ACL zgodnie z wymaganiami powyżej, a następnie skieruj porty
8444 i 8445 do nowych usług. Pozostałe przekierowania, w tym produkcyjny CRM na 443,
pozostaw bez zmian:

```bash
sudo tailscale serve --bg --https=8444 http://127.0.0.1:8770
sudo tailscale serve --bg --https=8445 http://127.0.0.1:8790
sudo tailscale serve status
```

Otwórz `https://<MagicDNS-tego-Pi>:8444`. Przycisk **Uruchom Live Preview** otwiera
podgląd na `https://<MagicDNS-tego-Pi>:8445`. Działa jeden aktywny podgląd naraz;
odświeżenie zastępuje jego tymczasową bazę SQLite.

## Kolejne aktualizacje

```bash
cd /opt/business-studio
git fetch origin
git switch main
git pull --ff-only origin main
sudo docker compose --env-file deploy/studio/.env -f deploy/studio/compose.yaml up -d --build
```

Jeśli trzeba wrócić do CCRM, zatrzymaj Studio Compose i odtwórz wcześniej zanotowaną
konfigurację Tailscale Serve. Kopia wydawcy, źródła i dane CCRM są zachowane. Usługi
systemd odtworzysz z `/opt/ccrm`, a potem skierujesz Serve na stare porty:

```bash
cd /opt/ccrm
sudo python3 -m ccrm.wydawca instaluj --bez-tailscale
sudo tailscale serve --bg --https=8444 http://127.0.0.1:8770
sudo tailscale serve --bg --https=8445 http://127.0.0.1:8790
```
