/**
 * Panel właściwości — generowany automatycznie ze schematu komponentu
 * w rejestrze (docs/ARCHITEKTURA.md, punkt 4). Dodanie komponentu do katalogu
 * nie wymaga pisania tu nic nowego.
 */

import type { ComponentRegistry, PropDefinition } from "@business-studio/components";
import type { AnalyticsFilter, AnalyticsFilterOperator, Blueprint, EntityField, ResponsiveLayout, ResponsiveSettings, ViewNode, WorkflowOutput, WorkflowParameter } from "@business-studio/renderer";
import { formFieldWorkflowOutputs, hasSupportedGlobalSelectFilterOptions, retainFormWorkflowDefaults, workflowFormInputOptions, type WorkflowFieldBindings, type WorkflowFormInputOption, type WorkflowInputBindings } from "@business-studio/renderer";
import { useId, useState } from "react";
import { clearedEntityBindings, fieldOptionLabel, getEntityBindingDefaults, tableFilterFieldDefaults, tableFilterSupportsContains } from "./bindings";
import { findAvailableFields, moveSelectedField, searchEntityFields, toggleSelectedField } from "./fieldList";
import { buildInspectorSections, INSPECTOR_SECTIONS, nextInspectorSection, type InspectorSectionId } from "./inspectorSections";
import type { BuilderViewport } from "./preferences";

interface Props {
  registry: ComponentRegistry;
  blueprint: Blueprint;
  node: ViewNode | null;
  pageRoot?: ViewNode;
  responsiveViewport: BuilderViewport;
  onResponsiveChange: (responsive: ResponsiveSettings | undefined) => void;
  readOnly?: boolean;
  onChange: (name: string, value: unknown) => void;
  onChangeMany: (values: Record<string, unknown>) => void;
}

/** Pola, których wartością jest nazwa encji / pola — listy zależne od modelu danych. */
function entityOptions(blueprint: Blueprint): { value: string; label: string }[] {
  return blueprint.entities.map((entity) => ({
    value: entity.name,
    label: `${entity.label} · ${entity.name}`,
  }));
}

function fieldOptions(blueprint: Blueprint, entityName: unknown, allowedTypes?: readonly string[]): EntityField[] {
  const entity = blueprint.entities.find((e) => e.name === entityName);
  return entity
    ? entity.fields.filter((field) => !allowedTypes || allowedTypes.includes(field.type))
    : [];
}

function workflowRecordOutputs(blueprint: Blueprint, workflowId?: unknown): Array<{
  workflowId: string;
  workflowName: string;
  output: WorkflowOutput;
}> {
  return (blueprint.workflows ?? [])
    .filter((workflow) => workflow.enabled !== false && workflow.trigger.event === "manual")
    .filter((workflow) => typeof workflowId !== "string" || workflow.id === workflowId)
    .flatMap((workflow) => (workflow.outputs ?? [])
      .filter((output) => output.value_type === "records" && Boolean(output.entity) && (output.fields?.length ?? 0) > 0)
      .map((output) => ({ workflowId: workflow.id, workflowName: workflow.name, output })));
}

function selectedWorkflowRecordOutput(blueprint: Blueprint, node: ViewNode): WorkflowOutput | undefined {
  return workflowRecordOutputs(blueprint, node.props?.workflow_id)
    .find(({ output }) => output.name === node.props?.workflow_output)?.output;
}

function workflowRecordBindingProps(
  blueprint: Blueprint,
  node: ViewNode,
  workflowId: string,
  outputName: string,
): Record<string, unknown> | undefined {
  const selected = workflowRecordOutputs(blueprint, workflowId)
    .find((item) => item.output.name === outputName);
  const output = selected?.output;
  if (!selected || !output?.entity) return undefined;
  const entity = blueprint.entities.find((item) => item.name === output.entity);
  const fields = (output.fields ?? []).slice(0, 20);
  const common = {
    data_source: "workflow_output",
    workflow_id: selected.workflowId,
    workflow_output: output.name,
    entity: output.entity,
  };
  if (node.type === "table") {
    return {
      ...common,
      columns: fields,
      filter_field: undefined,
      filter_interactive: false,
      sort_field: undefined,
      global_date_field: undefined,
      global_filter_id: undefined,
    };
  }
  if (node.type === "chart") {
    const groupBy = entity?.fields.find((field) => fields.includes(field.name) && field.type !== "relation")?.name ?? fields[0];
    const valueField = entity?.fields.find((field) => fields.includes(field.name) && ["integer", "decimal"].includes(field.type))?.name;
    return {
      ...common,
      group_by: groupBy,
      value_field: valueField,
      aggregate: valueField ? "sum" : "count",
      analytics_filters: [],
      global_date_field: undefined,
      global_filter_id: undefined,
    };
  }
  return undefined;
}

function componentFieldOptions(
  blueprint: Blueprint,
  node: ViewNode,
  allowedTypes?: readonly string[],
): EntityField[] {
  const fields = fieldOptions(blueprint, node.props?.entity, allowedTypes);
  if ((node.type === "table" || node.type === "chart") && node.props?.data_source === "workflow_output") {
    const output = selectedWorkflowRecordOutput(blueprint, node);
    const exposed = new Set(output?.fields ?? []);
    return fields.filter((field) => exposed.has(field.name));
  }
  return fields;
}

const ANALYTICS_FILTER_FIELD_TYPES: readonly EntityField["type"][] = [
  "text", "long_text", "integer", "decimal", "boolean", "date", "datetime", "email", "phone", "enum",
];

function analyticsFilterOperators(field: EntityField | undefined): AnalyticsFilterOperator[] {
  if (!field) return ["equals"];
  if (["text", "long_text", "email", "phone"].includes(field.type)) return ["equals", "contains"];
  if (["integer", "decimal", "date"].includes(field.type)) {
    return ["equals", "gt", "gte", "lt", "lte"];
  }
  return ["equals"];
}

function readAnalyticsFilters(value: unknown): AnalyticsFilter[] {
  if (!Array.isArray(value)) return [];
  const operators = new Set<AnalyticsFilterOperator>(["equals", "contains", "gt", "gte", "lt", "lte"]);
  return value.filter((item): item is AnalyticsFilter =>
    item !== null && typeof item === "object" &&
    typeof (item as AnalyticsFilter).field === "string" &&
    operators.has((item as AnalyticsFilter).operator) &&
    typeof (item as AnalyticsFilter).value === "string",
  );
}

function usesWorkflowOutput(node: ViewNode): boolean {
  return (
    node.type === "text" && node.props?.content_source === "workflow_output"
  ) || (
    node.type === "stat" && node.props?.value_source === "workflow_output"
  ) || (
    (node.type === "table" || node.type === "chart") && node.props?.data_source === "workflow_output"
  );
}

function containsNodeType(root: ViewNode | undefined, type: string): boolean {
  return Boolean(root && (root.type === type || (root.children ?? []).some((child) => containsNodeType(child, type))));
}

function compatibleGlobalSelectFilters(
  root: ViewNode | undefined,
  blueprint: Blueprint,
  entityName: unknown,
): Array<{ id: string; label: string }> {
  if (!root || typeof entityName !== "string") return [];
  const entity = blueprint.entities.find((item) => item.name === entityName);
  if (!entity) return [];
  const options: Array<{ id: string; label: string }> = [];
  const visit = (node: ViewNode) => {
    if (node.type === "global_select_filter" && node.props?.entity === entityName) {
      const field = entity.fields.find((item) => item.name === node.props?.field);
      const label = typeof node.props?.label === "string" && node.props.label.trim()
        ? node.props.label.trim()
        : field?.label;
      if (field?.type === "enum" && hasSupportedGlobalSelectFilterOptions(field.options)) {
        options.push({ id: node.id, label: `${label ?? field.label} · ${field.label}` });
      } else if (field?.type === "boolean") {
        options.push({ id: node.id, label: `${label ?? field.label} · ${field.label} (Tak/Nie)` });
      } else if (field?.type === "relation" && field.target) {
        const target = blueprint.entities.find((item) => item.name === field.target);
        if (target) options.push({ id: node.id, label: `${label ?? field.label} · ${field.label} → ${target.label}` });
      }
    }
    for (const child of node.children ?? []) visit(child);
  };
  visit(root);
  return options;
}

