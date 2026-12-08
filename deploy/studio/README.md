# Testowa instalacja Business Studio na Raspberry Pi

Ten pakiet uruchamia Builder na `127.0.0.1:8770` i jeden aktywny Live Preview na
`127.0.0.1:8790`. Studio jest dostępne przez Tailscale Serve na porcie 8444, a podgląd
pod stałym adresem HTTPS na porcie 8445. Nie jest potrzebna baza PostgreSQL ani dostęp
do gniazda Dockera. Każdy podgląd używa osobnej, tymczasowej bazy SQLite.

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

Zbuduj i uruchom Studio:

```bash
sudo install -d -o 10001 -g 10001 /var/lib/business-studio/previews
cd /opt/business-studio
sudo docker compose --env-file deploy/studio/.env -f deploy/studio/compose.yaml up -d --build
```

Sprawdź usługę:

```bash
curl --fail http://127.0.0.1:8770/healthz
sudo docker compose --env-file deploy/studio/.env -f deploy/studio/compose.yaml logs --tail=80
```

## Przełączenie adresów Tailscale

Przed zmianą sprawdź obecne przekierowania:

```bash
sudo tailscale serve status
```

Po zatrzymaniu starych usług opisanym niżej skieruj porty do Studio i jego podglądu:

```bash
sudo tailscale serve --bg --https=8444 http://127.0.0.1:8770
sudo tailscale serve --bg --https=8445 http://127.0.0.1:8790
sudo tailscale serve status
```

Otwórz `https://<MagicDNS-tego-Pi>:8444`. Przycisk **Uruchom Live Preview** otwiera
podgląd na `https://<MagicDNS-tego-Pi>:8445`. Działa jeden aktywny podgląd naraz;
odświeżenie zastępuje jego tymczasową bazę SQLite.

## Zastąpienie usług CCRM

Przed wyłączeniem panelu wydawcy wykonaj jego własny zaszyfrowany eksport i zanotuj
obecne przekierowania Tailscale Serve:

```bash
sudo mkdir -p /root/ccrm-backup
sudo ccrm-centrum eksport /root/ccrm-backup/centrum-before-business-studio.ccrm-kopia
sudo tailscale serve status
```

Po potwierdzeniu, że plik kopii został utworzony, zatrzymaj usługi starego centrum,
konfiguratora i podglądu:

```bash
sudo systemctl disable --now ccrm-konfigurator ccrm-podglad ccrm-centrum
```

To zatrzymuje panel wydawcy CCRM dostępny przez port 8444 oraz jego konfigurator i podgląd
8445. Produkcyjne CRM-y na portach 443/8443 nie są zatrzymywane ani modyfikowane. Te
polecenia nie kasują `/opt/ccrm` ani `/var/lib/ccrm-wydawca`; mogą tam być klucze i dane
potrzebne do zarządzania wdrożeniami klientów. Usuń je osobno dopiero po wykonaniu kopii
i potwierdzeniu, że nie będą już potrzebne.

Jeśli trzeba wrócić do CCRM, zatrzymaj Studio, ponownie włącz odpowiednie usługi CCRM
i ustaw Tailscale Serve z powrotem na ich poprzednie adresy. Zanotuj je przed przełączeniem.
