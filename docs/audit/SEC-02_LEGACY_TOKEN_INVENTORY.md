# SEC-02 — inwentaryzacja użycia tokenów legacy

**Data przeglądu kodu:** 2026-12-11  
**Zakres:** repozytorium Business Studio na `main`; bez dostępu do instalacji klientów,
logów produkcyjnych ani rzeczywistych sekretów.

> **Zakres i aktualność:** to inwentaryzacja kodu repozytorium sporządzona 2026-12-11, a nie inwentaryzacja wdrożonych klientów ani potwierdzenie gotowości do wyłączenia tokenów. Bieżące blokery i kryteria SEC-02 są w [`PROJECT_STATUS.md`](../PROJECT_STATUS.md) oraz [`CODEX_HANDOFF.md`](CODEX_HANDOFF.md). Przed zmianą lub unieważnieniem tokenów sprawdź aktualny kod i wykonaj zatwierdzony, odizolowany plan migracji.

## Użycie znalezione w repozytorium

| Miejsce | Zastosowanie tokenu | Działanie przy migracji |
| --- | --- | --- |
| `backend/studio/deployments.py` (`_prepare_auth`) | Generuje zgodnościowe tokeny Runtime per rola; do administratora zwraca jednorazowy link `#runtime_token=...`; zapisuje skróty w prywatnym rejestrze i migawce wydania. | Traktować migawkę, rejestr i backupy jako sekrety. Po przejściu użytkowników na konta rotować lub unieważnić nieużywane tokeny. |
| `backend/studio/deployed_runtime.py` (`require_runtime_token`) oraz `backend/runtime/auth.py` | Akceptuje aktywny token Bearer jako principal roli dla chronionego API Runtime; baza przechowuje skrót, rolę, przejściowy `user_id`, datę wygaśnięcia i unieważnienie. | Konsumenci API poza Builderem muszą przejść na sesje kont albo otrzymać jawny, ograniczony plan migracji przed terminem wygaśnięcia. |
| `frontend/apps/runtime-ui/src/runtime-auth.ts` | Odczytuje token z fragmentu URL i usuwa go z adresu; używa Bearera do jednorazowego bootstrapu pierwszego administratora. Po bootstrapie interfejs korzysta z cookie sesyjnego i CSRF. | Link startowy przekazać bezpiecznym kanałem, nie zapisywać go w logach ani zgłoszeniach. |
| `backend/runtime/rest_integrations.py` | Ustawia nagłówek Bearer poświadczeniem skonfigurowanym dla połączenia z zewnętrznym REST API. To sekret dostawcy integracji, nie token logowania Business Studio. | Rotować w Connection Managerze i u dostawcy; nie unieważniać go procedurą tokenów użytkowników Runtime. |

Przegląd odwołań do `runtime_token` i chronionych nagłówków Bearer nie wykazał innego
first-party konsumenta tokenu Runtime w kodzie produktu. Publiczne webhooki używają
podpisu HMAC, a nie tokenu logowania.

## Konsumenci poza repozytorium

Kod nie może wykryć skryptów wdrożonych u klienta, zakładek przeglądarki, zewnętrznych
narzędzi ani ręcznych procesów wywołujących API Bearerem. Nie sprawdzono produkcyjnych
instalacji ani danych klientów. Ich lista pozostaje **nieznana** i musi zostać uzupełniona
przed wdrożeniem wygasania lub wyłączeniem tokenów na danej instalacji.

Operator powinien zapisać dla każdej instalacji: rolę tokenu, system lub proces, właściciela
integracji, używane endpointy, plan przejścia na konto lub nowy sekret, termin rotacji oraz
wynik testu. Rejestr ma zawierać metadane, nigdy wartość tokenu. Każde użycie bez znanego
właściciela należy potraktować jako blocker wyłączenia tokenu.

## Wniosek

Inwentaryzacja kodu jest wykonana; inwentaryzacja konsumentów u klientów nie jest możliwa
z repozytorium i pozostaje warunkiem operacyjnym. Nie zamyka to SEC-02 ani nie potwierdza
gotowości produkcyjnej.
