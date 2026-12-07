# Workflow Engine

## Zakres

Workflow jest deklaratywną częścią App Blueprintu. Runtime interpretuje wyłącznie
znane typy kroków; Blueprint nie może dostarczyć kodu Python, SQL, skryptu ani
dowolnego adresu HTTP.

Wyzwalacze:

- `record.created`, `record.updated`, `record.deleted` — po operacji Runtime CRUD;
- `manual` — uruchamiany przez administratora;
- `scheduled` — cykliczny interwał od 60 do 86 400 sekund. Harmonogram wskazuje
  jawne `run_as_role`; operacje nadal sprawdzają uprawnienia tej roli.

Kroki:

- `set_variable` — zapis wartości albo bezpiecznego odwołania do danych;
- `create_record`, `update_record`, `delete_record` — zapis przez RecordStore i
  kontrolę RBAC aktywnego użytkownika;
- `query_records` — odczyt do 100 rekordów z kontrolą RBAC;
- `for_each` — iteracja po maksymalnie 100 elementach;
- `branch` — warunek IF/ELSE;
- `try_catch` — obsługa błędu kolejnych kroków;
- `integration_call` — wywołanie integracji zarejestrowanej przez hosta Runtime.

`integration_call` przyjmuje identyfikator integracji i dane wejściowe. Nie
przyjmuje URL, sekretu ani nagłówków z Blueprintu. Host przekazuje mapę
dozwolonych providerów przez `RuntimeConfig.integrations`; dzięki temu aplikacja
hostująca kontroluje egress, sekrety, timeouty i dostępne usługi.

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

Uruchomienia harmonogramu są sprawdzane co 10 sekund przez lifespan aplikacji
Runtime. W środowisku testowym można wywołać `WorkflowExecutor.run_due_schedules`
bez czekania na interwał.

## API

- `POST /api/runtime/workflows/{workflow_id}/run` — ręczny start workflow typu
  `manual`, wyłącznie dla administratora;
- `GET /api/runtime/workflows/runs?limit=50` — historia uruchomień, wyłącznie dla
  administratora.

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