function PropEditor({
  name,
  def,
  value,
  blueprint,
  node,
  pageRoot,
  onChange,
  onChangeMany,
}: {
  name: string;
  def: PropDefinition;
  value: unknown;
  blueprint: Blueprint;
  node: ViewNode;
  pageRoot?: ViewNode;
  onChange: (name: string, value: unknown) => void;
  onChangeMany: (values: Record<string, unknown>) => void;
}) {
  const id = `prop-${name}`;
  if (def.type === "analytics_filters") {
    return (
      <AnalyticsFiltersEditor
        id={id}
        fields={componentFieldOptions(blueprint, node, ANALYTICS_FILTER_FIELD_TYPES)}
        filters={readAnalyticsFilters(value)}
        maxFilters={12 - (node.props?.global_date_field ? 2 : 0) - (node.props?.global_filter_id ? 1 : 0) -
          (node.type === "report" && node.props?.global_text_field ? 1 : 0) -
          (node.type === "report" && node.props?.global_number_field ? 2 : 0)}
        globalDateFilter={Boolean(node.props?.global_date_field)}
        globalSelectFilter={Boolean(node.props?.global_filter_id)}
        readerTextFilter={node.type === "report" && Boolean(node.props?.global_text_field)}
        readerNumberFilter={node.type === "report" && Boolean(node.props?.global_number_field)}
        onChange={(filters) => onChange(name, filters)}
      />
    );
  }
  if (name === "global_filter_id" && (node.type === "stat" || node.type === "chart" || node.type === "table")) {
    const options = compatibleGlobalSelectFilters(pageRoot, blueprint, node.props?.entity);
    const selected = typeof value === "string" ? value : "";
    const selectionIsAvailable = options.some((option) => option.id === selected);
    return (
      <label htmlFor={id} className="bs-prop">
        <span id={`${id}-label`}>{def.label}</span>
        <select
          id={id}
          {...describedControl(id)}
          value={selectionIsAvailable ? selected : ""}
          onChange={(event) => onChange(name, event.target.value || undefined)}
        >
          <option value="">Bez filtra</option>
          {options.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
        <small id={`${id}-hint`}>Wiąże komponent z selektorem tej samej encji na bieżącej stronie.</small>
      </label>
    );
  }
  if (name === "global_filter_id" && node.type === "report") {
    const options = compatibleGlobalSelectFilters(pageRoot, blueprint, node.props?.entity);
    const selected = typeof value === "string" ? value : "";
    const selectionIsAvailable = options.some((option) => option.id === selected);
    return (
      <label htmlFor={id} className="bs-prop">
        <span id={`${id}-label`}>{def.label}</span>
        <select id={id} {...describedControl(id)} value={selectionIsAvailable ? selected : ""} onChange={(event) => onChange(name, event.target.value || undefined)}>
          <option value="">Bez filtra</option>
          {options.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
        <small id={`${id}-hint`}>Wiąże raport z selektorem tej samej encji na bieżącej stronie.</small>
      </label>
    );
  }
  if (node.type === "report" && name === "aggregate") {
    const currentAggregate = typeof value === "string" ? value : String(def.default ?? "count");
    const options = [
      ["count", "Liczba rekordów"],
      ["sum", "Suma"],
      ["avg", "Średnia"],
      ["min", "Minimum"],
      ["max", "Maksimum"],
    ] as const;
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select
          id={id}
          value={currentAggregate}
          onChange={(event) => {
            const nextAggregate = event.target.value;
            if (nextAggregate === "count") {
              onChangeMany({ aggregate: nextAggregate, value_field: undefined });
            } else {
              const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
              const currentField = numericFields.find((field) => field.name === node.props?.value_field);
              onChangeMany({ aggregate: nextAggregate, ...(!currentField ? { value_field: numericFields[0]?.name } : {}) });
            }
          }}
        >
          {options.map(([option, label]) => <option key={option} value={option}>{label}</option>)}
        </select>
      </label>
    );
  }
  const chartAggregate = node.type === "chart" || node.type === "report"
    ? node.props?.aggregate ?? (node.props?.value_field ? "sum" : "count")
    : undefined;
  const shownValue = value === undefined
    ? (node.type === "chart" || node.type === "report") && name === "aggregate"
      ? chartAggregate
      : def.default
    : value;

  if ((node.type === "table" || node.type === "chart") && name === "data_source") {
    const outputs = workflowRecordOutputs(blueprint);
    const configure = (workflowId: string, outputName: string) => {
      const values = workflowRecordBindingProps(blueprint, node, workflowId, outputName);
      if (values) onChangeMany(values);
    };
    return (
      <label htmlFor={id} className="bs-prop">
        <span id={`${id}-label`}>{def.label}</span>
        <select
          id={id}
          aria-labelledby={`${id}-label`}
          aria-describedby={outputs.length === 0 ? `${id}-hint` : undefined}
          value={shownValue === "workflow_output" ? "workflow_output" : "entity"}
          onChange={(event) => {
            if (event.target.value === "entity") {
              onChangeMany({
                data_source: "entity",
                workflow_id: undefined,
                workflow_output: undefined,
                entity: undefined,
                ...(node.type === "table"
                  ? { columns: [], filter_field: undefined, filter_interactive: false, sort_field: undefined }
                  : { group_by: undefined, value_field: undefined, aggregate: "count" }),
              });
              return;
            }
            const current = outputs.find((item) =>
              item.workflowId === node.props?.workflow_id && item.output.name === node.props?.workflow_output,
            ) ?? outputs[0];
            if (current) configure(current.workflowId, current.output.name);
          }}
        >
          <option value="entity">Encja</option>
          <option value="workflow_output" disabled={outputs.length === 0}>Wynik workflow</option>
        </select>
        {outputs.length === 0 && <small id={`${id}-hint`}>Dodaj w workflow krok query_records i zadeklaruj pola wyniku.</small>}
      </label>
    );
  }

  if ((node.type === "table" || node.type === "chart") && name === "workflow_id") {
    const outputs = workflowRecordOutputs(blueprint);
    const workflows = [...new Map(outputs.map((item) => [item.workflowId, item])).values()];
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select
          id={id}
          value={typeof shownValue === "string" ? shownValue : ""}
          disabled={workflows.length === 0}
          onChange={(event) => {
            const current = outputs.find((item) => item.workflowId === event.target.value);
            if (current) {
              const selected = outputs.find((item) => item.workflowId === current.workflowId && item.output.name === node.props?.workflow_output)
                ?? current;
              const values = workflowRecordBindingProps(blueprint, node, selected.workflowId, selected.output.name);
              if (values) onChangeMany(values);
            }
          }}
        >
          <option value="">— wybierz workflow —</option>
          {workflows.map((workflow) => <option key={workflow.workflowId} value={workflow.workflowId}>{workflow.workflowName}</option>)}
        </select>
      </label>
    );
  }

  if ((node.type === "table" || node.type === "chart") && name === "workflow_output") {
    const outputs = workflowRecordOutputs(blueprint, node.props?.workflow_id);
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select
          id={id}
          value={typeof shownValue === "string" ? shownValue : ""}
          disabled={outputs.length === 0}
          onChange={(event) => {
            const selected = outputs.find((item) => item.output.name === event.target.value);
            if (!selected) return;
            const values = workflowRecordBindingProps(blueprint, node, selected.workflowId, selected.output.name);
            if (values) onChangeMany(values);
          }}
        >
          <option value="">— wybierz kolekcję —</option>
          {outputs.map((item) => <option key={item.output.name} value={item.output.name}>{item.output.label} · {item.output.name}</option>)}
        </select>
      </label>
    );
  }

  if ((node.type === "text" || node.type === "stat") && name === "workflow_id") {
    const requiredOutputType = node.type === "stat" ? "number" : undefined;
    const workflows = (blueprint.workflows ?? []).filter((workflow) =>
      workflow.enabled !== false &&
      workflow.trigger.event === "manual" &&
      (workflow.outputs ?? []).some((output) =>
        requiredOutputType === undefined || (output.value_type ?? "text") === requiredOutputType,
      ),
    );
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select
          id={id}
          value={typeof shownValue === "string" ? shownValue : ""}
          onChange={(event) => {
            const workflow = workflows.find((item) => item.id === event.target.value);
            const output = workflow?.outputs?.find((item) =>
              requiredOutputType === undefined || (item.value_type ?? "text") === requiredOutputType,
            );
            onChangeMany({
              workflow_id: event.target.value || undefined,
              workflow_output: output?.name,
            });
          }}
        >
          <option value="">— wybierz workflow —</option>
          {workflows.map((workflow) => <option key={workflow.id} value={workflow.id}>{workflow.name}</option>)}
        </select>
      </label>
    );
  }

  if ((node.type === "text" || node.type === "stat") && name === "workflow_output") {
    const workflow = blueprint.workflows?.find((item) => item.id === node.props?.workflow_id);
    const outputs = (workflow?.outputs ?? []).filter((output) =>
      node.type !== "stat" || (output.value_type ?? "text") === "number",
    );
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select
          id={id}
          value={typeof shownValue === "string" ? shownValue : ""}
          disabled={outputs.length === 0}
          onChange={(event) => onChange(name, event.target.value || undefined)}
        >
          <option value="">— wybierz wynik —</option>
          {outputs.map((output) => <option key={output.name} value={output.name}>{output.label} · {output.name}</option>)}
        </select>
      </label>
    );
  }

  if (node.type === "button" && name === "action") {
    return (
      <label htmlFor={id} className="bs-prop">
        <span>Akcja po kliknięciu</span>
        <select id={id} value={shownValue === "run_workflow" ? "run_workflow" : "none"} onChange={(e) => onChangeMany(e.target.value === "none"
          ? { action: "", workflow_id: undefined, workflow_bindings: undefined }
          : { action: e.target.value, workflow_bindings: {} })}>
          <option value="none">Brak akcji</option>
          <option value="run_workflow">Uruchom workflow ręczny</option>
        </select>
      </label>
    );
  }

  if (def.type === "workflow_bindings") {
    const workflow = blueprint.workflows?.find((candidate) =>
      candidate.id === node.props?.workflow_id &&
      candidate.enabled !== false &&
      candidate.trigger.event === "manual",
    );
    const parameters = workflow?.trigger.parameters ?? [];
    const bindings = value && typeof value === "object" && !Array.isArray(value)
      ? value as WorkflowInputBindings
      : {};
    const updateBinding = (parameterName: string, binding: { form_id: string; field: string } | undefined) => {
      const next = { ...bindings };
      if (binding) next[parameterName] = binding;
      else delete next[parameterName];
      onChange(name, next);
    };
    return (
      <fieldset className="bs-prop bs-form-workflow-defaults">
        <legend>{def.label}</legend>
        <small>Wartości z bieżącego formularza trafią do workflow. Pole relacji przekazuje ID wybranego rekordu. Pozostałe parametry wpiszesz przy uruchomieniu.</small>
        {!workflow ? (
          <p role="status">Wybierz aktywny workflow ręczny.</p>
        ) : parameters.length === 0 ? (
          <p role="status">Ten workflow nie deklaruje parametrów wejściowych.</p>
        ) : parameters.map((parameter) => (
          <WorkflowParameterBindingRow
            key={parameter.name}
            parameter={parameter}
            options={workflowFormInputOptions(pageRoot, blueprint.entities, parameter.type)}
            binding={bindings[parameter.name]}
            onChange={(binding) => updateBinding(parameter.name, binding)}
          />
        ))}
      </fieldset>
    );
  }

  if (node.type === "table" && name === "filter_value") {
    const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === node.props?.filter_field);
    if (field?.type === "tags") {
      return (
        <div className="bs-prop" role="status">
          <span>{def.label}</span>
          <small>Filtrowanie po liście tagów nie jest jeszcze obsługiwane.</small>
        </div>
      );
    }
    if (field?.type === "relation" && node.props?.filter_interactive === true) {
      return (
        <div className="bs-prop" role="status">
          <span>{def.label}</span>
          <small>Wartość wybiera użytkownik w aplikacji. Runtime pokaże rekordy dostępne dla jego roli.</small>
        </div>
      );
    }
    return <TableFilterValueEditor id={id} field={field} value={shownValue} onChange={(next) => onChange(name, next)} />;
  }

  if (node.type === "table" && name === "filter_interactive") {
    const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === node.props?.filter_field);
    if (field?.type !== "relation") return null;
    return (
      <label htmlFor={id} className="bs-prop">
        <span id={`${id}-label`}>{def.label}</span>
        <input
          id={id}
          {...describedControl(id)}
          type="checkbox"
          checked={Boolean(shownValue)}
          onChange={(event) => onChangeMany({
            filter_interactive: event.target.checked,
            ...(event.target.checked ? { filter_value: "", filter_operator: "equals" } : {}),
          })}
        />
        <small id={`${id}-hint`}>Włącza wyszukiwany wybór rekordu powiązanej encji w tabeli.</small>
      </label>
    );
  }

  if (node.type === "table" && name === "filter_operator") {
    const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === node.props?.filter_field);
    const supportsContains = tableFilterSupportsContains(field);
    const tagMembershipFilter = field?.type === "tags";
    const current = String(shownValue ?? "contains");
    const invalidForField = tagMembershipFilter
      ? current !== "contains"
      : !supportsContains && current === "contains";
    return (
      <label htmlFor={id} className="bs-prop">
        <span>{def.label}</span>
        <select id={id} value={current} onChange={(event) => onChange(name, event.target.value)}>
          {supportsContains
            ? <option value="contains">{tagMembershipFilter ? "Zawiera dokładny tag" : "Zawiera"}</option>
            : invalidForField && <option value="contains" disabled>Zawiera · nieobsługiwane dla tego pola</option>}
          {!tagMembershipFilter && <option value="equals">Równa się</option>}
        </select>
        {invalidForField && <small role="status">{tagMembershipFilter
          ? "Pole tagów wymaga warunku „Zawiera dokładny tag”."
          : "To pole wymaga warunku „Równa się”. Zmień warunek, aby filtr działał zgodnie z typem danych."}</small>}
      </label>
    );
  }

  if ((node.type === "chart" || node.type === "report") && name === "value_field") {
    if (chartAggregate === "count") {
      return (
        <div className="bs-prop" role="status">
          <span>{def.label}</span>
          <small>Liczba rekordów w każdej grupie nie wymaga pola wartości.</small>
        </div>
      );
    }
    const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
    if (numericFields.length === 0) {
      return (
        <div className="bs-prop" role="status">
          <span>{def.label}</span>
          <small>Dodaj do encji pole liczbowe albo wybierz agregację „Liczba rekordów”.</small>
        </div>
      );
    }
  }

  switch (def.type) {
    case "boolean":
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="checkbox"
            checked={Boolean(shownValue)}
            onChange={(e) => {
              if (node.type === "stat" && name === "comparison_enabled" && e.target.checked) {
                const dateFields = componentFieldOptions(blueprint, node, ["date", "datetime"]);
                const current = dateFields.find((field) => field.name === node.props?.comparison_date_field);
                onChangeMany({ comparison_enabled: true, comparison_date_field: current?.name ?? dateFields[0]?.name });
              } else {
                onChange(name, e.target.checked);
              }
            }}
          />
        </label>
      );

    case "number":
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="number"
            min={def.min}
            max={def.max}
            step={name === "target_value" ? "any" : 1}
            value={shownValue === undefined ? "" : String(shownValue)}
            onChange={(e) => onChange(name, e.target.value === "" ? undefined : Number(e.target.value))}
          />
        </label>
      );

    case "enum":
    case "entity":
    case "field":
    case "workflow": {
      const enumOptions = name === "aggregate" && node.type === "chart" && node.props?.kind === "funnel"
        ? def.options?.filter((option) => option === "count" || option === "sum")
        : name === "kind" && node.type === "chart" && usesWorkflowOutput(node)
          // Combo charts need two server aggregates of an entity; a workflow collection has none.
          ? def.options?.filter((option) => option !== "combo" || node.props?.kind === "combo")
          : def.options;
      const options: { value: string; label: string }[] =
        def.type === "enum"
          ? [...(enumOptions ?? [])].map((option) => ({
              value: option,
              label: name === "number_format"
                ? ({ number: "Liczba", currency: "Waluta" }[option] ?? option)
                : name === "group_interval"
                  ? ({ day: "Dzień (dokładna data)", month: "Miesiąc", quarter: "Kwartał", year: "Rok" }[option] ?? option)
                : name === "value_source" && node.type === "stat"
                  ? ({ aggregate: "Agregat encji", workflow_output: "Wynik workflow", formula: "Formuła z dwóch agregatów" }[option] ?? option)
                : name === "formula_operator"
                  ? ({ add: "Dodawanie (A + B)", subtract: "Odejmowanie (A − B)", multiply: "Mnożenie (A × B)", divide: "Dzielenie (A ÷ B)", percent: "Procent (A ÷ B × 100)" }[option] ?? option)
                : name === "formula_left_aggregate" || name === "formula_right_aggregate"
                  ? ({ count: "Liczba rekordów", sum: "Suma", avg: "Średnia", min: "Minimum", max: "Maksimum" }[option] ?? option)
                : (name === "aggregate" || name === "line_aggregate") && node.type === "chart"
                  ? ({ count: "Liczba rekordów", sum: "Suma", avg: "Średnia", min: "Minimum", max: "Maksimum" }[option] ?? option)
                : name === "kind" && node.type === "chart"
                  ? ({ bar: "Słupkowy", line: "Liniowy", area: "Obszarowy", pie: "Kołowy", donut: "Pierścieniowy", progress: "Postęp", stacked: "Słupkowy skumulowany", funnel: "Lejkowy", combo: "Kombinowany (słupki + linia)" }[option] ?? option)
                : name === "number_locale"
                  ? ({ "pl-PL": "Polski (Polska)", "en-GB": "English (UK)", "en-US": "English (US)" }[option] ?? option)
                  : name === "currency_code"
                    ? ({ PLN: "PLN · złoty polski", EUR: "EUR · euro", USD: "USD · dolar amerykański", GBP: "GBP · funt szterling" }[option] ?? option)
                    : name === "sort_by" && node.type === "report"
                      ? ({ group: "Grupa", value: "Wartość agregatu" }[option] ?? option)
                      : name === "sort_direction" && node.type === "report"
                        ? ({ asc: "Rosnąco", desc: "Malejąco" }[option] ?? option)
                      : option,
            }))
          : def.type === "entity"
            ? entityOptions(blueprint)
            : def.type === "field"
              ? componentFieldOptions(
                  blueprint,
                  node,
                  def.field_types ?? (node.type === "stat" && name === "value_field" ? ["integer", "decimal"] : undefined),
                ).map((field) => ({ value: field.name, label: fieldOptionLabel(field) }))
              : (blueprint.workflows ?? [])
                  .filter((workflow) =>
                    workflow.enabled !== false &&
                    workflow.trigger.event === "manual" &&
                    (node.type !== "text" || (workflow.outputs?.length ?? 0) > 0),
                  )
                  .map((workflow) => ({ value: workflow.id, label: workflow.name }));
      if (def.type === "field") {
        const allowedFieldTypes = def.field_types ??
          (node.type === "stat" && name === "value_field" ? ["integer", "decimal"] : undefined);
        const fields = componentFieldOptions(blueprint, node, allowedFieldTypes).filter((field) =>
          !(node.type === "report" && name === "series_field" && field.name === node.props?.group_by),
        );
        if (node.type === "stat" && name === "comparison_date_field" && fields.length === 0) {
          return (
            <div className="bs-prop" role="status">
              <span>{def.label}</span>
              <small>Dodaj do encji pole typu Data albo Data i czas, aby porównać okresy.</small>
            </div>
          );
        }
        if ((node.type === "stat" || node.type === "chart" || node.type === "table" || node.type === "report") && name === "global_date_field" && fields.length === 0) {
          return (
            <div className="bs-prop" role="status">
              <span>{def.label}</span>
              <small>Dodaj do encji pole typu Data, aby wiązać ten komponent z globalnym zakresem.</small>
            </div>
          );
        }
        if (node.type === "report" && (name === "global_text_field" || name === "global_number_field") && fields.length === 0) {
          return (
            <div className="bs-prop" role="status">
              <span>{def.label}</span>
              <small>{name === "global_text_field"
                ? "Dodaj do encji pole typu Tekst, Długi tekst, Email albo Telefon, aby czytelnik mógł filtrować raport tekstem."
                : "Dodaj do encji pole typu Liczba całkowita albo Liczba dziesiętna, aby czytelnik mógł filtrować raport zakresem."}</small>
            </div>
          );
        }
        if (node.type === "global_select_filter" && name === "field" && fields.length === 0) {
          return (
            <div className="bs-prop" role="status">
              <span>{def.label}</span>
              <small>Dodaj do encji pole typu Wybór z opcjami, pole Tak/Nie albo relację do encji docelowej.</small>
            </div>
          );
        }
        if (node.type === "report" && (name === "group_by" || name === "series_field") && fields.length === 0) {
          return (
            <div className="bs-prop" role="status">
              <span>{def.label}</span>
              <small>{name === "series_field"
                ? "Dodaj drugie pole raportu: tekst, liczba całkowita, data, email, telefon, wybór albo tak/nie."
                : "Dodaj do encji pole obsługiwane przez grupowanie raportu: tekst, liczba całkowita, data, email, telefon, wybór albo tak/nie."}</small>
            </div>
          );
        }
        const binding = (
          <SearchableFieldBinding
            key={`${node.id}:${node.props?.entity ?? ""}:${name}`}
            id={id}
            label={def.label}
            fields={fields}
            value={typeof shownValue === "string" ? shownValue : ""}
            onChange={(next) => {
              if (node.type === "table" && name === "filter_field") {
                const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === next);
                onChangeMany(tableFilterFieldDefaults(field));
              } else if (node.type === "chart" && name === "group_by") {
                const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === next);
                onChangeMany({
                  group_by: next || undefined,
                  ...(field?.type !== "date" ? { group_interval: undefined } : {}),
                });
              } else if (node.type === "report" && name === "group_by") {
                const field = componentFieldOptions(blueprint, node).find((candidate) => candidate.name === next);
                onChangeMany({
                  group_by: next || undefined,
                  ...(field?.type !== "date" ? { group_interval: undefined } : {}),
                  ...(!next || next === node.props?.series_field ? { series_field: undefined } : {}),
                });
              } else {
                onChange(name, next || undefined);
              }
            }}
          />
        );
        if (node.type === "report" && (name === "global_text_field" || name === "global_number_field")) {
          const selectedField = fields.find((field) => field.name === shownValue);
          return (
            <div className="bs-report-reader-binding">
              {binding}
              {selectedField && (
                <small className="bs-query-preview" aria-label={`Podgląd warunku: ${def.label}`}>
                  {name === "global_text_field"
                    ? `Podgląd warunku: ${selectedField.label} zawiera „tekst czytelnika” (bez rozróżniania wielkości liter). Pusty tekst nie filtruje.`
                    : `Podgląd warunku: ${selectedField.label} ≥ „od” i ≤ „do” (granice włącznie, jedną można pominąć).`}
                  {" "}Czytelnik wpisuje tylko wartość; Runtime buduje sparametryzowane zapytanie.
                </small>
              )}
            </div>
          );
        }
        return binding;
      }
      const enumHint = ENUM_HINTS[name];
      return (
        <label htmlFor={id} className="bs-prop">
          <span id={`${id}-label`}>{def.label}</span>
          <select
            id={id}
            {...(enumHint ? describedControl(id) : {})}
            value={String(shownValue ?? "")}
            onChange={(event) => {
              const nextValue = event.target.value;
              if (node.type === "chart" && name === "kind") {
                const lineReset = nextValue === "combo"
                  ? { line_aggregate: node.props?.line_aggregate ?? "count" }
                  : { line_aggregate: undefined, line_value_field: undefined };
                if (nextValue === "combo") {
                  onChangeMany({ kind: nextValue, series_field: undefined, ...lineReset });
                } else if (nextValue === "funnel") {
                  const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                  const currentValueField = numericFields.find((field) => field.name === node.props?.value_field)?.name;
                  const currentAggregate = node.props?.aggregate;
                  const nextAggregate = currentAggregate === "count" || (currentAggregate === "sum" && currentValueField)
                    ? currentAggregate
                    : currentValueField || numericFields[0] ? "sum" : "count";
                  onChangeMany({
                    kind: nextValue,
                    series_field: undefined,
                    aggregate: nextAggregate,
                    value_field: nextAggregate === "count" ? undefined : currentValueField ?? numericFields[0]?.name,
                    ...lineReset,
                  });
                } else if (nextValue !== "stacked") {
                  onChangeMany({ kind: nextValue, series_field: undefined, ...lineReset });
                } else {
                  const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                  const currentValueField = numericFields.find((field) => field.name === node.props?.value_field)?.name;
                  const currentAggregate = node.props?.aggregate;
                  const nextAggregate = currentAggregate === "count" || currentAggregate === "sum"
                    ? currentAggregate
                    : currentValueField || numericFields[0] ? "sum" : "count";
                  const seriesFields = componentFieldOptions(blueprint, node, ["text", "integer", "boolean", "date", "email", "phone", "enum"]);
                  const currentSeriesField = seriesFields.find((field) => field.name === node.props?.series_field && field.name !== node.props?.group_by)?.name;
                  const defaultSeriesField = currentSeriesField ?? seriesFields.find((field) => field.name !== node.props?.group_by)?.name;
                  onChangeMany({
                    kind: nextValue,
                    series_field: defaultSeriesField,
                    aggregate: nextAggregate,
                    value_field: nextAggregate === "count" ? undefined : currentValueField ?? numericFields[0]?.name,
                    ...lineReset,
                  });
                }
              } else if (def.type === "entity") {
                const entity = blueprint.entities.find((candidate) => candidate.name === nextValue);
                onChangeMany({
                  ...(entity ? getEntityBindingDefaults(node.type, entity) : clearedEntityBindings(node.type)),
                  ...(node.type === "chart" || node.type === "report" ? { analytics_filters: [] } : {}),
                  ...(node.type === "report" ? { series_field: undefined, global_text_field: undefined, global_number_field: undefined } : {}),
                  ...(node.type === "chart" || node.type === "stat" || node.type === "table" || node.type === "report" ? { global_date_field: undefined } : {}),
                  ...(node.type === "chart" || node.type === "stat" || node.type === "table" || node.type === "report" ? { global_filter_id: undefined } : {}),
                  ...(node.type === "form" ? { workflow_defaults: {} } : {}),
                });
              } else if ((node.type === "chart" || node.type === "report") && name === "aggregate") {
                if (nextValue === "count") {
                  onChangeMany({ aggregate: nextValue, value_field: undefined });
                } else {
                  const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                  const currentField = numericFields.find((field) => field.name === node.props?.value_field);
                  onChangeMany({ aggregate: nextValue, ...(!currentField ? { value_field: numericFields[0]?.name } : {}) });
                }
              } else if (node.type === "chart" && name === "line_aggregate") {
                if (nextValue === "count") {
                  onChangeMany({ line_aggregate: nextValue, line_value_field: undefined });
                } else {
                  const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                  const currentField = numericFields.find((field) => field.name === node.props?.line_value_field);
                  onChangeMany({ line_aggregate: nextValue, ...(!currentField ? { line_value_field: numericFields[0]?.name } : {}) });
                }
              } else if (node.type === "chart" && name === "data_source") {
                onChangeMany({
                  data_source: nextValue,
                  ...(nextValue === "workflow_output" ? { analytics_filters: [], global_date_field: undefined, global_filter_id: undefined } : {}),
                  ...(nextValue === "workflow_output" && node.props?.kind === "combo"
                    ? { kind: "bar", line_aggregate: undefined, line_value_field: undefined }
                    : {}),
                });
              } else if (node.type === "stat" && name === "value_source") {
                const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                onChangeMany({
                  value_source: nextValue,
                  ...(nextValue === "workflow_output"
                    ? { analytics_filters: [], comparison_enabled: false, global_date_field: undefined, global_filter_id: undefined }
                    : {}),
                  // A computed stat has no period comparison; start from sum(first numeric) ÷ count.
                  ...(nextValue === "formula"
                    ? {
                        comparison_enabled: false,
                        comparison_date_field: undefined,
                        ...(!node.props?.formula_left_field && (node.props?.formula_left_aggregate ?? "sum") !== "count"
                          ? { formula_left_field: numericFields[0]?.name }
                          : {}),
                      }
                    : {}),
                });
              } else if (node.type === "stat" && (name === "formula_left_aggregate" || name === "formula_right_aggregate")) {
                const fieldProp = name === "formula_left_aggregate" ? "formula_left_field" : "formula_right_field";
                if (nextValue === "count") {
                  onChangeMany({ [name]: nextValue, [fieldProp]: undefined });
                } else {
                  const numericFields = componentFieldOptions(blueprint, node, ["integer", "decimal"]);
                  const currentField = numericFields.find((field) => field.name === node.props?.[fieldProp]);
                  onChangeMany({ [name]: nextValue, ...(!currentField ? { [fieldProp]: numericFields[0]?.name } : {}) });
                }
              } else if (node.type === "table" && name === "data_source") {
                onChangeMany({
                  data_source: nextValue,
                  ...(nextValue === "workflow_output" ? { global_date_field: undefined, global_filter_id: undefined } : {}),
                });
              } else if (node.type === "button" && name === "workflow_id") {
                onChangeMany({ workflow_id: nextValue || undefined, workflow_bindings: {} });
              } else {
                onChange(name, nextValue || undefined);
              }
            }}
          >
            <option value="">{def.type === "workflow" ? "— wybierz workflow —" : "—"}</option>
            {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
          {enumHint && <small id={`${id}-hint`}>{enumHint}</small>}
        </label>
      );
    }

    case "field_list": {
      const options = componentFieldOptions(blueprint, node);
      const selected = Array.isArray(shownValue)
        ? shownValue.filter((field): field is string => typeof field === "string")
        : [];
      return (
        <FieldListEditor
          key={`${node.id}:${node.props?.entity ?? ""}:${name}`}
          label={def.label}
          fields={options}
          selected={selected}
          requiredFields={node.type === "form" ? options.filter((field) => field.required).map((field) => field.name) : []}
          onChange={(next) => onChangeMany({
            [name]: next,
            ...(node.type === "form"
              ? { workflow_defaults: retainFormWorkflowDefaults(node.props?.workflow_defaults, next) }
              : {}),
          })}
        />
      );
    }

    case "workflow_defaults": {
      const selected = Array.isArray(node.props?.fields)
        ? node.props.fields.filter((field): field is string => typeof field === "string")
        : [];
      const entity = blueprint.entities.find((candidate) => candidate.name === node.props?.entity);
      const selectedFields = selected.flatMap((fieldName) => {
        const field = entity?.fields.find((candidate) => candidate.name === fieldName);
        return field ? [field] : [];
      });
      const bindings = value && typeof value === "object" && !Array.isArray(value)
        ? value as WorkflowFieldBindings
        : {};
      const updateBinding = (fieldName: string, binding: { workflow_id: string; output: string } | undefined) => {
        const next = { ...bindings };
        if (binding) next[fieldName] = binding;
        else delete next[fieldName];
        onChange(name, next);
      };

      return (
        <fieldset className="bs-prop bs-form-workflow-defaults">
          <legend>{def.label}</legend>
          <small>Wynik pojawi się jako wartość początkowa. Ręczna edycja pola pozostaje nienaruszona.</small>
          {selectedFields.length === 0 ? (
            <p role="status">Wybierz najpierw pola formularza.</p>
          ) : selectedFields.map((field) => {
            const compatible = formFieldWorkflowOutputs(field, blueprint.workflows ?? []);
            const workflows = [...new Map(compatible.map(({ workflow }) => [workflow.id, workflow])).values()];
            const binding = bindings[field.name];
            const workflow = workflows.find((candidate) => candidate.id === binding?.workflow_id);
            const outputs = compatible.filter((item) => item.workflow.id === workflow?.id).map((item) => item.output);
            const workflowSelectId = `${id}-${field.name}-workflow`;
            const outputSelectId = `${id}-${field.name}-output`;
            return (
              <div className="bs-form-workflow-default-row" key={field.name}>
                <strong>{field.label || field.name}</strong>
                {field.type === "enum" && (
                  <small>Wartość tekstowa zostanie użyta tylko wtedy, gdy dokładnie odpowiada jednej z opcji pola.</small>
                )}
                {field.type === "relation" && (
                  <small>Workflow musi zwrócić dodatnie ID rekordu. Runtime użyje go tylko wtedy, gdy bieżąca rola może odczytać ten rekord.</small>
                )}
                {workflows.length === 0 ? (
                  <small role="status">Brak aktywnego workflow ręcznego z wynikiem zgodnym z typem {field.type}.</small>
                ) : (
                  <>
                    <label htmlFor={workflowSelectId} className="bs-prop">
                      <span>Workflow</span>
                      <select
                        id={workflowSelectId}
                        aria-label={`Workflow dla pola ${field.label || field.name}`}
                        value={workflow?.id ?? ""}
                        onChange={(event) => {
                          const nextWorkflow = workflows.find((candidate) => candidate.id === event.target.value);
                          const firstOutput = compatible.find((item) => item.workflow.id === nextWorkflow?.id)?.output;
                          updateBinding(field.name, nextWorkflow && firstOutput
                            ? { workflow_id: nextWorkflow.id, output: firstOutput.name }
                            : undefined);
                        }}
                      >
                        <option value="">— brak powiązania —</option>
                        {workflows.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}
                      </select>
                    </label>
                    <label htmlFor={outputSelectId} className="bs-prop">
                      <span>Wynik</span>
                      <select
                        id={outputSelectId}
                        aria-label={`Wynik workflow dla pola ${field.label || field.name}`}
                        value={outputs.some((output) => output.name === binding?.output) ? binding?.output : ""}
                        disabled={!workflow || outputs.length === 0}
                        onChange={(event) => updateBinding(field.name, workflow && event.target.value
                          ? { workflow_id: workflow.id, output: event.target.value }
                          : undefined)}
                      >
                        <option value="">— wybierz wynik —</option>
                        {outputs.map((output) => <option key={output.name} value={output.name}>{output.label} · {output.name}</option>)}
                      </select>
                    </label>
                  </>
                )}
              </div>
            );
          })}
        </fieldset>
      );
    }

    default:
      return (
        <label htmlFor={id} className="bs-prop">
          <span>{def.label}</span>
          <input
            id={id}
            type="text"
            value={String(shownValue ?? "")}
            onChange={(e) => onChange(name, e.target.value)}
          />
          {node.type === "stat" && name === "comparison_timezone" && (
            <small>Użyj nazwy IANA, np. Europe/Warsaw. Okno dat uwzględnia lokalną dobę i zmianę czasu.</small>
          )}
        </label>
      );
  }
}

