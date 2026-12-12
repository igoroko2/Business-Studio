# AUDIT B - Bezpieczeństwo (etapy 1-7)

> **Przegląd bazowy:** ten statyczny audyt powstał przed wieloma późniejszymi poprawkami i nie jest bieżącym potwierdzeniem bezpieczeństwa. Ustalenia wymagają weryfikacji w aktualnym kodzie; nie przenoś dawnych ocen do produkcyjnej decyzji. Bieżące ustalenia i status SEC-02: [`FINDINGS_REGISTER.md`](FINDINGS_REGISTER.md), [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) i [`CODEX_HANDOFF.md`](CODEX_HANDOFF.md).

Wszystkie ustalenia mają numery i dowody w `FINDINGS_REGISTER.md`. Ten dokument opisuje wnioski i to, co dobrze działa.

## Metoda i zakres

Czytanie kodu: `runtime/api.py`, `permissions.py`, `records.py`, `schema.py`, `workflows.py`, `core/blueprint.py`, `core/validation.py`, `studio/app.py`, `previews.py`, `preview_worker.py`, `deployed_runtime.py`, fragmenty `deployments.py`, Dockerfile, compose, CI. Bez uruchamiania. Frontend nie był czytany.

## Co jest zrobione dobrze

- **SQL:** nazwy encji i pól są ograniczone wyrażeniem `^[a-z][a-z0-9_]{0,62}$`, a zapytania budowane przez SQLAlchemy z parametrami. Jedyny surowy SQL (`ALTER TABLE ... ADD COLUMN`) używa cytowania identyfikatorów z dialektu.
- **Uwierzytelnianie Runtime:** nagłówka z rolą nie da się podstawić. Tokeny są przechowywane jako SHA-256 i porównywane przez `hmac.compare_digest`. W Runtime w kontenerze middleware wymusza token dla całego `/api/runtime`.
- **RBAC po stronie serwera:** `authorize()` jest wywoływane w każdej trasie rekordów, a `own` filtruje po `created_by` także przy update i delete. Pola systemowe (`created_by`, `id`) nie są modyfikowalne przez ładunek (`unknown fields` jest błędem).
- **Workflow:** kroki są danymi, nie kodem. Mają limity (100 zdarzeń, 500 kroków, głębokość 8, 100 elementów `for_each`) i działają z uprawnieniami wywołującego. Integracje wywołuje tylko host, nie URL z Blueprintu.
- **Live Preview:** tylko stały proces workera, środowisko dziecka ograniczone do listy dozwolonych zmiennych, osobna baza SQLite, limit 5 podglądów i 1 MB na Blueprint, czyszczenie katalogów z sprawdzeniem ścieżki, token w fragmencie URL.
- **Wdrożenia:** klucz porównywany stałoczasowo, minimalna długość 32 znaki, uprawnienia plików 0600/0700 poza Windows, sprawdzenie formatu hasła bazy, przypięcie trust store skrótem SHA-256.

## Ustalenia (skrót)

Nie znaleziono ustaleń P0. Dwa ustalenia wysokiego i średniego ryzyka wymagają decyzji:

1. **SEC-01 (P1)**: kaskadowe usuwanie w bazie omija zakres `own`. Użytkownik z prawem usuwania własnych rekordów może skasować cudze rekordy podrzędne.
2. **SEC-02 (P2)**: token na rolę zamiast na użytkownika. To ograniczenie modelu, nie błąd implementacji. Wymaga decyzji właściciela.
3. **SEC-03 (P2)**: ReDoS przez `pattern` z Blueprintu.

Pozostałe (P3): SEC-04 (API Studio w Runtime klienta), SEC-05 (klucz wdrożeń bez audytu), SEC-06 (utwardzanie kontenerów, przypięcie obrazów), SEC-07 (wyciek istnienia identyfikatorów przez 409), OPS-03 (CI bez skanowania).

## Niezweryfikowane

Sposób przekazywania hasła PostgreSQL do pliku compose i budowa URL podglądu (maskowane linie, patrz rejestr). Szyfrowanie i przywracanie kopii zapasowych (`BackupManager`). Frontend: XSS, obsługa tokenu w przeglądarce, zależności npm.
