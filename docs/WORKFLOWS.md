# Workflow Engine

## Zakres

Workflow jest deklaratywną częścią App Blueprintu. Runtime interpretuje wyłącznie
znane typy kroków; Blueprint nie może dostarczyć kodu Python, SQL, skryptu ani
dowolnego adresu HTTP.

Wyzwalacze:

- `record.created`, `record.updated`, `record.deleted` — po operacji Runtime CRUD;
- `manual` — uruchamiany przez administratora;
- `scheduled` — cykliczny interwał od 60 do 86 400 sekund albo codzienna godzina
  lokalna (`daily_time`) z jawną strefą IANA (`timezone`). Harmonogram wskazuje
  jawne `run_as_role`; operacje nadal sprawdzają uprawnienia tej roli.
- `report.completed` (#242) — po zakończonym przebiegu harmonogramu raportu
  wskazanego parą `page_id` + `report_id` (id węzła jest unikalne tylko w obrębie
  strony). Działa jako właściciel harmonogramu (bez `run_as_role`).
  Przed wykonaniem Runtime ponownie sprawdza dostęp właściciela do strony raportu i
  READ encji. `trigger.params` zawiera wyłącznie wartości z zapisanej migawki:
  `report_title`, `report_text` (tekst do 32 000 znaków), `run_id`, `scheduled_for`,
  `generated_at`, a także `recipient` i `recipient_group`. Adresatów nie ustala
  Blueprint: harmonogram wybiera grupy z listy zatwierdzonej przez administratora
  wdrożenia (`report-recipients.json`, patrz `deploy/README.md`). Na każdy
  zatwierdzony adres powstaje jedno zadanie, kolejkowane w transakcji zapisującej
  wynik przebiegu, z kluczem `report-run:<id>:<skrót adresu>`. Harmonogram bez grup
  nie kolejkuje niczego. Workflow może wysłać migawkę wyłącznie akcją e-mail na adres
  `{"ref": "trigger.params.recipient"}`; inny adres albo inna integracja kończą
  zadanie błędem przed wywołaniem.

Kroki:

- `set_variable` — zapis wartości albo bezpiecznego odwołania do danych;
- `create_record`, `update_record`, `delete_record` — zapis przez RecordStore i
  kontrolę RBAC aktywnego użytkownika;
- `query_records` — odczyt do 100 rekordów z kontrolą RBAC;
- `for_each` — iteracja po maksymalnie 100 elementach;
- `branch` — warunek IF/ELSE;
- `try_catch` — obsługa błędu kolejnych kroków;
- `integration_call` — wywołanie integracji zarejestrowanej przez hosta Runtime.

## Trwała kolejka (Etap 10.1)

Zdarzenia `record.created`, `record.updated` i `record.deleted` trafiają do
`business_studio_workflow_jobs` w tej samej transakcji co zmiana rekordu. Zapis
CRUD może się nie udać, jeżeli trwałego zdarzenia nie da się bezpiecznie zapisać;
nie powstaje wtedy rekord bez odpowiadającego mu wpisu outbox. Worker przetwarza
zdarzenia asynchronicznie. Uruchomienie `manual` pozostaje synchroniczne, aby
zwrócić wynik żądania; jego zmiany danych zapisują powstałe zdarzenia do kolejki.

Joby mają stany `pending`, `running`, `completed` i `failed`. Worker przejmuje
job przez dzierżawę na 120 sekund i odnawia ją co około 40 sekund. Po awarii
procesu wygasła dzierżawa pozwala innemu workerowi odzyskać job. Limit to pięć
prób, z wykładniczym opóźnieniem i losowym odchyleniem: od około 5 sekund do
maksymalnie godziny. Błędy konfiguracji i uprawnień nie są automatycznie
ponawiane. Po wyczerpaniu prób lub błędzie trwałym job przechodzi do `failed`
z `dead_lettered_at` i ostatnim bezpiecznym komunikatem błędu.

Każde zdarzenie potomne zapisuje głębokość łańcucha w jobie. Maksymalna głębokość
wynosi 100; zapis rekordu, który wygenerowałby zdarzenie ponad limit, zostaje
wycofany, a bieżący workflow trafia do `failed`. Ogranicza to cykle, w których
workflow ponownie generuje zdarzenie, które samo go uruchamia.

Przegapione uruchomienia harmonogramu są scalane do jednego jobu dla
najnowszego należnego terminu. Nie odtwarzają całej zaległej serii. `schedule`
ma klucz idempotentności związany z ID workflow i terminem.

Harmonogram `daily_time` liczy kolejne terminy według lokalnej daty i strefy
IANA, a nie stałego przesunięcia UTC. W dniu rozpoczęcia czasu letniego, gdy
podana godzina lokalna nie istnieje, termin tego dnia jest pomijany. W dniu
zakończenia czasu letniego powtórzona godzina uruchamia się raz przy pierwszym
wystąpieniu. Interwały pozostają czasem upływającym i nie zależą od strefy.
Aktualizacja istniejącej tabeli harmonogramów dodaje wyłącznie nullable kolumny
`daily_time` i `timezone`; wcześniejsze harmonogramy interwałowe zachowują swoje
terminy i semantykę. Runtime wymaga pakietu Python `tzdata`, aby mieć bazę stref
IANA również w środowiskach bez systemowej bazy stref czasowych.

Efekty zapisu danych w workflow są idempotentne względem ID jobu, workflow i
kroku; ponowienie zwraca zapisany wynik zamiast tworzyć kolejny rekord. Provider
integracji wykonywany przez kolejkę musi przyjmować stabilny `idempotency_key`
oraz pozostały `timeout_seconds`, respektować klucz dla efektów zewnętrznych i
egzekwować przekazany timeout w kliencie sieciowym. Runtime nie deklaruje
„exactly once” dla zewnętrznych systemów. Provider, który nie deklaruje
`workflow_retry_safe` (np. REST POST bez `deduplicates_idempotency_key`, SMTP),
jest wywoływany co najwyżej raz: gdy wynik jest nieznany, także po odpowiedzi
HTTP błędu po wysłaniu żądania, job kończy się `failed` z `unknown_effects`, a
ręczne ponowienie wymaga `confirm_unknown_effects: true`. Tylko statusy 4xx
zadeklarowane w manifeście w `rest.not_performed_statuses` oznaczają brak skutku.
Nieznany skutek nie jest przechwytywany przez `try_catch` (kroki `catch` się nie
wykonują), a spóźniony worker nie nadpisuje wyniku zapisanego przez następcę.
Szczegóły: `docs/stages/STAGE_10.md`, sekcja 10.1b. Limit workflow 300 sekund jest
dodatkowo sprawdzany przed każdym krokiem; dowolnego zaufanego synchronicznego
callable Pythona nie da się bezpiecznie przerwać po przekroczeniu deadline.

Kolejka i wyniki idempotentnych zapisów znajdują się w bazie danego Runtime.
Oczekujące oraz nieudane joby przechowują niezbędny payload zdarzenia w tej
bazie. Po sukcesie payload rekordu, parametrów i `user_id` jest czyszczony.
Terminalne joby są czyszczone po 30 dniach lub po przekroczeniu limitu 10 000
wierszy terminalnych. Aktywne i oczekujące joby nie podlegają temu czyszczeniu.
To nie zastępuje kopii zapasowej ani polityki retencji danych klienta.

API statusu kolejki (`GET /api/runtime/workflows/jobs?limit=50`) jest dostępne
wyłącznie dla administratora i zwraca `items` oraz `next_cursor`. Strony są
pobierane kursorem keyset po identyfikatorze, limit wynosi 1–100, a filtry
`status`, `created_after` i `created_before` przyjmują odpowiednio jeden z
obsługiwanych stanów oraz daty ISO-8601 ze strefą czasową. Odpowiedź nie zawiera
payloadu zdarzenia, a `last_error` jest redagowane. Pusty `next_cursor` oznacza
koniec wyników. Administrator może ponowić terminalny job przez
`POST /api/runtime/workflows/jobs/{job_id}/retry`, jeśli job ma status `failed`
i pochodzi z bieżącego Blueprintu. Ponowienie resetuje licznik prób i ustawia
job jako natychmiast dostępny; nieudany retry wraca do standardowej polityki
backoffu. Żądanie dla innego statusu lub Blueprintu zwraca konflikt.

## Importy uruchamiające workflow

Import z opcją uruchomienia workflow wymaga nagłówka `Idempotency-Key`. Runtime
zapisuje rekordy, wpis audytu, potwierdzenie importu i joby `record.created`
w jednej transakcji bazy danych. Awaria przed zatwierdzeniem wycofuje cały
zestaw; po zatwierdzeniu trwała kolejka odzyskuje joby po restarcie i nie tworzy
ich ponownie przy powtórzeniu tego samego żądania.

Odpowiedź importu zawiera status `pending`, `completed`, `recovered` albo
`failed` oraz liczniki jobów. Dla aktywnego importu klient może odczytywać
status przez `GET /api/runtime/{entity}/import/status`, przekazując ten sam
klucz w nagłówku `Idempotency-Key`. Endpoint wymaga uprawnienia CREATE do
encji, ogranicza wynik do bieżącej tożsamości i encji oraz ustawia
`Cache-Control: no-store`. Potwierdzenia importu i powiązania z jobami są
przechowywane przez maksymalnie 30 dni. Limity rejestru powodują bezpieczne
odrzucenie nowego importu przed zatwierdzeniem danych.

Workflow jest wykonywany przez zwykłą trwałą kolejkę Runtime. Dla zewnętrznych
efektów nadal obowiązuje zasada bezpiecznego ponawiania opisana wyżej:
nieznany wynik nie jest automatycznie odtwarzany, a import może pozostać ze
statusem `failed` do czasu sprawdzenia historii kolejki przez administratora.

`integration_call` przyjmuje identyfikator integracji i dane wejściowe. Nie
przyjmuje URL, sekretu ani nagłówków z Blueprintu. Host przekazuje mapę
dozwolonych providerów przez `RuntimeConfig.integrations`; dzięki temu aplikacja
hostująca kontroluje egress, sekrety, timeouty i dostępne usługi.

## Deklaratywny rejestr integracji (Etap 10.2)

Manifesty z `backend/studio/integration_manifests/` opisują wersję, kategorię,
typ połączenia, kompatybilność Runtime, limity, metody uwierzytelniania,
metadane wymaganych poświadczeń, akcje, triggery oraz typowane wejścia i wyjścia.
`GET /api/integrations` zwraca katalog metadanych. Rejestr odrzuca zduplikowane
klucze JSON i wersje, nieznane pola oraz deklaracje punktów wejścia; nie importuje
ani nie uruchamia kodu manifestu.

Builder zapisuje w kroku workflow identyfikator integracji, wersję, SHA-256
manifestu i akcję. Walidator sprawdza pin, akcję, wymagane i dodatkowe pola,
typy wartości oraz referencje do danych. Zmiana treści manifestu bez zmiany
wersji unieważnia pin i wymaga jawnego potwierdzenia aktualizacji.

Nowe akcje są dostępne wyłącznie przez zaufaną mapę hosta
`RuntimeConfig.integration_actions` pod kluczem `integration@version:action`.
Starsze akcje zachowują `RuntimeConfig.integrations`. Katalog przekazuje
wyłącznie nazwy wymaganych pól poświadczeń; wartości sekretów, adresy URL i
nagłówki nie trafiają do Blueprintu. Manifest nie oznacza, że istnieje kod
providera — Runtime odrzuca akcję, której host nie zarejestrował.

Deployment Manager sprawdza przypięte manifesty przy tworzeniu i publikowaniu
wydania. Preview oraz wdrożony Runtime weryfikują ponownie identyfikator,
wersję, SHA-256 i istnienie akcji bezpośrednio przed wywołaniem providera.
Brak manifestu lub zmieniona treść zatrzymują krok workflow. Host musi dostarczyć
do każdego Runtime zgodny, niezmienny katalog manifestów.

`required_permissions` w manifeście i akcji jest na tym etapie metadanymi
kontraktu, a nie samodzielnie egzekwowanym wpisem RBAC. Zaufany provider dostaje
`RuntimePrincipal` i odpowiada za autoryzację działania. Nie wolno uznawać
deklaracji w manifeście za kontrolę dostępu; jej mapowanie do uprawnień użytkownika
pozostaje do zaprojektowania.

## Ograniczenia wykonania

- maksymalnie 500 kroków na jedno uruchomienie;
- maksymalna głębokość gałęzi, pętli i obsługi błędów: 8;
- maksymalnie 100 zdarzeń wygenerowanych przez jeden łańcuch workflow;
- odczyt i pętla ograniczone do 100 rekordów/elementów;
- błędy są zapisywane jako status `failed`; błąd nie usuwa już wykonanych zapisów;
- tabela `business_studio_workflow_runs` przechowuje historię uruchomień;
- harmonogram zapisuje kolejny termin w tabeli
  `business_studio_workflow_schedules` i używa warunkowego przejęcia terminu,
  aby ograniczyć podwójne wykonania przy wielu procesach Runtime.

Uruchomienia harmonogramu są sprawdzane co sekundę przez lifespan aplikacji
Runtime. W środowisku testowym można wywołać `WorkflowExecutor.run_due_schedules`
bez czekania na interwał.

## API

- `POST /api/runtime/workflows/{workflow_id}/run` — ręczny start workflow typu
  `manual`, wyłącznie dla administratora;
- `GET /api/runtime/workflows/runs?limit=50` — historia uruchomień, wyłącznie dla
  administratora.
- `GET /api/runtime/workflows/jobs?limit=50` — bezpieczny przegląd stanów
  kolejki, wyłącznie dla administratora; opcjonalne parametry to `cursor`,
  `status`, `created_after` i `created_before`. Odpowiedź zawiera `items` i
  `next_cursor`, bez payloadów zdarzeń.

## Przykład

```json
{
  "id": "notify_new_customer",
  "name": "Powiadom o nowym kliencie",
  "enabled": true,
  "trigger": { "event": "record.created", "entity": "customer" },
  "steps": [
    {
      "type": "integration_call",
      "integration": "sales_notification",
      "payload": { "name": { "ref": "trigger.record.name" } },
      "result_variable": "delivery"
    }
  ]
}
```