function TableFilterValueEditor({ id, field, value, onChange }: {
  id: string;
  field: EntityField | undefined;
  value: unknown;
  onChange: (value: string) => void;
}) {
  const current = String(value ?? "");
  if (!field) {
    return (
      <label htmlFor={id} className="bs-prop">
        <span>Wartość filtra</span>
        <input id={id} type="text" value={current} disabled />
        <small>Najpierw wybierz istniejące pole filtra.</small>
      </label>
    );
  }

  if (field.type === "enum" && (field.options?.length ?? 0) > 0) {
    const options = field.options ?? [];
    const stale = current !== "" && !options.includes(current);
    return (
      <label htmlFor={id} className="bs-prop">
        <span>Wartość filtra · {field.label}</span>
        <select id={id} value={current} onChange={(event) => onChange(event.target.value)}>
          <option value="">Dowolna wartość</option>
          {stale && <option value={current}>{current} · wartość spoza modelu</option>}
          {options.map((option) => <option key={option} value={option}>{option}</option>)}
        </select>
        {stale && <small role="status">Zapisana wartość nie występuje już na liście opcji.</small>}
      </label>
    );
  }

  if (field.type === "boolean") {
    const stale = current !== "" && current !== "true" && current !== "false";
    return (
      <label htmlFor={id} className="bs-prop">
        <span>Wartość filtra · {field.label}</span>
        <select id={id} value={current} onChange={(event) => onChange(event.target.value)}>
          <option value="">Dowolna wartość</option>
          {stale && <option value={current}>{current} · nieprawidłowa wartość</option>}
          <option value="true">Tak</option>
          <option value="false">Nie</option>
        </select>
        {stale && <small role="status">Wybierz „Tak” albo „Nie”, aby filtr zadziałał.</small>}
      </label>
    );
  }

  const inputType = field.type === "integer" || field.type === "decimal"
    ? "number"
    : field.type === "date" ? "date" : "text";
  return (
    <label htmlFor={id} className="bs-prop">
      <span>Wartość filtra · {field.label}</span>
      <input
        id={id}
        type={inputType}
        min={inputType === "number" ? field.min ?? undefined : undefined}
        max={inputType === "number" ? field.max ?? undefined : undefined}
        step={field.type === "integer" ? 1 : field.type === "decimal" ? "any" : undefined}
        maxLength={inputType === "text" ? field.max_length ?? 2000 : undefined}
        placeholder={
          field.type === "datetime" ? "2026-01-31T14:30:00Z"
            : field.type === "relation" ? "Identyfikator rekordu docelowego"
              : undefined
        }
        value={current}
        onChange={(event) => onChange(event.target.value)}
      />
      {field.type === "datetime" && <small>Wpisz datę i czas ISO. Bez podanej strefy Runtime przyjmuje UTC.</small>}
      {field.type === "relation" && <small>Filtr relacji porównuje identyfikator rekordu wskazanego przez encję docelową.</small>}
    </label>
  );
}

