# SEC-02 — ograniczenie równoległych prób logowania

## Ryzyko

Limit błędnych prób logowania był sprawdzany przed weryfikacją hasła, a licznik
zwiększał się dopiero po błędnej weryfikacji. Współbieżna seria żądań mogła zatem
rozpocząć wiele kosztownych operacji `scrypt`, zanim pierwsza porażka zapisała blokadę.

## Zabezpieczenie

Runtime dopuszcza jedną weryfikację hasła naraz w obrębie procesu. Blokada obejmuje
odczyt licznika, weryfikację i zapis porażki, więc równoległe próby w tym samym
procesie nie omijają okna limitu. Żądanie, które nie uzyska miejsca w ciągu dwóch
sekund, kończy się HTTP 429 i nagłówkiem `Retry-After: 2` bez sprawdzania hasła.
Limit istniejący wcześniej nadal blokuje po 8 błędach dla pary konto/adres oraz po
40 błędach dla adresu.

Wygenerowany Compose uruchamia pojedynczy worker Uvicorn, więc limit obejmuje cały
standardowy proces Runtime. Semafor jest procesowy; przy ręcznym uruchomieniu wielu
workerów każdy worker ma własny slot. Reverse proxy powinno dodatkowo ograniczać
żądania logowania, szczególnie gdy wiele procesów lub hostów współdzieli instalację.

## Weryfikacja

Test współbieżny uruchamia syntetyczną serię logowań i potwierdza, że maksymalnie
jedna kosztowna weryfikacja działa w danej chwili, licznik blokuje dalsze próby, a
przeciążenie slotu zwraca 429 przed wywołaniem weryfikatora. Test nie używa danych
klientów ani działającej instalacji.

To ograniczenie zasobów uzupełnia, ale nie zastępuje indywidualnych kont, sesji,
rotacji tokenów ani pozostałych kryteriów odbioru SEC-02.
