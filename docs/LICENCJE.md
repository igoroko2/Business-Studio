# Licencjonowanie Runtime

Runtime weryfikuje licencje offline podpisane Ed25519. Runtime i Studio przechowują wyłącznie klucze publiczne. Prywatny klucz wystawcy pozostaje w narzędziu tools/license_issuer na oddzielnym, zaufanym komputerze; nigdy nie umieszczaj go w Blueprint, Runtime image ani repozytorium.

## Format licencji v2

Licencja to obiekt z polami payload i signature. Podpis jest Base64. Podpisywane bajty to prefiks domeny business-studio/license/v2\n i kanoniczny JSON payloadu: sortowane klucze, kompaktowe separatory, UTF-8 bez uciekania znaków Unicode.

Payload zawiera wymagane pola:

- format_version: 2, product: "business-studio", scope: "runtime";
- key_id, license_id, customer_id, app_id, installation_id;
- issued_at, activated_at, expires_at (daty ISO 8601 ze strefą czasową);
- modules — unikalna lista identyfikatorów modułów (może być pusta).

Każda licencja jest wiązana z konkretnym app_id i installation_id. Niepoprawny podpis, niezgodny produkt, instalacja, aplikacja, zakres lub status klucza oznacza odrzucenie licencji.

## Magazyn zaufanych kluczy

Runtime używa dokumentu business-studio-trust-store, wersja 1. keys zawiera unikalne key_id, 32-bajtowy klucz publiczny Ed25519 zakodowany Base64 oraz status active, retired lub distrusted. Klucze retired nadal weryfikują wcześniej podpisane licencje; distrusted odrzuca wszystkie. Statusu klucza nie można cofnąć do wcześniejszego poziomu. Opcjonalne przypięcie SHA-256 magazynu wykrywa nieautoryzowaną zmianę pliku.

## Wystawianie licencji

Uruchamiaj narzędzie z repozytorium na zaufanym komputerze wystawcy. Domyślny katalog kluczy jest poza repozytorium. Narzędzie odmawia zapisu kluczy wewnątrz repozytorium Git. Hasła są pobierane przez ukryty prompt, a nie z argumentów ani zmiennych środowiskowych.

Przykładowy przebieg:

```text
python -m tools.license_issuer keygen --key-id bs-company-2026
python -m tools.license_issuer backup --key-id bs-company-2026
python -m tools.license_issuer export-public --output trust-store.json
python -m tools.license_issuer sign --key-id bs-company-2026 --customer-id customer-001 --app-id crm-klienta --installation-id <installation-id> --days 365 --output license.json
python -m tools.license_issuer verify --license license.json --trust-store trust-store.json --installation-id <installation-id> --app-id crm-klienta
```

Backup zaszyfrowanego klucza prywatnego przechowuj offline, osobno od komputera wystawcy; zabezpiecz go hasłem różnym od hasła klucza. Plik licencji i trust store zawierają identyfikatory klienta/instalacji, ale nie klucz prywatny.

## Integracja Runtime

W deployed Runtime BUSINESS_STUDIO_LICENSE_TRUST_STORE wskazuje magazyn kluczy publicznych, a opcjonalne BUSINESS_STUDIO_LICENSE_TRUST_STORE_SHA256 przypina jego zawartość. Plik initial-license.json jest montowany obok konfiguracji Runtime i wczytywany przy starcie, a BUSINESS_STUDIO_LICENSE_STATE wskazuje prywatny plik stanu. Runtime uruchamia się z konfiguracją TrustStore i LicenseManager; kopię trust store w wydaniu Deployment Manager przypina do sumy SHA-256.

API:

- GET /api/runtime/license — status i terminy;
- GET /api/runtime/license/history — historia zmian tylko dla administratora;
- POST /api/runtime/license — instalacja/odnowienie przez administratora, także w trybie read-only.

Przed datą wygaśnięcia licencja jest active; w ostatnich 14 dniach UI pokazuje ostrzeżenie. Przez 14 dni po wygaśnięciu status to reminder i zapis nadal działa. Po tym okresie status to read_only; backend odrzuca mutujące żądania Runtime. Brak, nieprawidłowość lub przyszła data aktywacji powoduje read-only. Żadna zmiana statusu licencji nie usuwa danych.

Jeśli w generycznym RuntimeConfig nie ma LicenseManager, API zwraca not_configured i licencja nie ogranicza zapisów. Deployed Runtime w studio/deployed_runtime.py wymaga trust store i tworzy manager; nie wdrażaj własnego hosta bez skonfigurowania managera.

## Rotacja kluczy

Wygeneruj nowy klucz wystawcy i dodaj jego klucz publiczny do trust store. Wdróż nowy store przez kontrolowaną aktualizację. Stare klucze pozostaw jako retired, gdy mają dalej weryfikować dotychczasowe licencje. Oznaczenie distrusted jest nieodwracalne dla danego store i unieważnia każdą licencję podpisaną tym kluczem. Zrób i zweryfikuj kopię danych/konfiguracji przed rotacją.