function AnalyticsFiltersEditor({ id, fields, filters, maxFilters, globalDateFilter, globalSelectFilter, readerTextFilter = false, readerNumberFilter = false, onChange }: {
  id: string;
  fields: EntityField[];
  filters: AnalyticsFilter[];
  maxFilters: number;
  globalDateFilter: boolean;
  globalSelectFilter: boolean;
  readerTextFilter?: boolean;
  readerNumberFilter?: boolean;
  onChange: (filters: AnalyticsFilter[]) => void;
}) {
  const operatorLabels: Record<AnalyticsFilterOperator, string> = {
    equals: "Równa się",
    contains: "Zawiera",
    gt: "Większe niż",
    gte: "Większe lub równe",
    lt: "Mniejsze niż",
    lte: "Mniejsze lub równe",
  };
  const updateFilter = (index: number, patch: Partial<AnalyticsFilter>) => {
    onChange(filters.map((filter, current) => current === index ? { ...filter, ...patch } : filter));
  };
  const addFilter = () => {
    const field = fields[0];
    if (!field || filters.length >= maxFilters) return;
    onChange([...filters, {
      field: field.name,
      operator: analyticsFilterOperators(field)[0] ?? "equals",
      value: "",
    }]);
  };
  const globalFilterNotes = [
    ...(globalDateFilter ? ["zakres dat (do dwóch warunków)"] : []),
    ...(globalSelectFilter ? ["filtr wyboru (jeden warunek)"] : []),
    ...(readerTextFilter ? ["filtr tekstu czytelnika (jeden warunek)"] : []),
    ...(readerNumberFilter ? ["zakres liczb czytelnika (do dwóch warunków)"] : []),
  ];

  return (
    <fieldset className="bs-prop bs-analytics-filters" aria-labelledby={`${id}-legend`}>
      <legend id={`${id}-legend`}>Filtry danych</legend>
      <small>Warunki łączą się przez „i”. Komponent pokaże tylko pasujące rekordy.</small>
      {maxFilters < 12 && <small>Powiązane filtry globalne ({globalFilterNotes.join(" i ")}) rezerwują miejsce w limicie API; dostępny limit filtrów ręcznych wynosi {maxFilters}.</small>}
      {filters.length > maxFilters && <small role="alert">Raport ma {filters.length} filtrów ręcznych, a dostępny limit to {maxFilters}. Usuń nadmiarowe filtry albo odłącz filtr globalny; do tego czasu projekt nie zostanie zapisany.</small>}
      {filters.length === 0 ? (
        <p className="bs-field-list-empty">Nie dodano filtrów.</p>
      ) : (
        <ol className="bs-analytics-filter-list">
          {filters.map((filter, index) => {
            const field = fields.find((candidate) => candidate.name === filter.field);
            const operators = analyticsFilterOperators(field);
            const operatorId = `${id}-${index}-operator`;
            const fieldId = `${id}-${index}-field`;
            return (
              <li key={`${filter.field}:${index}`} className="bs-analytics-filter-row">
                <label htmlFor={fieldId} className="bs-prop">
                  <span>Pole</span>
                  <select
                    id={fieldId}
                    value={filter.field}
                    onChange={(event) => {
                      const nextField = fields.find((candidate) => candidate.name === event.target.value);
                      if (nextField) updateFilter(index, {
                        field: nextField.name,
                        operator: analyticsFilterOperators(nextField)[0] ?? "equals",
                        value: "",
                      });
                    }}
                  >
                    {!field && <option value={filter.field} disabled>{filter.field} · nieobsługiwane pole</option>}
                    {fields.map((candidate) => (
                      <option key={candidate.name} value={candidate.name}>{fieldOptionLabel(candidate)}</option>
                    ))}
                  </select>
                </label>
                <label htmlFor={operatorId} className="bs-prop">
                  <span>Warunek</span>
                  <select
                    id={operatorId}
                    value={filter.operator}
                    onChange={(event) => updateFilter(index, { operator: event.target.value as AnalyticsFilterOperator })}
                  >
                    {!operators.includes(filter.operator) && (
                      <option value={filter.operator} disabled>{filter.operator} · niedostępny dla tego typu</option>
                    )}
                    {operators.map((operator) => (
                      <option key={operator} value={operator}>{operatorLabels[operator]}</option>
                    ))}
                  </select>
                </label>
                <TableFilterValueEditor
                  id={`${id}-${index}-value`}
                  field={field}
                  value={filter.value}
                  onChange={(value) => updateFilter(index, { value })}
                />
                {!filter.value.trim() && (
                  <small role="status">Wartość jest wymagana przed zapisaniem Blueprintu.</small>
                )}
                <button
                  type="button"
                  aria-label={`Usuń filtr ${index + 1}`}
                  onClick={() => onChange(filters.filter((_, current) => current !== index))}
                >
                  Usuń filtr
                </button>
              </li>
            );
          })}
        </ol>
      )}
      <button type="button" disabled={fields.length === 0 || filters.length >= maxFilters} onClick={addFilter}>
        Dodaj warunek {filters.length >= maxFilters ? `(limit ${maxFilters})` : ""}
      </button>
      {fields.length === 0 && (
        <small>Wybierz encję z polem tekstowym, liczbowym, logicznym, datą lub datą i czasem.</small>
      )}
    </fieldset>
  );
}

