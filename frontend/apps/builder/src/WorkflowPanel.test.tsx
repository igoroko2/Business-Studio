import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { WorkflowPanel, WorkflowRunHistory } from "./WorkflowPanel";
import type { IntegrationManifest } from "./integrations";

const entities = [{
  name: "customer",
  label: "Klient",
  fields: [
    { name: "name", label: "Nazwa", type: "text" as const, required: true },
    { name: "active", label: "Aktywny", type: "boolean" as const },
  ],
}];

describe("WorkflowPanel visual configuration", () => {
  it("offers project reports as report.completed sources and explains the required report", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "send_report",
          name: "Wyślij migawkę",
          trigger: { event: "report.completed", page_id: "dashboard", report_id: "monthly_sales" },
          steps: [{ type: "set_variable", name: "done", value: true }],
        }]}
        entities={entities}
        pages={[{
          id: "dashboard",
          title: "Pulpit",
          path: "/",
          root: {
            id: "page_root",
            type: "container",
            children: [{ id: "monthly_sales", type: "report", props: { title: "Sprzedaż miesięczna" } }],
          },
        }]}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain('value="report.completed"');
    expect(markup).toContain('aria-label="Wyzwalacz"');
    expect(markup).toContain("Po zakończeniu harmonogramu raportu");
    expect(markup).toContain('aria-label="Raport źródłowy wyzwalacza"');
    expect(markup).toContain("Pulpit · Sprzedaż miesięczna (monthly_sales)");

    const missingReportMarkup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "send_report",
          name: "Wyślij migawkę",
          trigger: { event: "report.completed" },
          steps: [{ type: "set_variable", name: "done", value: true }],
        }]}
        entities={entities}
        pages={[]}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );
    expect(missingReportMarkup).toContain("Dodaj komponent Raport do strony projektu");
  });

  it("shows local daily schedules with an explicit IANA time zone", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "daily_report",
          name: "Raport dzienny",
          trigger: { event: "scheduled", daily_time: "09:30", timezone: "Europe/Warsaw" },
          run_as_role: "admin",
          steps: [],
        }]}
        entities={entities}
        roles={[{ name: "admin", label: "Administrator" }]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain('aria-label="Typ harmonogramu"');
    expect(markup).toContain('aria-label="Godzina lokalna harmonogramu"');
    expect(markup).toContain('aria-label="Strefa czasowa harmonogramu"');
    expect(markup).toContain("Europe/Warsaw");
    expect(markup).toContain("pierwszym wystąpieniu");
  });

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
    expect(markup).toContain('<option value="datetime">Data i czas</option>');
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

  it("configures an inbound webhook with declared fields and a selected execution role", () => {
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "customer_created",
          name: "Nowy klient z API",
          trigger: {
            event: "webhook",
            webhook_id: "customer_created",
            parameters: [{ name: "customer_name", label: "Nazwa klienta", type: "text" }],
          },
          run_as_role: "operator",
          steps: [{
            type: "create_record",
            entity: "customer",
            values: { name: { ref: "trigger.params.customer_name" } },
          }],
        }]}
        entities={entities}
        roles={[{ name: "operator", label: "Operator" }]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Webhook przychodzący");
    expect(markup).toContain("ID webhooka");
    expect(markup).toContain("Pola wejściowe webhooka");
    expect(markup).toContain("Klucz HMAC konfiguruje administrator serwera");
    expect(markup).toContain('value="operator"');
  });

  it("preserves legacy integration steps and explains that their provider is not registered", () => {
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
    expect(markup).toContain("Zaawansowana konfiguracja starego kroku");
    expect(markup).toContain("starej integracji albo niezgodnego manifestu");
  });

  it("visually configures a version-pinned integration action and its declared inputs", () => {
    const integrationCatalog: IntegrationManifest[] = [{
      manifest_version: 1,
      id: "example.mail",
      version: "1.2.0",
      manifest_sha256: "a".repeat(64),
      name: "Przykładowa poczta",
      description: "",
      category: "communication",
      type: "email",
      status: "active",
      documentation: "",
      compatibility: { min_version: "0.2.0" },
      limits: { timeout_seconds: 30, requests_per_minute: 60 },
      auth_methods: ["api_key"],
      credential_fields: [{ id: "api_key", label: "Klucz API", required: true }],
      actions: [{
        id: "send_message",
        name: "Wyślij wiadomość",
        description: "Wysyła wiadomość przez hosta.",
        inputs: [
          { id: "recipient", label: "Odbiorca", type: "text", required: true, description: "" },
          { id: "subject", label: "Temat", type: "text", required: true, description: "" },
          { id: "text_body", label: "Treść", type: "text", required: true, description: "" },
        ],
        outputs: [
          { id: "accepted", label: "Przyjęto", type: "boolean", required: true, description: "" },
          { id: "message_id", label: "ID", type: "text", required: true, description: "" },
          { id: "delivery_mode", label: "Tryb", type: "text", required: true, description: "" },
        ],
        required_permissions: ["send"],
      }],
      triggers: [],
      required_permissions: [],
    }];
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "send_mail",
          name: "Wyślij e-mail",
          trigger: { event: "manual" },
          steps: [{
            type: "integration_call",
            integration: "example.mail",
            integration_version: "1.2.0",
            integration_sha256: "a".repeat(64),
            action: "send_message",
            payload: { recipient: { ref: "trigger.event" } },
          }],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        integrationCatalog={integrationCatalog}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Integracja");
    expect(markup).toContain("Wyślij wiadomość");
    expect(markup).toContain("Odbiorca");
    expect(markup).toContain("Wersja 1.2.0 jest zapisana w Blueprint");
    expect(markup).toContain("Poświadczenia nie są częścią tej konfiguracji");
    expect(markup).not.toContain("Zaawansowana konfiguracja starego kroku");
  });

  it("marks the email test sink as preview-only and requires a project test connection", () => {
    const integrationCatalog: IntegrationManifest[] = [{
      manifest_version: 1,
      id: "business-studio.email-preview",
      version: "1.0.0",
      manifest_sha256: "c".repeat(64),
      name: "Testowa poczta (Live Preview)",
      description: "Nie wysyła wiadomości.",
      category: "communication",
      type: "email",
      status: "active",
      documentation: "Dostępna wyłącznie w podglądzie.",
      compatibility: { min_version: "0.2.0" },
      limits: { timeout_seconds: 5, requests_per_minute: 20 },
      auth_methods: [],
      credential_fields: [],
      actions: [{
        id: "send_test_message",
        name: "Przetestuj wysłanie email",
        description: "Nie wysyła emaila.",
        inputs: [
          { id: "recipient", label: "Odbiorca", type: "text", required: true, description: "" },
          { id: "subject", label: "Temat", type: "text", required: true, description: "" },
          { id: "text_body", label: "Treść", type: "text", required: true, description: "" },
        ],
        outputs: [
          { id: "accepted", label: "Przyjęto", type: "boolean", required: true, description: "" },
          { id: "message_id", label: "ID", type: "text", required: true, description: "" },
          { id: "delivery_mode", label: "Tryb", type: "text", required: true, description: "" },
        ],
        required_permissions: [],
        preview_only: true,
        email: {
          recipient_field: "recipient",
          subject_field: "subject",
          text_body_field: "text_body",
          accepted_output: "accepted",
          message_id_output: "message_id",
          delivery_mode_output: "delivery_mode",
        },
      }],
      triggers: [],
      required_permissions: [],
    }];
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "send_test_mail",
          name: "Test email",
          trigger: { event: "manual" },
          steps: [{
            type: "integration_call",
            integration: "business-studio.email-preview",
            integration_version: "1.0.0",
            integration_sha256: "c".repeat(64),
            action: "send_test_message",
            payload: { recipient: "test@example.com" },
          }],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        projectId="project-1"
        connectionAccessKey="manager-key"
        integrationCatalog={integrationCatalog}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Ta akcja działa tylko w Live Preview");
    expect(markup).toContain("nie wysyła wiadomości");
    expect(markup).toContain("Połączenie testowe");
    expect(markup).toContain('aria-label="Odbiorca * — typ wartości"');
    expect(markup).toContain('value="reference">Referencja danych</option>');
  });

  it("requires explicit confirmation when a pinned manifest changes without a version bump", () => {
    const integrationCatalog: IntegrationManifest[] = [{
      manifest_version: 1,
      id: "example.mail",
      version: "1.2.0",
      manifest_sha256: "a".repeat(64),
      name: "Przykładowa poczta",
      description: "",
      category: "communication",
      type: "email",
      status: "active",
      documentation: "",
      compatibility: { min_version: "0.2.0" },
      limits: { timeout_seconds: 30, requests_per_minute: 60 },
      auth_methods: ["api_key"],
      credential_fields: [{ id: "api_key", label: "Klucz API", required: true }],
      actions: [{
        id: "send_message",
        name: "Wyślij wiadomość",
        description: "",
        inputs: [{ id: "recipient", label: "Odbiorca", type: "text", required: true, description: "" }],
        outputs: [],
        required_permissions: [],
      }],
      triggers: [],
      required_permissions: [],
    }];
    const markup = renderToStaticMarkup(
      <WorkflowPanel
        workflows={[{
          id: "send_mail",
          name: "Wyślij e-mail",
          trigger: { event: "manual" },
          steps: [{
            type: "integration_call",
            integration: "example.mail",
            integration_version: "1.2.0",
            integration_sha256: "b".repeat(64),
            action: "send_message",
            payload: { recipient: "test@example.invalid" },
          }],
        }]}
        entities={entities}
        roles={[]}
        previewId={null}
        previewKey=""
        previewCurrent={false}
        integrationCatalog={integrationCatalog}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Treść manifestu example.mail@1.2.0 zmieniła się");
    expect(markup).toContain("Przypnij aktualną treść manifestu");
    expect(markup).not.toContain('selected="">Wyślij wiadomość</option>');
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
            {
              type: "query_records",
              entity: "customer",
              variable: "customers",
              limit: 10,
              filters: [{ field: "active", operator: "equals", value: true }],
            },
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
    expect(markup).toContain("Filtry rekordów");
    expect(markup).toContain('aria-label="Pole filtra 1"');
    expect(markup).toContain('aria-label="Warunek filtra 1"');
    expect(markup).toContain("Wartość filtra 1");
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
    expect(markup).toContain("Kolejka zadań workflow");
    expect(markup).toContain("Odśwież Preview, aby zobaczyć zadania");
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

describe("WorkflowRunHistory", () => {
  it("marks the step that failed so the history shows where the run stopped", () => {
    const markup = renderToStaticMarkup(
      <WorkflowRunHistory runs={[{
        id: 1,
        workflow_id: "wf",
        status: "failed",
        event: "manual",
        error: "Pole 'email' nie jest poprawnym adresem e-mail.",
        steps: [
          { type: "set_variable", name: "result", status: "success" },
          { type: "create_record", entity: "klient", status: "failed" },
        ],
      }]} />,
    );

    expect(markup).toContain('<li data-status="success">Ustaw zmienną · result: zakończono</li>');
    expect(markup).toContain(
      '<li data-status="failed"><span class="bs-workflow-step-failed-marker">Krok, który zawiódł: </span>Utwórz rekord · klient: błąd</li>',
    );
  });

  it("treats steps without a status as completed, as older run records do", () => {
    const markup = renderToStaticMarkup(
      <WorkflowRunHistory runs={[{ id: 2, workflow_id: "wf", status: "success", steps: [{ type: "set_variable", name: "x" }] }]} />,
    );
    expect(markup).toContain('<li data-status="success">Ustaw zmienną · x: zakończono</li>');
    expect(markup).not.toContain("Krok, który zawiódł");
  });
});
