# AUDIT C - Silnik rdzenia: Blueprint, Runtime, Workflow (etapy 2, 4, 5)

Ustalenia szczegółowe: `FINDINGS_REGISTER.md`.

## Ocena

Architektura jest spójna: Blueprint (Pydantic, `extra=forbid`) jest jedynym źródłem prawdy, walidator sprawdza powiązania, Runtime generuje tabele z modelu, a migracje są tylko addytywne i bezpieczne (zmiany ryzykowne kończą się `SchemaMigrationError`, nie utratą danych). Podział core / runtime / studio jest czytelny, a Runtime nie importuje Studio poza fabryką aplikacji.

## Główne ryzyka architektoniczne

1. **Autoryzacja w warstwie aplikacji, integralność w bazie.** Reguły `own` istnieją tylko w kodzie Pythona, a relacje cascade/set_null działają w bazie bez znajomości zakresu (SEC-01). Każda przyszła funkcja działająca przez bazę (raporty z Etapu 11, import, integracje) może ominąć RBAC w ten sam sposób.
2. **Rozjazd SQLite (podgląd) i PostgreSQL (produkcja).** Podgląd, a najpewniej też testy, używają SQLite, który nie egzekwuje długości ani zakresów liczb (DATA-01, OPS-01). Błędy ujawniają się dopiero w produkcji.
3. **Workflow po commicie bez gwarancji.** Zdarzenie jest wysyłane po zapisie rekordu, bez outboxa i ponawiania. Awaria lub limit zostawia dane w stanie częściowym, a klient widzi 500 (ENG-01, ENG-04).
4. **Model tożsamości.** Runtime zna role, nie osoby (SEC-02). Decyzja o użytkownikach wpłynie na `own`, audyt i workflow `run_as_role`, więc warto ją podjąć przed Etapami 9-11.
5. **Jeden proces dla kilku zadań.** API, harmonogram workflow i statyczny interfejs działają w jednym procesie uvicorn. Wystarczające dla Raspberry Pi, ale wymaga limitów (PERF-03).

## Obszary Codex

Rozwijane przez Codex (etapy 8-15): Builder UI (8), moduły i szablony (9), integracje i automatyzacja (10), raportowanie (11), hardening i operacje (12). Ustalenia SEC-01, SEC-02, ENG-01, PERF-01-03 dotykają założeń tych etapów. Zgodnie z zasadami audytu nie przebudowuję ich, tylko przekazuję w `CODEX_HANDOFF.md` (do utworzenia po akceptacji rejestru).