function SearchableFieldBinding({
  id,
  label,
  fields,
  value,
  onChange,
}: {
  id: string;
  label: string;
  fields: EntityField[];
  value: string;
  onChange: (value: string) => void;
}) {
  const [query, setQuery] = useState("");
  const matchingFields = searchEntityFields(fields, query);
  const selected = fields.find((field) => field.name === value);
  const staleValue = Boolean(value) && !selected;
  const visibleFields = selected && !matchingFields.some((field) => field.name === selected.name)
    ? [selected, ...matchingFields]
    : matchingFields;
  return (
    <div className="bs-field-binding">
      <label htmlFor={`${id}-search`} className="bs-prop">
        <span>Szukaj pola: {label}</span>
        <input
          id={`${id}-search`}
          type="search"
          maxLength={100}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Nazwa, typ lub relacja"
        />
      </label>
      <label htmlFor={id} className="bs-prop">
        <span>{label}</span>
        <select
          id={id}
          value={value}
          aria-invalid={staleValue || undefined}
          aria-describedby={staleValue || fields.length === 0 ? `${id}-status` : undefined}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">— wybierz pole —</option>
          {staleValue && <option value={value}>{value} · Pole nie istnieje</option>}
          {visibleFields.map((field) => (
            <option key={field.name} value={field.name}>{fieldOptionLabel(field)}</option>
          ))}
        </select>
      </label>
      {staleValue && (
        <small id={`${id}-status`} className="bs-field-list-missing" role="status">
          Powiązane pole „{value}” już nie istnieje. Wybierz dostępne pole albo wyczyść powiązanie.
        </small>
      )}
      {fields.length === 0 && <small id={`${id}-status`}>Najpierw wybierz encję z odpowiednimi polami.</small>}
      {fields.length > 0 && query.trim() && matchingFields.length === 0 && (
        <small role="status">Brak pasujących pól. Aktualnie wybrane pole pozostaje dostępne.</small>
      )}
    </div>
  );
}

