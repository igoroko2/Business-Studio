# AUDIT C - Silnik rdzenia: Blueprint, Runtime, Workflow (etapy 2, 4, 5)

> **Przegląd bazowy, nie bieżący audyt:** ten dokument ocenia wcześniejszy kod etapów 2/4/5. Nie uwzględnia późniejszych wdrożeń Blueprintu, Workflow, SEC-02 ani etapów 8–15. Wskazane tu ryzyka są hipotezami do ponownej weryfikacji, a nie aktualną listą defektów. Aktualne dynamiczne ustalenia: [`FINDINGS_REGISTER.md`](FINDINGS_REGISTER.md); aktualny status: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md). Sekcja „Obszary Codex” niżej jest historyczna.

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

W chwili sporządzenia tego historycznego przeglądu etapy 8–12 były przypisane Codex, a handoff był planowany. Ten dokument i jego przydziały nie są bieżącą kolejką ani instrukcją dla aktywnego agenta.
