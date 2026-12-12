# AUDIT D - Wydajność i zasoby (etapy 4-7)

> **Przegląd bazowy:** to historyczna analiza statyczna bez pomiarów, sporządzona przed późniejszymi zmianami kolejki, indeksów i analityki. Jej hipotezy wymagają ponownego potwierdzenia na świeżym kodzie; wartości pomiarowych nie ma. Aktualny status i potwierdzone ograniczenia: [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) oraz [`FINDINGS_REGISTER.md`](FINDINGS_REGISTER.md).

**Uwaga:** to przegląd statyczny. Nie wykonano żadnych pomiarów, więc poniżej są ryzyka, a nie liczby. Pomiar na Raspberry Pi 5 (8 GB, NVMe) jest zadaniem otwartym.

## Ustalenia

- **PERF-01 (P2)**: brak indeksów na `created_by` i na kolumnach relacji. To najpewniejszy problem wydajnościowy: każde listowanie z zakresem `own`, każde usunięcie rekordu nadrzędnego i każde dołączenie po relacji skanuje całą tabelę.
- **PERF-02 (P2)**: log workflow rośnie bez limitu, z wierszem na każde dopasowane zdarzenie, także pominięte.
- **PERF-03 (P3)**: workflow działają synchronicznie w żądaniu. Limity (100 zdarzeń, 500 kroków) ograniczają najgorszy przypadek, ale nie czas.
- **PERF-04 (P3, hipoteza)**: osobny PostgreSQL dla każdej aplikacji i dwa Runtime podczas przełączenia, bez limitów pamięci. Na 8 GB RAM może ograniczać liczbę aplikacji.

## Obserwacje bez ustalenia

- Listowanie rekordów ma stronicowanie (limit 500, `ORDER BY id`) i nie ma filtrów, sortowania ani liczby wszystkich rekordów. To brak funkcji, nie błąd, i dotyczy Etapów 8-9.
- `RecordStore` i metadane tabel są budowane osobno w routerze, w executorze workflow i w pętli harmonogramu. Koszt jest jednorazowy przy starcie.
- Pula połączeń SQLAlchemy ma wartości domyślne (5 + 10) przy puli wątków FastAPI. Przy większym ruchu możliwe oczekiwanie na połączenie. Do zmierzenia.

## Proponowane pomiary

1. 10 000 rekordów w encji z relacją: czas listowania i usuwania rodzica z/bez indeksów.
2. Wzrost tabeli logu workflow przy 1 zdarzeniu/s przez dobę.
3. Zużycie RAM przy 3 i 5 wdrożonych aplikacjach na Raspberry Pi 5.