function FieldListEditor({
  label,
  fields,
  selected,
  requiredFields,
  onChange,
}: {
  label: string;
  fields: EntityField[];
  selected: string[];
  requiredFields: string[];
  onChange: (fields: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const available = findAvailableFields(fields, selected, query);
  const fieldsByName = new Map(fields.map((field) => [field.name, field]));
  const missingCount = selected.filter((fieldName) => !fieldsByName.has(fieldName)).length;
  const omittedRequired = requiredFields.filter((fieldName) => !selected.includes(fieldName));

  return (
    <fieldset className="bs-prop bs-field-list">
      <legend>{label}</legend>
      <p className="bs-field-list-count" role="status">
        Wybrane: {selected.length} z {fields.length}{missingCount > 0 ? ` · brakujące: ${missingCount}` : ""}
      </p>
      {omittedRequired.length > 0 && (
        <p className="bs-field-list-warning" role="status">
          Formularz nie zawiera wymaganych pól: {omittedRequired.map((fieldName) => fieldsByName.get(fieldName)?.label ?? fieldName).join(", ")}.
          Zapis rekordu może zostać odrzucony.
        </p>
      )}
      {fields.length === 0 ? (
        <small>Najpierw wybierz encję z polami.</small>
      ) : (
        <>
          <label className="bs-field-search">
            <span>Szukaj pól</span>
            <input
              type="search"
              maxLength={100}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              aria-label={`Szukaj pól: ${label}`}
              placeholder="Nazwa, typ lub relacja"
            />
          </label>
          <section className="bs-field-list-selected" aria-label={`Wybrane pola: ${label}`}>
            <h4>Wybrane w tej kolejności</h4>
            {selected.length === 0 ? (
              <p className="bs-field-list-empty">Nie wybrano jeszcze żadnego pola.</p>
            ) : (
              <ol>
                {selected.map((fieldName, index) => {
                  const field = fieldsByName.get(fieldName);
                  const title = field ? fieldOptionLabel(field) : `${fieldName} · Pole nie istnieje`;
                  return (
                    <li key={`${fieldName}-${index}`} className={field ? undefined : "bs-field-list-missing"}>
                      <span className="bs-field-list-position" aria-hidden="true">{index + 1}.</span>
                      <span>{title}</span>
                      <div className="bs-field-list-actions">
                        <button
                          type="button"
                          aria-label={`Przesuń ${fieldName} w górę`}
                          disabled={index === 0}
                          onClick={() => onChange(moveSelectedField(selected, fieldName, -1))}
                        >↑</button>
                        <button
                          type="button"
                          aria-label={`Przesuń ${fieldName} w dół`}
                          disabled={index === selected.length - 1}
                          onClick={() => onChange(moveSelectedField(selected, fieldName, 1))}
                        >↓</button>
                        <button
                          type="button"
                          aria-label={`Usuń ${fieldName} z ${label}`}
                          onClick={() => onChange(toggleSelectedField(selected, fieldName))}
                        >Usuń</button>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
          <section className="bs-field-list-available" aria-label={`Dostępne pola: ${label}`}>
            <h4>Dostępne pola</h4>
            {available.length === 0 ? (
              <p className="bs-field-list-empty">
                {query ? "Brak pasujących pól." : "Wszystkie pola są już wybrane."}
              </p>
            ) : (
              available.map((field) => (
                <label key={field.name} className="bs-checkbox">
                  <input
                    type="checkbox"
                    checked={false}
                    onChange={() => onChange(toggleSelectedField(selected, field.name))}
                  />
                  {fieldOptionLabel(field)}
                </label>
              ))
            )}
          </section>
        </>
      )}
    </fieldset>
  );
}

export function PropertiesPanel({
  registry,
  blueprint,
  node,
  pageRoot,
  responsiveViewport,
  onResponsiveChange,
  onChange,
  onChangeMany,
  readOnly = false,
}: Props) {
  const [activeSection, setActiveSection] = useState<InspectorSectionId>("data");
  const tabsId = useId();
  if (!node) {
    return <p className="bs-empty">Zaznacz komponent, aby zobaczyć jego właściwości.</p>;
  }
  const definition = registry.get(node.type);
  if (!definition) {
    return <p className="bs-empty">Nieznany komponent: {node.type}</p>;
  }
  const workflowOutputBinding = usesWorkflowOutput(node);
  const hasEntitySource = Boolean(definition.props.entity) && !workflowOutputBinding;
  const entries = Object.entries(definition.props).filter(
    ([name]) =>
      name !== "entity" &&
      (name !== "target_value" || (node.type === "chart" && node.props?.kind === "progress")) &&
      (name !== "line_aggregate" || (node.type === "chart" && node.props?.kind === "combo")) &&
      (name !== "line_value_field" || (
        node.type === "chart" && node.props?.kind === "combo" && (node.props?.line_aggregate ?? "count") !== "count"
      )) &&
      (name !== "series_field" || (
        (node.type === "chart" && node.props?.kind === "stacked") ||
        (node.type === "report" && Boolean(node.props?.group_by))
      )) &&
      (name !== "currency_code" || node.props?.number_format === "currency") &&
      (name !== "workflow_bindings" || (
        node.type === "button" && node.props?.action === "run_workflow" && Boolean(node.props?.workflow_id)
      )) &&
      (name !== "workflow_id" || node.props?.action === "run_workflow" || (
        workflowOutputBinding && (node.type === "text" || node.type === "stat" || node.type === "table" || node.type === "chart")
      )) &&
      (name !== "workflow_output" || (
        workflowOutputBinding && (node.type === "text" || node.type === "stat" || node.type === "table" || node.type === "chart")
      )) &&
      (name !== "analytics_filters" || (
        (node.type === "stat" && node.props?.value_source !== "workflow_output") ||
        (node.type === "chart" && node.props?.data_source !== "workflow_output") ||
        node.type === "report"
      )) &&
      (name !== "global_date_field" || (
        (node.type === "stat" && node.props?.value_source !== "workflow_output") ||
        ((node.type === "chart" || node.type === "table") && node.props?.data_source !== "workflow_output") ||
        node.type === "report"
      )) &&
      (name !== "global_filter_id" || (
        (node.type === "stat" && node.props?.value_source !== "workflow_output") ||
        ((node.type === "chart" || node.type === "table") && node.props?.data_source !== "workflow_output") ||
        node.type === "report"
      )) &&
      (name !== "group_interval" || (
        ((node.type === "chart" && !workflowOutputBinding) || node.type === "report") &&
        componentFieldOptions(blueprint, node).some((field) => field.name === node.props?.group_by && field.type === "date")
      )) &&
      (!name.startsWith("formula_") || (
        node.type === "stat" && node.props?.value_source === "formula" &&
        (name !== "formula_left_field" || (node.props?.formula_left_aggregate ?? "sum") !== "count") &&
        (name !== "formula_right_field" || (node.props?.formula_right_aggregate ?? "count") !== "count")
      )) &&
      !(node.type === "stat" && node.props?.value_source === "formula" && (name === "aggregate" || name === "value_field")) &&
      (!name.startsWith("comparison_") || (
        node.type === "stat" &&
        node.props?.value_source !== "workflow_output" &&
        node.props?.value_source !== "formula" &&
        (name === "comparison_enabled" || node.props?.comparison_enabled === true)
      )) &&
      (name !== "content" || (
        node.type !== "text" || node.props?.content_source !== "workflow_output"
      )) &&
      (name !== "filter_interactive" || (
        node.type === "table" &&
        node.props?.data_source !== "workflow_output" &&
        componentFieldOptions(blueprint, node).some((field) =>
          field.name === node.props?.filter_field && field.type === "relation",
        )
      )) &&
      (name !== "filter_required" || (node.type === "table" && node.props?.filter_interactive === true)) &&
      !(node.type === "stat" && workflowOutputBinding && (name === "aggregate" || name === "value_field")) &&
      !(node.type === "stat" && name === "value_field" && (node.props?.aggregate ?? "count") === "count"),
  );
  const breakpoint = responsiveViewport === "desktop" ? null : responsiveViewport;
  const responsiveValue = breakpoint ? node.responsive?.[breakpoint] ?? {} : {};
  const updateResponsive = (name: keyof ResponsiveLayout, value: ResponsiveLayout[keyof ResponsiveLayout] | undefined) => {
    if (!breakpoint) return;
    const nextBreakpoint = { ...responsiveValue, [name]: value };
    if (value === undefined) delete nextBreakpoint[name];
    const next = { ...node.responsive, [breakpoint]: nextBreakpoint };
    if (Object.keys(nextBreakpoint).length === 0) delete next[breakpoint];
    onResponsiveChange(Object.keys(next).length > 0 ? next : undefined);
  };
  const sections = buildInspectorSections(entries);
  const availableSections = INSPECTOR_SECTIONS.filter(
    (section) => section.id === "responsive" || sections.has(section.id),
  );
  const selectedSection = availableSections.some((section) => section.id === activeSection)
    ? activeSection
    : availableSections[0]?.id ?? "responsive";
  const selectedProperties = sections.get(selectedSection) ?? [];
  return (
    <div className="bs-properties">
      <header>
        <strong>{definition.label}</strong>
        <code>{node.id}</code>
      </header>
      {readOnly && <p className="bs-feature-note" role="status">Ta warstwa jest zablokowana. Odblokuj ją w drzewie warstw, aby edytować właściwości.</p>}
      {node.type === "button" && (
        <p className="bs-feature-note" role="note">
          Przycisk może uruchomić aktywny workflow ręczny. Runtime i backend sprawdzają uprawnienia roli przed wykonaniem.
        </p>
      )}
      {node.type === "date_filter" && (
        <p className="bs-feature-note" role="note">
          Na stronie może być jeden taki filtr. Wskaźniki, wykresy i tabele korzystają z niego po wskazaniu pola typu Data w ustawieniu „Pole globalnego zakresu dat”.
        </p>
      )}
      {node.type === "global_select_filter" && (
        <p className="bs-feature-note" role="note">
          Wybierz pole wyboru, pole Tak/Nie albo relację. Opcje relacji są ładowane z rekordów widocznych dla bieżącej roli. Powiązane tabele, wskaźniki, wykresy i raporty użyją tego samego filtra strony.
        </p>
      )}
      {(node.type === "stat" || node.type === "chart" || node.type === "table") &&
        typeof node.props?.global_filter_id === "string" && node.props.global_filter_id &&
        compatibleGlobalSelectFilters(pageRoot, blueprint, node.props?.entity).every((option) => option.id !== node.props?.global_filter_id) && (
          <p className="bs-feature-note" role="alert">
            Powiązany filtr nie jest dostępny na tej stronie lub używa innej encji. Wybierz zgodny filtr w sekcji Dane albo usuń powiązanie.
          </p>
        )}
      {(node.type === "stat" || node.type === "chart" || node.type === "table") &&
        typeof node.props?.global_date_field === "string" && node.props.global_date_field &&
        pageRoot && !containsNodeType(pageRoot, "date_filter") && (
          <p className="bs-feature-note" role="alert">
            Dodaj komponent „Zakres dat” do tej strony, aby powiązanie pola daty mogło działać.
          </p>
        )}
      {entries.length === 0 && <small>Ten komponent nie ma właściwości.</small>}
      <div className="bs-inspector-tabs" role="tablist" aria-label="Sekcje właściwości">
        {availableSections.map((section) => (
          <button
            key={section.id}
            type="button"
            id={`${tabsId}-tab-${section.id}`}
            role="tab"
            aria-selected={selectedSection === section.id}
            aria-controls={`${tabsId}-panel`}
            tabIndex={selectedSection === section.id ? 0 : -1}
            onClick={() => setActiveSection(section.id)}
            onKeyDown={(event) => {
              if (event.key !== "ArrowLeft" && event.key !== "ArrowRight" && event.key !== "Home" && event.key !== "End") return;
              const nextSection = nextInspectorSection(availableSections, section.id, event.key);
              if (!nextSection) return;
              event.preventDefault();
              setActiveSection(nextSection);
              const nextIndex = availableSections.findIndex((candidate) => candidate.id === nextSection);
              event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("[role='tab']")[nextIndex]?.focus();
            }}
          >
            {section.label}
          </button>
        ))}
      </div>
      <div
        id={`${tabsId}-panel`}
        className="bs-inspector-tabpanel"
        role="tabpanel"
        aria-labelledby={`${tabsId}-tab-${selectedSection}`}
        tabIndex={0}
      >
      {selectedSection === "responsive" ? (
        <details className="bs-prop-group bs-responsive-group" open>
          <summary>Układ dla urządzenia</summary>
          <div className="bs-prop-group-content">
            {breakpoint === null ? (
              <p className="bs-feature-note" role="status">
                Wybierz Tablet lub Telefon w pasku nad Canvas, aby ustawić nadpisania dla danego widoku.
              </p>
            ) : (
              <>
                <p className="bs-feature-note">
                  Nadpisania dotyczą tylko widoku: {breakpoint === "tablet" ? "tablet" : "telefon"}. Pozostałe wartości dziedziczą ustawienia bazowe.
                </p>
                <fieldset className="bs-inspector-fields" disabled={readOnly}>
                  <ResponsiveNumber
                    label="Szerokość (%)"
                    value={responsiveValue.width_percent}
                    min={10}
                    max={100}
                    onChange={(value) => updateResponsive("width_percent", value)}
                  />
                  <ResponsiveNumber
                    label="Minimalna wysokość (px)"
                    value={responsiveValue.min_height}
                    min={0}
                    max={2000}
                    onChange={(value) => updateResponsive("min_height", value)}
                  />
                  {definition.container && (
                    <>
                      <ResponsiveSelect label="Układ" value={responsiveValue.layout} options={[["block", "Blokowy"], ["flex", "Flex"], ["grid", "Siatka"]]} onChange={(value) => updateResponsive("layout", value as ResponsiveLayout["layout"] | undefined)} />
                      <ResponsiveSelect label="Kierunek" value={responsiveValue.direction} options={[["column", "Kolumna"], ["row", "Wiersz"]]} onChange={(value) => updateResponsive("direction", value as ResponsiveLayout["direction"] | undefined)} />
                      <ResponsiveNumber label="Kolumny siatki" value={responsiveValue.columns} min={1} max={12} onChange={(value) => updateResponsive("columns", value)} />
                      <ResponsiveNumber label="Odstęp (px)" value={responsiveValue.gap} min={0} max={64} onChange={(value) => updateResponsive("gap", value)} />
                      <ResponsiveNumber label="Wypełnienie (px)" value={responsiveValue.padding} min={0} max={64} onChange={(value) => updateResponsive("padding", value)} />
                      <ResponsiveSelect label="Wyrównanie" value={responsiveValue.align} options={[["stretch", "Rozciągnij"], ["start", "Początek"], ["center", "Środek"], ["end", "Koniec"]]} onChange={(value) => updateResponsive("align", value as ResponsiveLayout["align"] | undefined)} />
                      <ResponsiveSelect label="Rozmieszczenie" value={responsiveValue.justify} options={[["start", "Początek"], ["center", "Środek"], ["end", "Koniec"], ["space_between", "Równe odstępy"]]} onChange={(value) => updateResponsive("justify", value as ResponsiveLayout["justify"] | undefined)} />
                    </>
                  )}
                </fieldset>
                <button
                  type="button"
                  disabled={readOnly || !node.responsive?.[breakpoint]}
                  onClick={() => {
                    const next = { ...node.responsive };
                    delete next[breakpoint];
                    onResponsiveChange(Object.keys(next).length ? next : undefined);
                  }}
                >
                  Wyczyść ustawienia dla {breakpoint === "tablet" ? "tabletu" : "telefonu"}
                </button>
              </>
            )}
          </div>
        </details>
      ) : (
        <>
        {selectedSection === "data" && hasEntitySource && (
          <EntitySourceBinding
            blueprint={blueprint}
            node={node}
            disabled={readOnly}
            onChangeMany={onChangeMany}
          />
        )}
        <fieldset className="bs-inspector-fields" disabled={readOnly}>
          {selectedProperties.map(([name, def]) => (
            <PropEditor
              key={name}
              name={name}
              def={def}
              value={node.props?.[name]}
              blueprint={blueprint}
              node={node}
              pageRoot={pageRoot}
              onChange={onChange}
              onChangeMany={onChangeMany}
            />
          ))}
        </fieldset>
        </>
      )}
      </div>
    </div>
  );
}

function WorkflowParameterBindingRow({ parameter, options, binding, onChange }: {
  parameter: WorkflowParameter;
  options: WorkflowFormInputOption[];
  binding?: WorkflowInputBindings[string];
  onChange: (binding: WorkflowInputBindings[string] | undefined) => void;
}) {
  const formOptions = [...new Map(options.map((option) => [option.formId, option.formLabel])).entries()];
  const selectedFormId = formOptions.some(([formId]) => formId === binding?.form_id) ? binding?.form_id : "";
  const fieldOptions = options.filter((option) => option.formId === selectedFormId);
  const selectedField = fieldOptions.find((option) => option.field.name === binding?.field)?.field.name ?? "";
  const rowId = `prop-workflow_bindings-${parameter.name}`;

  return (
    <div className="bs-form-workflow-default-row">
      <strong>{parameter.label} · {parameter.type}{parameter.required === false ? " · opcjonalny" : " · wymagany"}</strong>
      {options.length === 0 ? (
        <>
          <small role="status">Brak pól formularza zgodnych z typem {parameter.type}; parametr zostanie wpisany przy uruchomieniu.</small>
          {binding && <button type="button" onClick={() => onChange(undefined)}>Usuń nieaktualne powiązanie</button>}
        </>
      ) : (
        <>
          <label htmlFor={`${rowId}-form`} className="bs-prop">
            <span>Formularz</span>
            <select
              id={`${rowId}-form`}
              value={selectedFormId}
              onChange={(event) => {
                const nextForm = event.target.value;
                const firstField = options.find((option) => option.formId === nextForm)?.field.name;
                onChange(nextForm && firstField ? { form_id: nextForm, field: firstField } : undefined);
              }}
            >
              <option value="">— wpisz przy uruchomieniu —</option>
              {formOptions.map(([formId, label]) => <option key={formId} value={formId}>{label}</option>)}
            </select>
          </label>
          <label htmlFor={`${rowId}-field`} className="bs-prop">
            <span>Pole formularza</span>
            <select
              id={`${rowId}-field`}
              value={selectedField}
              disabled={!selectedFormId}
              onChange={(event) => onChange(selectedFormId && event.target.value
                ? { form_id: selectedFormId, field: event.target.value }
                : undefined)}
            >
              <option value="">— wybierz pole —</option>
              {fieldOptions.map(({ field, fieldLabel }) => <option key={field.name} value={field.name}>{fieldLabel}</option>)}
            </select>
          </label>
        </>
      )}
    </div>
  );
}

// Hints sit inside the wrapping <label>; without an explicit name the hint text would be
// read as part of the control's accessible name. Name the control by its title span and
// expose the hint as a description instead.
function describedControl(id: string): { "aria-labelledby": string; "aria-describedby": string } {
  return { "aria-labelledby": `${id}-label`, "aria-describedby": `${id}-hint` };
}

const ENUM_HINTS: Partial<Record<string, string>> = {
  number_format: "Wartość źródłowa pozostaje bez zmian; wybierasz wyłącznie sposób jej prezentacji.",
  number_locale: "Ustawienie wpływa na separatory i zapis widocznych liczb.",
  currency_code: "Używane tylko przy formacie Waluta. Eksport CSV/XLSX zachowuje wartość źródłową bez formatowania.",
};

function EntitySourceBinding({ blueprint, node, disabled, onChangeMany }: {
  blueprint: Blueprint;
  node: ViewNode;
  disabled: boolean;
  onChangeMany: (values: Record<string, unknown>) => void;
}) {
  const id = "prop-entity";
  const selectedEntity = blueprint.entities.find((entity) => entity.name === node.props?.entity);
  return (
    <fieldset className="bs-data-source-card" disabled={disabled}>
      <legend>Źródło danych</legend>
      <label htmlFor={id} className="bs-prop">
        <span>Encja źródłowa</span>
        <select
          id={id}
          aria-describedby={`${id}-hint`}
          value={selectedEntity?.name ?? ""}
          onChange={(event) => {
            const next = blueprint.entities.find((entity) => entity.name === event.target.value);
            onChangeMany(next ? getEntityBindingDefaults(node.type, next) : clearedEntityBindings(node.type));
          }}
        >
          <option value="">— wybierz encję —</option>
          {entityOptions(blueprint).map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </select>
      </label>
      {selectedEntity ? (
        <p className="bs-data-source-summary" role="status">
          <strong>{selectedEntity.label}</strong>
          <span>{selectedEntity.fields.length} pól · {selectedEntity.fields.filter((field) => field.type === "relation").length} relacji</span>
        </p>
      ) : (
        <p className="bs-data-source-empty">Wybierz encję, aby dobrać pola, filtry i sortowanie.</p>
      )}
      <small id={`${id}-hint`}>Zmiana encji dopasuje domyślne pola tego komponentu.</small>
    </fieldset>
  );
}

function ResponsiveNumber({ label, value, min, max, onChange }: {
  label: string;
  value: number | undefined;
  min: number;
  max: number;
  onChange: (value: number | undefined) => void;
}) {
  const id = `responsive-${label.toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <label htmlFor={id} className="bs-prop">
      <span>{label}</span>
      <input id={id} type="number" min={min} max={max} value={value ?? ""} onChange={(event) => onChange(event.target.value === "" ? undefined : Number(event.target.value))} />
    </label>
  );
}

function ResponsiveSelect({ label, value, options, onChange }: {
  label: string;
  value: string | undefined;
  options: [string, string][];
  onChange: (value: string | undefined) => void;
}) {
  const id = `responsive-${label.toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <label htmlFor={id} className="bs-prop">
      <span>{label}</span>
      <select id={id} value={value ?? ""} onChange={(event) => onChange(event.target.value || undefined)}>
        <option value="">Dziedzicz bazowe</option>
        {options.map(([option, title]) => <option key={option} value={option}>{title}</option>)}
      </select>
    </label>
  );
}
