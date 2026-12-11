import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ComponentRegistry, createBuiltinRegistry } from "@business-studio/components";
import { emptyBlueprint, type Entity, type ViewNode } from "@business-studio/renderer";

import { PropertiesPanel } from "./PropertiesPanel";

const entity: Entity = {
  name: "klient",
  label: "Klient",
  fields: [
    { name: "nazwa", label: "Nazwa", type: "text", required: true },
    { name: "wartosc", label: "Wartość", type: "decimal" },
    { name: "opiekun_id", label: "Opiekun", type: "relation", target: "pracownik" },
  ],
};

describe("PropertiesPanel field picker", () => {
  it("shows the progress target only for progress charts", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const renderChart = (kind: string) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: `${kind}-chart`,
          type: "chart",
          props: { entity: "klient", kind, group_by: "nazwa", aggregate: "count" },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    const progressMarkup = renderChart("progress");
    expect(progressMarkup).toContain('id="prop-target_value"');
    expect(progressMarkup).toContain('value="100"');
    expect(progressMarkup).toContain('min="0.000001"');
    expect(renderChart("bar")).not.toContain('id="prop-target_value"');
  });

  it("limits funnel chart aggregation to record count and sum", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "funnel-chart",
          type: "chart",
          props: { entity: "klient", kind: "funnel", group_by: "nazwa", aggregate: "sum", value_field: "wartosc" },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );
    const aggregateOptions = markup.match(/<select id="prop-aggregate"[\s\S]*?<\/select>/)?.[0] ?? "";
    expect(aggregateOptions).toContain('<option value="count">Liczba rekordów</option>');
    expect(aggregateOptions).toContain('<option value="sum" selected="">Suma</option>');
    expect(aggregateOptions).not.toContain('value="avg"');
    expect(aggregateOptions).not.toContain('value="min"');
    expect(aggregateOptions).not.toContain('value="max"');
  });

  it("configures grouped report fields and a same-page enum filter", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      ...entity,
      fields: [
        ...entity.fields,
        { name: "status", label: "Status", type: "enum", options: ["open", "closed"] },
      ],
    }];
    const pageRoot: ViewNode = {
      id: "page-root",
      type: "page",
      children: [{
        id: "status-filter",
        type: "global_select_filter",
        props: { entity: "klient", field: "status", label: "Status" },
      }],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "client-report",
          type: "report",
        props: { entity: "klient", title: "Klienci według statusu", group_by: "status", series_field: "nazwa", aggregate: "sum", value_field: "wartosc", global_filter_id: "status-filter", show_total: true },
        }}
        pageRoot={pageRoot}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-group_by-search"');
    expect(markup).toContain("Status · status · Wybór");
    expect(markup).toContain('id="prop-series_field-search"');
    const seriesOptions = markup.match(/<select id="prop-series_field"[\s\S]*?<\/select>/)?.[0] ?? "";
    expect(seriesOptions).toContain('<option value="nazwa" selected="">Nazwa · nazwa · Tekst</option>');
    expect(seriesOptions).not.toContain('value="status"');
    expect(markup).toContain('id="prop-aggregate"');
    expect(markup).toContain('id="prop-sort_by"');
    expect(markup).toContain('<option value="value">Wartość agregatu</option>');
    expect(markup).toContain('id="prop-sort_direction"');
    expect(markup).toContain('<option value="desc">Malejąco</option>');
    expect(markup).toContain('id="prop-show_total" type="checkbox" checked=""');
    expect(markup).toContain("Pokaż wiersz podsumowania");
    expect(markup).toContain('<option value="sum" selected="">Suma</option>');
    expect(markup).toContain('id="prop-value_field-search"');
    expect(markup).toContain('id="prop-global_filter_id"');
    expect(markup).toContain("Status · Status");
  });

  it("offers compatible same-page form fields for manual workflow parameters", () => {
    const registry = new ComponentRegistry();
    registry.register({
      type: "button",
      label: "Przycisk",
      container: false,
      props: {
        workflow_id: { type: "workflow", label: "Workflow ręczny", group: "Akcje" },
        workflow_bindings: { type: "workflow_bindings", label: "Parametry z formularza", group: "Akcje" },
      },
    });
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity, {
      name: "pracownik",
      label: "Pracownik",
      fields: [{ name: "nazwa", label: "Nazwa", type: "text" }],
    }];
    blueprint.workflows = [{
      id: "create_followup",
      name: "Utwórz zadanie",
      trigger: {
        event: "manual",
        parameters: [{ name: "customer_name", label: "Klient", type: "text" }],
      },
      steps: [{ type: "set_variable", name: "result", value: "ok" }],
    }];
    const pageRoot: ViewNode = {
      id: "page-root",
      type: "page",
      children: [{
        id: "customer-form",
        type: "form",
        props: { entity: "klient", fields: ["nazwa", "wartosc", "opiekun_id"] },
      }],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={registry}
        blueprint={blueprint}
        node={{
          id: "run-followup",
          type: "button",
          props: {
            action: "run_workflow",
            workflow_id: "create_followup",
            workflow_bindings: { customer_name: { form_id: "customer-form", field: "nazwa" } },
          },
          children: [],
        }}
        pageRoot={pageRoot}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Parametry z formularza");
    expect(markup).toContain('id="prop-workflow_bindings-customer_name-form"');
    expect(markup).toContain("Formularz customer-form · Klient");
    expect(markup).toContain("Nazwa");
    expect(markup).toContain("Opiekun — ID rekordu Pracownik");
    expect(markup).toContain("Pole relacji przekazuje ID wybranego rekordu.");
    expect(markup).not.toContain("Wartość</option>");
  });

  it("offers manual workflow outputs only for selected form fields with matching types", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      ...entity,
      fields: [
        ...entity.fields,
        { name: "aktywny", label: "Aktywny", type: "boolean" },
        { name: "data", label: "Data", type: "date" },
        { name: "etap", label: "Etap", type: "enum", options: ["nowy", "aktywny"] },
        { name: "firma_id", label: "Firma", type: "relation", target: "firma" },
      ],
    }, {
      name: "firma",
      label: "Firma",
      fields: [{ name: "nazwa", label: "Nazwa", type: "text" }],
    }];
    blueprint.workflows = [
      {
        id: "text-defaults",
        name: "Domyślna nazwa",
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "name", value: "Nowy" }],
        outputs: [{ name: "name", label: "Nazwa" }],
      },
      {
        id: "number-defaults",
        name: "Domyślna kwota",
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "amount", value: 12 }],
        outputs: [{ name: "amount", label: "Kwota", value_type: "number" }],
      },
      {
        id: "boolean-defaults",
        name: "Domyślny status",
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "active", value: true }],
        outputs: [{ name: "active", label: "Aktywny", value_type: "boolean" }],
      },
      {
        id: "date-defaults",
        name: "Domyślna data",
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "date", value: "2024-02-29" }],
        outputs: [{ name: "date", label: "Data", value_type: "date" }],
      },
      {
        id: "disabled-workflow",
        name: "Wyłączony workflow",
        enabled: false,
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "name", value: "Nie" }],
        outputs: [{ name: "name", label: "Nazwa" }],
      },
    ];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "form-klient",
          type: "form",
          props: { entity: "klient", fields: ["nazwa", "wartosc", "aktywny", "data", "etap", "firma_id"], workflow_defaults: {} },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Wyniki workflow");
    expect(markup).toContain('id="prop-workflow_defaults-nazwa-workflow"');
    expect(markup).toContain('id="prop-workflow_defaults-wartosc-workflow"');
    expect(markup).toContain('id="prop-workflow_defaults-aktywny-workflow"');
    expect(markup).toContain('id="prop-workflow_defaults-data-workflow"');
    expect(markup).toContain('id="prop-workflow_defaults-etap-workflow"');
    expect(markup).toContain('id="prop-workflow_defaults-firma_id-workflow"');
    expect(markup).toContain("Domyślna nazwa");
    expect(markup).toContain("Domyślna kwota");
    expect(markup).toContain("Domyślny status");
    expect(markup).toContain("Domyślna data");
    expect(markup).toContain("dokładnie odpowiada jednej z opcji pola");
    expect(markup).toContain("dodatnie ID rekordu");
    expect(markup).not.toContain("Wyłączony workflow");
  });

  it("shows declared manual workflow outputs for text bindings", () => {
    const blueprint = emptyBlueprint();
    blueprint.workflows = [{
      id: "save_result",
      name: "Zapisz wynik",
      trigger: { event: "manual" },
      steps: [{ type: "set_variable", name: "message", value: "Gotowe" }],
      outputs: [{ name: "message", label: "Komunikat" }],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "result-text",
          type: "text",
          props: { content_source: "workflow_output", workflow_id: "save_result", workflow_output: "message" },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-workflow_id"');
    expect(markup).toContain('id="prop-workflow_output"');
    expect(markup).toContain("Zapisz wynik");
    expect(markup).toContain("Komunikat · message");
    expect(markup).not.toContain('id="prop-content"');
  });

  it("lets a KPI choose only a numeric workflow output", () => {
    const blueprint = emptyBlueprint();
    blueprint.workflows = [{
      id: "calculate_total",
      name: "Oblicz sumę",
      trigger: { event: "manual" },
      steps: [{ type: "set_variable", name: "total", value: 42 }],
      outputs: [
        { name: "total", label: "Suma", value_type: "number" },
        { name: "status", label: "Status", value_type: "text" },
      ],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "total-stat",
          type: "stat",
          props: { value_source: "workflow_output", workflow_id: "calculate_total", workflow_output: "total" },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-workflow_id"');
    expect(markup).toContain('id="prop-workflow_output"');
    expect(markup).toContain("Suma · total");
    expect(markup).not.toContain("Status · status");
    expect(markup).not.toContain("Źródło danych");
    expect(markup).not.toContain('id="prop-aggregate"');
  });

  it("configures chart aggregation and explains when a value field is not needed", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "chart-klientow",
          type: "chart",
          props: { entity: "klient", group_by: "status" },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-aggregate"');
    expect(markup).toContain('<option value="count" selected="">Liczba rekordów</option>');
    expect(markup).toContain('<option value="avg">Średnia</option>');
    expect(markup).toContain("Liczba rekordów w każdej grupie nie wymaga pola wartości.");
    expect(markup).not.toContain('id="prop-value_field-search"');
  });

  it("edits typed analytics filters for a chart in the Data inspector", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "chart-klientow",
          type: "chart",
          props: {
            entity: "klient",
            group_by: "nazwa",
            analytics_filters: [{ field: "wartosc", operator: "gte", value: "100.5" }],
          },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Filtry danych");
    expect(markup).toContain('id="prop-analytics_filters-0-field"');
    expect(markup).toContain('<option value="wartosc" selected="">Wartość · wartosc · Liczba dziesiętna</option>');
    expect(markup).toContain('<option value="gte" selected="">Większe lub równe</option>');
    expect(markup).toContain('id="prop-analytics_filters-0-value" type="number"');
    expect(markup).toContain('aria-label="Usuń filtr 1"');
    expect(markup).toContain("Dodaj warunek");
  });

  it("hides entity analytics filters for a workflow-output stat", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    blueprint.workflows = [{
      id: "monthly_total",
      name: "Suma miesięczna",
      trigger: { event: "manual" },
      steps: [{ type: "set_variable", name: "total", value: 100 }],
      outputs: [{ name: "total", label: "Suma", value_type: "number" }],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "stat-total",
          type: "stat",
          props: {
            value_source: "workflow_output",
            workflow_id: "monthly_total",
            workflow_output: "total",
            analytics_filters: [{ field: "wartosc", operator: "gte", value: "100" }],
          },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).not.toContain("Filtry danych");
    expect(markup).toContain("Wynik liczbowy");
  });

  it("presents the entity as a data source with a field and relation summary", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "table-klienci", type: "table", props: { entity: "klient", columns: ["nazwa"] }, children: [] }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Źródło danych");
    expect(markup).toContain('id="prop-entity"');
    expect(markup).toContain("3 pól · 1 relacji");
    expect(markup).toContain("Zmiana encji dopasuje domyślne pola tego komponentu.");
    expect(markup.match(/id="prop-entity"/g)).toHaveLength(1);
  });

  it("renders search, selected order controls, and relation-aware field names", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const node: ViewNode = {
      id: "table-klienci",
      type: "table",
      props: { entity: "klient", columns: ["wartosc", "nazwa"], filter_field: "deleted_field", sort_field: "wartosc" },
      children: [],
    };

    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('aria-label="Szukaj pól: Kolumny"');
    expect(markup).toContain("Szukaj pola: Pole filtra");
    expect(markup).toContain("Szukaj pola: Sortuj według");
    expect(markup).toContain("deleted_field · Pole nie istnieje");
    expect(markup).toContain("Powiązane pole „deleted_field” już nie istnieje.");
    expect(markup).toContain("Wybrane w tej kolejności");
    expect(markup).toContain('aria-label="Przesuń wartosc w górę"');
    expect(markup).toContain("Opiekun · opiekun_id · Relacja → pracownik");
    expect(markup).toContain("Wybrane: 2 z 3");
  });

  it("warns when a form omits required fields", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const node: ViewNode = {
      id: "form-klient",
      type: "form",
      props: { entity: "klient", fields: ["wartosc"] },
      children: [],
    };

    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('role="tab" aria-selected="true"');
    expect(markup).toContain('role="tabpanel"');
    expect(markup).toContain('aria-label="Sekcje właściwości"');
    expect(markup).toContain("Formularz nie zawiera wymaganych pól: Nazwa.");
    expect(markup).toContain("Zapis rekordu może zostać odrzucony.");
  });

  it("uses controls that match the bound field type and reports stale operators", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "zamowienie",
      label: "Zamówienie",
      fields: [
        { name: "status", label: "Status", type: "enum", options: ["Nowe", "W realizacji"] },
        { name: "aktywny", label: "Aktywny", type: "boolean" },
        { name: "wartosc", label: "Wartość", type: "decimal" },
        { name: "data", label: "Data", type: "date" },
      ],
    }];
    const node: ViewNode = {
      id: "table-zamowienia",
      type: "table",
      props: { entity: "zamowienie", filter_field: "status", filter_value: "Nowe", filter_operator: "contains" },
      children: [],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('<select id="prop-filter_value"');
    expect(markup).toContain("Wartość filtra · Status");
    expect(markup).toContain("W realizacji");
    expect(markup).toContain("Zawiera · nieobsługiwane dla tego pola");
    expect(markup).toContain("To pole wymaga warunku „Równa się”.");
  });

  it("offers exact tag membership as the only tag filter operator", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "klient",
      label: "Klient",
      fields: [{ name: "tags", label: "Tagi", type: "tags" }],
    }];
    const node: ViewNode = {
      id: "table-klienci",
      type: "table",
      props: { entity: "klient", filter_field: "tags", filter_operator: "contains", filter_value: "VIP" },
      children: [],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Zawiera dokładny tag");
    expect(markup).not.toContain("Równa się");
  });

  it("uses a boolean selector, numeric input, and date input for their filter values", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "zamowienie",
      label: "Zamówienie",
      fields: [
        { name: "aktywny", label: "Aktywny", type: "boolean" },
        { name: "wartosc", label: "Wartość", type: "decimal" },
        { name: "data", label: "Data", type: "date" },
      ],
    }];
    const renderFor = (filterField: string) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: `table-${filterField}`, type: "table", props: { entity: "zamowienie", filter_field: filterField }, children: [] }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(renderFor("aktywny")).toContain("<option value=\"true\">Tak</option>");
    expect(renderFor("aktywny")).toContain("<option value=\"false\">Nie</option>");
    expect(renderFor("wartosc")).toContain('id="prop-filter_value" type="number"');
    expect(renderFor("wartosc")).toContain('step="any"');
    expect(renderFor("data")).toContain('id="prop-filter_value" type="date"');
  });

  it("exposes interactive relation filters without asking the builder to enter a record id", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [
      { name: "klient", label: "Klient", fields: [{ name: "nazwa", label: "Nazwa", type: "text" }] },
      { name: "zadanie", label: "Zadanie", fields: [{ name: "klient_id", label: "Klient", type: "relation", target: "klient" }] },
    ];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "table-zadania", type: "table", props: { entity: "zadanie", filter_field: "klient_id", filter_interactive: true }, children: [] }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-filter_interactive"');
    expect(markup).toContain("Włącza wyszukiwany wybór rekordu powiązanej encji w tabeli.");
    expect(markup).toContain("Wartość wybiera użytkownik w aplikacji.");
    expect(markup).not.toContain('id="prop-filter_value"');
  });

  it("shows record workflow bindings in the table data inspector", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    blueprint.workflows = [{
      id: "list_customers",
      name: "Lista klientów",
      trigger: { event: "manual" },
      steps: [{ type: "query_records", entity: "klient", variable: "customers" }],
      outputs: [{ name: "customers", label: "Klienci", value_type: "records", entity: "klient", fields: ["nazwa", "wartosc"] }],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "workflow-table",
          type: "table",
          props: {
            data_source: "workflow_output",
            workflow_id: "list_customers",
            workflow_output: "customers",
            entity: "klient",
            columns: ["nazwa", "wartosc"],
          },
          children: [],
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-data_source"');
    expect(markup).toContain('<option value="workflow_output" selected="">Wynik workflow</option>');
    expect(markup).toContain('id="prop-workflow_id"');
    expect(markup).toContain("Lista klientów");
    expect(markup).toContain('id="prop-workflow_output"');
    expect(markup).toContain("Klienci · customers");
    expect(markup).not.toContain('id="prop-entity"');
    expect(markup).not.toContain("Encja źródłowa");
  });

  it("shows period comparison settings only when enabled and binds them to date fields", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "zamowienie",
      label: "Zamówienie",
      fields: [
        { name: "wartosc", label: "Wartość", type: "decimal" },
        { name: "utworzono", label: "Utworzono", type: "datetime" },
        { name: "status", label: "Status", type: "text" },
      ],
    }];
    const renderStat = (props: Record<string, unknown>) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "orders-total", type: "stat", props: { entity: "zamowienie", aggregate: "sum", value_field: "wartosc", ...props } }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    const disabled = renderStat({ comparison_enabled: false });
    expect(disabled).toContain("Porównaj z poprzednim okresem");
    expect(disabled).not.toContain("Długość okresu (dni)");
    expect(disabled).not.toContain("Strefa czasowa IANA");

    const enabled = renderStat({ comparison_enabled: true, comparison_date_field: "utworzono" });
    expect(enabled).toContain("Długość okresu (dni)");
    expect(enabled).toContain('id="prop-comparison_date_field"');
    expect(enabled).toContain("Utworzono · utworzono · Data i czas");
    expect(enabled).toContain("Europe/Warsaw");
  });

  it("shows formula operands only for a computed stat and hides the plain aggregate and comparison", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "zamowienie",
      label: "Zamówienie",
      fields: [
        { name: "wartosc", label: "Wartość", type: "decimal" },
        { name: "utworzono", label: "Utworzono", type: "datetime" },
        { name: "status", label: "Status", type: "text" },
      ],
    }];
    const renderStat = (props: Record<string, unknown>) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "ratio", type: "stat", props: { entity: "zamowienie", ...props } }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    const plain = renderStat({ aggregate: "sum", value_field: "wartosc" });
    expect(plain).toContain("Formuła z dwóch agregatów");
    expect(plain).not.toContain('id="prop-formula_operator"');

    const formula = renderStat({ value_source: "formula", formula_left_field: "wartosc" });
    expect(formula).toContain('id="prop-formula_operator"');
    expect(formula).toContain("Dzielenie (A ÷ B)");
    expect(formula).toContain("Procent (A ÷ B × 100)");
    expect(formula).toContain('id="prop-formula_left_field"');
    expect(formula).not.toContain('id="prop-formula_right_field"');
    expect(formula).toContain('id="prop-formula_scale"');
    expect(formula).not.toContain('id="prop-aggregate"');
    expect(formula).not.toContain('id="prop-value_field"');
    expect(formula).not.toContain("Porównaj z poprzednim okresem");

    const rightSum = renderStat({ value_source: "formula", formula_right_aggregate: "sum" });
    expect(rightSum).toContain('id="prop-formula_right_field"');
  });

  it("offers a month, quarter or year interval only when a chart groups by a date field", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "faktura",
      label: "Faktura",
      fields: [
        { name: "wystawiono", label: "Wystawiono", type: "date" },
        { name: "utworzono", label: "Utworzono", type: "datetime" },
        { name: "status", label: "Status", type: "text" },
      ],
    }];
    const renderChart = (props: Record<string, unknown>) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "chart", type: "chart", props: { entity: "faktura", kind: "bar", aggregate: "count", ...props } }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    const byDate = renderChart({ group_by: "wystawiono" });
    expect(byDate).toContain('id="prop-group_interval"');
    expect(byDate).toContain("Kwartał");
    expect(renderChart({ group_by: "utworzono" })).not.toContain('id="prop-group_interval"');
    expect(renderChart({ group_by: "status" })).not.toContain('id="prop-group_interval"');

    const renderReport = (props: Record<string, unknown>) => renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "report", type: "report", props: { entity: "faktura", aggregate: "count", ...props } }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );
    expect(renderReport({ group_by: "wystawiono" })).toContain('id="prop-group_interval"');
    expect(renderReport({ group_by: "status" })).not.toContain('id="prop-group_interval"');
  });

  it("offers a date-only global filter binding and reserves its filter capacity", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "zamowienie",
      label: "Zamówienie",
      fields: [
        { name: "utworzono", label: "Utworzono", type: "date" },
        { name: "status", label: "Status", type: "text" },
        { name: "wartosc", label: "Wartość", type: "decimal" },
      ],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "orders-stat",
          type: "stat",
          props: { entity: "zamowienie", global_date_field: "utworzono", analytics_filters: [] },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Pole globalnego zakresu dat");
    expect(markup).toContain('id="prop-global_date_field-search"');
    expect(markup).toContain("Utworzono · utworzono · Data");
    expect(markup).not.toContain("Status · status · Tekst</li>");
    expect(markup).toContain("dostępny limit filtrów ręcznych wynosi 10");
  });

  it("hides global date bindings for workflow-output indicators", () => {
    const blueprint = emptyBlueprint();
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "workflow-stat",
          type: "stat",
          props: { value_source: "workflow_output", global_date_field: "utworzono", global_filter_id: "status-filter" },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).not.toContain('id="prop-global_date_field-search"');
    expect(markup).not.toContain("Globalny filtr wyboru");
  });

  it("offers only compatible same-page enum filters to data components", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "oferta",
      label: "Oferta",
      fields: [
        { name: "stan", label: "Status", type: "enum", options: ["szkic", "wyslana"] },
        { name: "utworzono", label: "Utworzono", type: "date" },
        { name: "pilne", label: "Pilne", type: "boolean" },
      ],
    }];
    const pageRoot: ViewNode = {
      id: "dashboard",
      type: "page",
      children: [
        { id: "date-filter", type: "date_filter", props: {} },
        { id: "offer-status", type: "global_select_filter", props: { entity: "oferta", field: "stan", label: "Status ofert" } },
        { id: "offer-urgent", type: "global_select_filter", props: { entity: "oferta", field: "pilne", label: "Pilne oferty" } },
        { id: "wrong-entity-filter", type: "global_select_filter", props: { entity: "klient", field: "status", label: "Status klienta" } },
      ],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "offers-chart", type: "chart", props: { entity: "oferta", global_filter_id: "offer-status", global_date_field: "utworzono" } }}
        pageRoot={pageRoot}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-global_filter_id"');
    expect(markup).toContain('<option value="offer-status" selected="">Status ofert · Status</option>');
    expect(markup).toContain('<option value="offer-urgent">Pilne oferty · Pilne (Tak/Nie)</option>');
    expect(markup).not.toContain('value="wrong-entity-filter"');
    expect(markup).toContain("Wiąże komponent z selektorem tej samej encji na bieżącej stronie.");
    expect(markup).toContain("dostępny limit filtrów ręcznych wynosi 9");
  });

  it("does not offer enum filters whose options cannot pass Runtime analytics validation", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      name: "oferta",
      label: "Oferta",
      fields: [
        { name: "stan", label: "Status", type: "enum", options: ["szkic", " wyslana "] },
      ],
    }];
    const pageRoot: ViewNode = {
      id: "dashboard",
      type: "page",
      children: [{ id: "offer-status", type: "global_select_filter", props: { entity: "oferta", field: "stan", label: "Status ofert" } }],
    };
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{ id: "offers-chart", type: "chart", props: { entity: "oferta" } }}
        pageRoot={pageRoot}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('id="prop-global_filter_id"');
    expect(markup).not.toContain('value="offer-status"');
  });

  it("offers the global date binding for entity-backed tables", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [{
      ...entity,
      fields: [...entity.fields, { name: "created_on", label: "Data utworzenia", type: "date" }],
    }];
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={{
          id: "orders-table",
          type: "table",
          props: { entity: "klient", global_date_field: "created_on" },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain("Pole globalnego zakresu dat");
    expect(markup).toContain('id="prop-global_date_field-search"');
    expect(markup).toContain("Data utworzenia · created_on · Data");
  });

  it("hides the global date binding for workflow-output tables", () => {
    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={emptyBlueprint()}
        node={{
          id: "workflow-table",
          type: "table",
          props: { data_source: "workflow_output", global_date_field: "created_on" },
        }}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).not.toContain('id="prop-global_date_field-search"');
  });
});

