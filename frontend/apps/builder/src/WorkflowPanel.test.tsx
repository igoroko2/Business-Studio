import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { WorkflowPanel } from "./WorkflowPanel";

const entities = [{
  name: "customer",
  label: "Klient",
  fields: [
    { name: "name", label: "Nazwa", type: "text" as const, required: true },
    { name: "active", label: "Aktywny", type: "boolean" as const },
  ],
}];

describe("WorkflowPanel visual configuration", () => {
  it("lets administrators declare final workflow outputs without editing JSON", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "save_result",
          name: "Zapisz wynik",
          trigger: { event: "manual" },
          steps: [{ type: "set_variable", name: "message", value: "Gotowe" }],
          outputs: [{ name: "message", label: "Komunikat" }],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Wyniki workflow");
    expect(markup).toContain('aria-label="Zmienna wyniku 1"');
    expect(markup).toContain('aria-label="Typ wyniku 1"');
    expect(markup).toContain('<option value="date">Data</option>');
    expect(markup).toContain("message");
    expect(markup).toContain("nie trafiają do historii wykonań");
  });

  it("offers an explicit, field-limited record collection output", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "list_customers",
          name: "Lista klientów",
          trigger: { event: "manual" },
          steps: [{ type: "query_records", entity: "customer", variable: "customers" }],
          outputs: [{ name: "customers", label: "Klienci", value_type: "records", entity: "customer", fields: ["name"] }],
        }]}
        entities={[{
          ...entities[0]!,
          fields: [
            ...entities[0]!.fields,
            { name: "email", label: "E-mail", type: "email" as const },
          ],
        }]}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("+ Dodaj kolekcję rekordów");
    expect(markup).toContain("Pola udostępniane komponentom (maks. 20)");
    expect(markup).toContain("E-mail");
  });

  it("renders common data and branch steps as forms instead of raw JSON", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "customer_created",
          name: "Nowy klient",
          enabled: true,
          trigger: { event: "record.created", entity: "customer" },
          steps: [
            { type: "create_record", entity: "customer", values: { name: { ref: "trigger.record.name" }, active: { ref: "trigger.record.active" } } },
            { type: "branch", condition: { ref: "trigger.record.active", operator: "eq", value: true }, then_steps: [], else_steps: [] },
          ],
        }]}
        entities={entities}
        roles={[{ name: "admin", label: "Administrator" }]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Pole / referencja");
    expect(markup).toContain("Wartość z danych");
    expect(markup).toContain('aria-label="Aktywny — wybierz referencję"');
    expect(markup).toContain("Jeśli warunek jest spełniony");
    expect(markup).toContain("Początek workflow: Utworzenie rekordu · Klient");
    expect(markup).toContain("Przepływ automatyzacji");
    expect(markup).toContain("Koniec workflow");
    expect(markup).toContain("Zwiń wszystkie");
    expect(markup).toContain('aria-label="Zwiń konfigurację wszystkich kroków"');
    expect(markup).toContain('aria-label="Przenieś krok 1 w dół"');
    expect(markup).not.toContain("Konfiguracja kroku");
  });

  it("labels unsupported steps as advanced JSON rather than hiding their limitations", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "advanced",
          name: "Integracja",
          trigger: { event: "manual" },
          steps: [{ type: "integration_call", integration: "sync" }],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );
    expect(markup).toContain("Zaawansowana konfiguracja kroku");
    expect(markup).toContain("providera");
  });

  it("configures loops and error handling with nested visual steps", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "batch",
          name: "Przetwarzanie partii",
          trigger: { event: "manual" },
          steps: [
            { type: "for_each", items: { ref: "variables.records" }, item_variable: "item", steps: [{ type: "set_variable", name: "result", value: true }] },
            { type: "try_catch", error_variable: "error", try_steps: [{ type: "set_variable", name: "result", value: true }], catch_steps: [] },
          ],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Lista do przejścia");
    expect(markup).toContain("Zmienne dla elementu");
    expect(markup).toContain("Spróbuj wykonać");
    expect(markup).toContain("Jeśli wystąpi błąd");
    expect(markup).not.toContain("Zaawansowana konfiguracja kroku integracji");
  });

  it("offers trigger fields and variables produced by earlier workflow steps", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "manual-data",
          name: "Dane do kroku",
          trigger: {
            event: "manual",
            parameters: [{ name: "customer_name", label: "Nazwa klienta", type: "text" }],
          },
          steps: [
            { type: "query_records", entity: "customer", variable: "customers", limit: 10 },
            { type: "set_variable", name: "result", value: { ref: "variables.customers" } },
            { type: "branch", condition: { ref: "variables.customers", operator: "is_set" }, then_steps: [], else_steps: [] },
          ],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain('aria-label="Wartość — wybierz referencję"');
    expect(markup).toContain('value="variables.customers"');
    expect(markup).toContain("Zmienna workflow: customers");
    expect(markup).toContain("Wyzwalacz: typ zdarzenia");
    expect(markup).toContain("Parametr workflow: customer_name");
    expect(markup).toContain('aria-label="Warunek — pole lub referencja"');
    expect(markup).toContain("Własna ścieżka danych");
    expect(markup).not.toContain('value="trigger.record.id"');
  });

  it("keeps test execution disabled until the current blueprint has an active preview", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "manual",
          name: "Test ręczny",
          enabled: true,
          trigger: { event: "manual" },
          steps: [{ type: "set_variable", name: "result", value: "ok" }],
        }]}
        entities={entities}
        roles={[{ name: "admin", label: "Administrator" }]}
        previewId="preview-test"
        previewKey="test-key"
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Blueprint zmienił się od ostatniego Preview");
    expect(markup).toContain("disabled=\"\"");
    expect(markup).toContain("Odśwież historię wykonań");
  });

  it("enables a manual workflow test only for an active current preview", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "manual",
          name: "Test ręczny",
          enabled: true,
          trigger: {
            event: "manual",
            parameters: [{ name: "customer_name", label: "Nazwa klienta", type: "text" }],
          },
          steps: [{ type: "set_variable", name: "result", value: "ok" }],
        }]}
        entities={entities}
        roles={[{ name: "admin", label: "Administrator" }]}
        previewId="preview-test"
        previewKey="test-key"
        previewCurrent
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Uruchom test w Live Preview");
    expect(markup).toContain('<label>Nazwa klienta<input type="text" required=""');
    expect(markup).toContain('required="" maxLength="5000"');
    expect(markup).not.toContain("Blueprint zmienił się od ostatniego Preview");
  });
});