describe("PropertiesPanel accessible names and descriptions", () => {
  const renderNode = (node: ViewNode, registry = createBuiltinRegistry()) => renderToStaticMarkup(
    <PropertiesPanel
      registry={registry}
      blueprint={(() => {
        const value = emptyBlueprint();
        value.entities = [entity];
        return value;
      })()}
      node={node}
      responsiveViewport="desktop"
      onResponsiveChange={() => undefined}
      onChange={() => undefined}
      onChangeMany={() => undefined}
    />,
  );
  const openingTag = (markup: string, id: string) => markup.match(new RegExp(`<(?:select|input)[^>]*\\bid="${id}"[^>]*>`))?.[0] ?? "";

  it("names the table data source select by its label and describes it with the hint", () => {
    const markup = renderNode({ id: "table-1", type: "table", props: { entity: "klient", columns: ["nazwa"] } });
    const select = openingTag(markup, "prop-data_source");
    expect(select).toContain('aria-labelledby="prop-data_source-label"');
    expect(select).toContain('aria-describedby="prop-data_source-hint"');
    expect(markup).toContain('<span id="prop-data_source-label">Źródło danych</span>');
    expect(markup).toContain('<small id="prop-data_source-hint">Dodaj w workflow krok query_records');
  });

  it("keeps the global filter hint out of the select name", () => {
    const markup = renderNode({ id: "table-1", type: "table", props: { entity: "klient", columns: ["nazwa"] } });
    const select = openingTag(markup, "prop-global_filter_id");
    expect(select).toContain('aria-labelledby="prop-global_filter_id-label"');
    expect(select).toContain('aria-describedby="prop-global_filter_id-hint"');
    expect(markup).toContain('<small id="prop-global_filter_id-hint">');
  });

  it("describes enum selects that carry a formatting hint", () => {
    // Format options live in the "Wygląd" tab; move one into the default "Dane" tab so the
    // static render includes it.
    const registry = createBuiltinRegistry();
    const numberFormat = registry.get("stat")?.props["number_format"];
    if (!numberFormat) throw new Error("stat.number_format is missing from the catalog");
    numberFormat.group = "Dane";
    const markup = renderNode({ id: "stat-1", type: "stat", props: { entity: "klient", aggregate: "count", number_format: "number" } }, registry);
    const select = openingTag(markup, "prop-number_format");
    expect(select).toContain('aria-labelledby="prop-number_format-label"');
    expect(select).toContain('aria-describedby="prop-number_format-hint"');
    const plainSelect = openingTag(markup, "prop-aggregate");
    expect(plainSelect).not.toContain("aria-describedby");
  });

  it("links the entity source select to its consequence note", () => {
    const markup = renderNode({ id: "table-1", type: "table", props: { entity: "klient", columns: ["nazwa"] } });
    expect(openingTag(markup, "prop-entity")).toContain('aria-describedby="prop-entity-hint"');
    expect(markup).toContain('<small id="prop-entity-hint">Zmiana encji dopasuje domyślne pola tego komponentu.</small>');
  });

  it("marks a missing bound field as invalid and points the select to the explanation", () => {
    const markup = renderNode({ id: "table-1", type: "table", props: { entity: "klient", columns: ["nazwa"], sort_field: "usuniete" } });
    const select = openingTag(markup, "prop-sort_field");
    expect(select).toContain('aria-invalid="true"');
    expect(select).toContain('aria-describedby="prop-sort_field-status"');
    expect(markup).toContain('id="prop-sort_field-status"');
  });

  it("gives the focusable tab panel a label from the active tab", () => {
    const markup = renderNode({ id: "table-1", type: "table", props: { entity: "klient", columns: ["nazwa"] } });
    expect(markup).toMatch(/role="tabpanel" aria-labelledby="[^"]+-tab-data" tabindex="0"/);
  });
});
