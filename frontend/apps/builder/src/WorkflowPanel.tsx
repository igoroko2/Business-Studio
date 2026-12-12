import type {
  Entity,
  EntityField,
  Page,
  Workflow,
  WorkflowCondition,
  WorkflowOutput,
  WorkflowParameter,
  WorkflowQueryFilter,
  WorkflowStep,
  WorkflowTrigger,
  WorkflowValue,
} from "@business-studio/renderer";
import { useEffect, useState, type FormEvent } from "react";
import { loadIntegrations, type IntegrationAction, type IntegrationManifest } from "./integrations";
import { listConnections, type IntegrationConnection } from "./integrationConnections";
import {
  formatWorkflowRunDate,
  workflowRunDuration,
  workflowRunEventLabel,
  workflowRunStatusLabel,
  workflowStepLabel,
  workflowStepStatusLabel,
} from "./workflowRunPresentation";
import {
  collectWorkflowRecordOutputCandidates,
  collectWorkflowScalarOutputNames,
  variableNamesFromReferences,
  workflowReferencesForStep,
  workflowTriggerReferences,
} from "./workflowReferences";

type Role = { name: string; label: string; admin?: boolean };

type ScheduledReportTarget = {
  pageId: string;
  pageTitle: string;
  reportId: string;
  reportTitle: string;
};

function scheduledReportTargets(pages: Page[]): ScheduledReportTarget[] {
  const targets: ScheduledReportTarget[] = [];
  for (const page of pages) {
    const visit = (node: Page["root"]) => {
      if (node.type === "report") {
        const title = node.props?.title;
        targets.push({
          pageId: page.id,
          pageTitle: page.title,
          reportId: node.id,
          reportTitle: typeof title === "string" && title.trim() ? title : node.id,
        });
      }
      node.children?.forEach(visit);
    };
    visit(page.root);
  }
  return targets;
}

function scheduledReportValue(target: Pick<ScheduledReportTarget, "pageId" | "reportId">): string {
  return JSON.stringify([target.pageId, target.reportId]);
}

function WorkflowOutputsEditor({
  workflow,
  entities,
  onChange,
}: {
  workflow: Workflow;
  entities: Entity[];
  onChange: (outputs: WorkflowOutput[]) => void;
}) {
  const outputs = workflow.outputs ?? [];
  const variables = collectWorkflowScalarOutputNames(workflow.steps);
  const recordCandidates = collectWorkflowRecordOutputCandidates(workflow.steps);
  const isManual = workflow.trigger.event === "manual";

  function addOutput() {
    const available = variables.find((name) => !outputs.some((output) => output.name === name));
    if (!available || outputs.length >= 25 || !isManual) return;
    onChange([...outputs, { name: available, label: `Wynik ${outputs.length + 1}` }]);
  }

  function addRecordOutput() {
    const available = recordCandidates.find((candidate) => !outputs.some((output) => output.name === candidate.name));
    const entity = entities.find((candidate) => candidate.name === available?.entity);
    if (!available || !entity || outputs.length >= 25 || !isManual) return;
    const initialField = entity.fields.find((field) => field.name === entity.display_field) ?? entity.fields[0];
    onChange([...outputs, {
      name: available.name,
      label: `Kolekcja ${outputs.length + 1}`,
      value_type: "records",
      entity: entity.name,
      fields: initialField ? [initialField.name] : [],
    }]);
  }

  return (
    <section className="bs-workflow-outputs" aria-label={`Wyniki workflow ${workflow.name}`}>
      <h3>Wyniki workflow</h3>
      <p>Wybierz końcowe wyniki. Skalary i jawnie wybrane pola rekordów trafiają tylko do odpowiedzi ręcznego uruchomienia; nie trafiają do historii wykonań.</p>
      {!isManual && outputs.length > 0 && (
        <p className="bs-error" role="alert">Wyniki są dostępne tylko dla workflow ręcznych. Usuń je albo zmień wyzwalacz.</p>
      )}
      {outputs.map((output, index) => {
        const isRecords = output.value_type === "records";
        const candidates = isRecords ? recordCandidates : variables.map((name) => ({ name, entity: "" }));
        const valid = candidates.some((candidate) => candidate.name === output.name);
        const usedByOthers = new Set(outputs.filter((_, itemIndex) => itemIndex !== index).map((item) => item.name));
        const choices = candidates.filter((candidate) => candidate.name === output.name || !usedByOthers.has(candidate.name));
        const outputEntity = entities.find((entity) => entity.name === output.entity);
        const selectedFields = output.fields ?? [];
        const hasAvailableRecordCandidate = recordCandidates.some((candidate) =>
          candidate.name === output.name || !usedByOthers.has(candidate.name),
        );
        return (
          <div className="bs-workflow-output-row" key={index}>
            <label>
              Etykieta
              <input
                value={output.label}
                maxLength={120}
                onChange={(event) => onChange(outputs.map((item, itemIndex) =>
                  itemIndex === index ? { ...item, label: event.target.value } : item,
                ))}
              />
            </label>
            <label>
              Zmienna końcowa
              <select
                aria-label={`Zmienna wyniku ${index + 1}`}
                aria-invalid={!valid}
                value={output.name}
                onChange={(event) => {
                  const candidate = candidates.find((item) => item.name === event.target.value);
                  onChange(outputs.map((item, itemIndex) => {
                    if (itemIndex !== index || !candidate) return item;
                    if (!isRecords) return { ...item, name: candidate.name };
                    const entity = entities.find((item) => item.name === candidate.entity);
                    const initialField = entity?.fields.find((field) => field.name === entity.display_field) ?? entity?.fields[0];
                    return {
                      ...item,
                      name: candidate.name,
                      entity: candidate.entity,
                      fields: item.entity === candidate.entity ? item.fields : initialField ? [initialField.name] : [],
                    };
                  }));
                }}
              >
                {!valid && <option value={output.name} disabled>{output.name} — niedostępna zmienna końcowa</option>}
                {choices.map((candidate) => <option key={candidate.name} value={candidate.name}>{candidate.name}</option>)}
              </select>
            </label>
            <label>
              Typ wartości
              <select
                aria-label={`Typ wyniku ${index + 1}`}
                value={output.value_type ?? "text"}
                onChange={(event) => {
                  const valueType = event.target.value as WorkflowOutput["value_type"];
                  if (valueType === "records") {
                    const candidate = recordCandidates.find((item) =>
                      item.name === output.name || !usedByOthers.has(item.name),
                    );
                    const entity = entities.find((item) => item.name === candidate?.entity);
                    const initialField = entity?.fields.find((field) => field.name === entity.display_field) ?? entity?.fields[0];
                    onChange(outputs.map((item, itemIndex) => itemIndex === index
                      ? {
                          ...item,
                          name: candidate?.name ?? item.name,
                          value_type: "records",
                          entity: candidate?.entity,
                          fields: initialField ? [initialField.name] : [],
                        }
                      : item));
                  } else {
                    const available = variables.find((name) =>
                      name === output.name || !usedByOthers.has(name),
                    );
                    onChange(outputs.map((item, itemIndex) => itemIndex === index
                      ? {
                          ...item,
                          name: available ?? item.name,
                          value_type: valueType,
                          entity: undefined,
                          fields: undefined,
                        }
                      : item));
                  }
                }}
              >
                <option value="text">Tekst</option>
                <option value="number">Liczba</option>
                <option value="boolean">Tak/Nie</option>
                <option value="date">Data</option>
                <option value="datetime">Data i czas</option>
                <option value="records" disabled={!hasAvailableRecordCandidate}>Kolekcja rekordów</option>
              </select>
            </label>
            {isRecords && outputEntity && (
              <fieldset className="bs-workflow-output-fields">
                <legend>Pola udostępniane komponentom (maks. 20)</legend>
                {outputEntity.fields.map((field) => (
                  <label key={field.name}>
                    <input
                      type="checkbox"
                      checked={selectedFields.includes(field.name)}
                      disabled={!selectedFields.includes(field.name) && selectedFields.length >= 20}
                      onChange={(event) => onChange(outputs.map((item, itemIndex) => {
                        if (itemIndex !== index) return item;
                        const nextFields = event.target.checked
                          ? [...selectedFields, field.name]
                          : selectedFields.filter((name) => name !== field.name);
                        return { ...item, fields: nextFields };
                      }))}
                    />
                    {field.label || field.name} <code>{field.name}</code>
                  </label>
                ))}
                {selectedFields.length === 0 && <small role="alert">Wybierz co najmniej jedno pole.</small>}
                {!outputEntity.fields.length && <small>Encja nie ma pól do udostępnienia.</small>}
              </fieldset>
            )}
            <button type="button" className="bs-danger" aria-label={`Usuń wynik ${output.label}`} onClick={() =>
              onChange(outputs.filter((_, itemIndex) => itemIndex !== index))
            }>
              Usuń
            </button>
          </div>
        );
      })}
      {variables.length === 0 && recordCandidates.length === 0 && (
        <p className="bs-feature-note">Ustaw zmienną skalarną lub dodaj query_records poza pętlą. Wynik musi być dostępny po każdej ścieżce.</p>
      )}
      <button type="button" onClick={addOutput} disabled={!isManual || outputs.length >= 25 || variables.every((name) => outputs.some((output) => output.name === name))}>
        + Dodaj wynik
      </button>
      {recordCandidates.length > 0 && (
        <button
          type="button"
          onClick={addRecordOutput}
          disabled={!isManual || outputs.length >= 25 || recordCandidates.every((candidate) => outputs.some((output) => output.name === candidate.name))}
        >
          + Dodaj kolekcję rekordów
        </button>
      )}
    </section>
  );
}

export function WorkflowPanel({
  workflows,
  entities,
  pages = [],
  roles,
  previewId,
  previewKey,
  previewCurrent,
  projectId,
  connectionAccessKey,
  integrationCatalog: providedIntegrationCatalog,
  onChange,
}: {
  workflows: Workflow[];
  entities: Entity[];
  pages?: Page[];
  roles: Role[];
  previewId: string | null;
  previewKey: string;
  previewCurrent: boolean;
  projectId?: string | null;
  connectionAccessKey?: string;
  integrationCatalog?: IntegrationManifest[];
  onChange: (workflows: Workflow[]) => void;
}) {
  const reportTargets = scheduledReportTargets(pages);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [jobs, setJobs] = useState<WorkflowJob[]>([]);
  const [runBusy, setRunBusy] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [loadedIntegrationCatalog, setLoadedIntegrationCatalog] = useState<IntegrationManifest[]>([]);
  const [integrationCatalogError, setIntegrationCatalogError] = useState<string | null>(null);
  const [testConnections, setTestConnections] = useState<IntegrationConnection[]>([]);
  const [connectionLoadError, setConnectionLoadError] = useState<string | null>(null);
  const integrationCatalog = providedIntegrationCatalog ?? loadedIntegrationCatalog;

  useEffect(() => {
    if (providedIntegrationCatalog !== undefined) return;
    const controller = new AbortController();
    loadIntegrations(controller.signal)
      .then(setLoadedIntegrationCatalog)
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setIntegrationCatalogError(error instanceof Error ? error.message : String(error));
        }
      });
    return () => controller.abort();
  }, [providedIntegrationCatalog]);

  useEffect(() => {
    let active = true;
    setTestConnections([]);
    setConnectionLoadError(null);
    if (!projectId || !connectionAccessKey) return () => { active = false; };
    listConnections(projectId, connectionAccessKey, "test")
      .then((items) => {
        if (active) setTestConnections(items);
      })
      .catch((error: unknown) => {
        if (active) setConnectionLoadError(error instanceof Error ? error.message : "Nie udało się pobrać połączeń testowych.");
      });
    return () => { active = false; };
  }, [projectId, connectionAccessKey]);

  useEffect(() => {
    setRuns([]);
    setJobs([]);
    setRunError(null);
  }, [previewId]);

  async function refreshActivity() {
    if (!previewId || !previewCurrent || !previewKey) return;
    const headers = { "X-Studio-Preview-Key": previewKey };
    const encodedPreviewId = encodeURIComponent(previewId);
    const [runsResponse, jobsResponse] = await Promise.all([
      fetch(`/api/previews/${encodedPreviewId}/workflow-runs?limit=20`, { headers }),
      fetch(`/api/previews/${encodedPreviewId}/workflow-jobs?limit=50`, { headers }),
    ]);
    const [runResult, jobResult] = await Promise.all([
      previewJson<WorkflowRun[]>(runsResponse),
      previewJson<WorkflowJob[]>(jobsResponse),
    ]);
    setRuns(runResult);
    setJobs(jobResult);
  }

  async function loadRuns() {
    if (!previewId || !previewCurrent || !previewKey) return;
    setRunBusy(true);
    setRunError(null);
    try {
      await refreshActivity();
    } catch (error) {
      setRunError(error instanceof Error ? error.message : String(error));
    } finally {
      setRunBusy(false);
    }
  }

  async function runWorkflow(workflow: Workflow, parameters?: Record<string, unknown>) {
    if (!previewId || !previewCurrent || !previewKey) return;
    setRunBusy(true);
    setRunError(null);
    try {
      const response = await fetch(
        `/api/previews/${encodeURIComponent(previewId)}/workflows/${encodeURIComponent(workflow.id)}/run`,
        {
          method: "POST",
          headers: {
            "X-Studio-Preview-Key": previewKey,
            ...(parameters === undefined ? {} : { "Content-Type": "application/json" }),
          },
          ...(parameters === undefined ? {} : { body: JSON.stringify({ parameters }) }),
        },
      );
      const result = await previewJson<WorkflowRun>(response);
      setRuns((current) => [result, ...current.filter((run) => run.id !== result.id)].slice(0, 20));
      await refreshActivity();
    } catch (error) {
      setRunError(error instanceof Error ? error.message : String(error));
    } finally {
      setRunBusy(false);
    }
  }

  async function retryJob(jobId: number) {
    if (!previewId || !previewCurrent || !previewKey || runBusy) return;
    setRunBusy(true);
    setRunError(null);
    try {
      const response = await fetch(
        `/api/previews/${encodeURIComponent(previewId)}/workflow-jobs/${jobId}/retry`,
        { method: "POST", headers: { "X-Studio-Preview-Key": previewKey } },
      );
      await previewJson<{ job_id: number; status: string }>(response);
      await refreshActivity();
    } catch (error) {
      setRunError(error instanceof Error ? error.message : String(error));
    } finally {
      setRunBusy(false);
    }
  }

  function update(index: number, patch: Partial<Workflow>) {
    onChange(workflows.map((workflow, i) => (i === index ? { ...workflow, ...patch } : workflow)));
  }

  function addWorkflow() {
    const existing = new Set(workflows.map((workflow) => workflow.id));
    let suffix = workflows.length + 1;
    while (existing.has(`workflow_${suffix}`)) suffix += 1;
    const id = `workflow_${suffix}`;
    onChange([
      ...workflows,
      {
        id,
        name: "Nowy workflow",
        enabled: true,
        trigger: { event: "manual" },
        steps: [{ type: "set_variable", name: "result", value: true }],
      },
    ]);
  }

  return (
    <section className="bs-workflows">
      <header className="bs-workflow-header">
        <div>
          <h2>Workflow Engine</h2>
          <p>Automatyzacje są interpretowane przez backend z ograniczonej listy kroków.</p>
        </div>
        <button type="button" onClick={addWorkflow}>+ Nowy workflow</button>
      </header>
      {workflows.length === 0 ? (
        <p className="bs-empty">Nie ma jeszcze workflow. Dodaj pierwszy, aby zdefiniować wyzwalacz i kroki.</p>
      ) : workflows.map((workflow, index) => (
        <article className="bs-workflow-card" key={`${workflow.id}-${index}`}>
          <div className="bs-workflow-title">
            <label>
              Nazwa
              <input
                value={workflow.name}
                maxLength={120}
                onChange={(event) => update(index, { name: event.target.value })}
              />
            </label>
            <label className="bs-workflow-enabled">
              <input
                type="checkbox"
                checked={workflow.enabled !== false}
                onChange={(event) => update(index, { enabled: event.target.checked })}
              />
              Aktywny
            </label>
            <button
              type="button"
              className="bs-danger"
              aria-label={`Usuń workflow ${workflow.name}`}
              onClick={() => onChange(workflows.filter((_, i) => i !== index))}
            >
              Usuń
            </button>
          </div>

          <div className="bs-workflow-grid">
            <label>
              Wyzwalacz
              <select
                aria-label="Wyzwalacz"
                value={workflow.trigger.event}
                onChange={(event) => {
                  const nextEvent = event.target.value as WorkflowTrigger["event"];
                  const trigger: WorkflowTrigger = {
                    event: nextEvent,
                    ...(nextEvent.startsWith("record.")
                      ? { entity: workflow.trigger.entity ?? entities[0]?.name ?? "" }
                      : {}),
                    ...(nextEvent === "scheduled"
                      ? { interval_seconds: workflow.trigger.interval_seconds ?? 3600 }
                      : {}),
                    ...(nextEvent === "webhook"
                      ? { webhook_id: workflow.trigger.webhook_id ?? workflow.id }
                      : {}),
                    ...(nextEvent === "manual" || nextEvent === "webhook"
                      ? { parameters: workflow.trigger.parameters ?? [] }
                      : {}),
                    ...(nextEvent === "report.completed" && reportTargets[0]
                      ? { page_id: reportTargets[0].pageId, report_id: reportTargets[0].reportId }
                      : {}),
                  };
                  update(index, {
                    trigger,
                    run_as_role: nextEvent === "report.completed"
                      ? undefined
                      : nextEvent === "scheduled"
                      ? workflow.run_as_role ?? "admin"
                      : nextEvent === "webhook"
                        ? workflow.run_as_role ?? roles.find((role) => !role.admin)?.name ?? ""
                        : null,
                    ...(nextEvent === "report.completed"
                      ? { condition: undefined, outputs: undefined }
                      : {}),
                  });
                }}
              >
                <option value="manual">Ręczne uruchomienie (administrator)</option>
                <option value="scheduled">Harmonogram cykliczny</option>
                <option value="webhook">Webhook przychodzący</option>
                <option value="record.created">Po utworzeniu rekordu</option>
                <option value="record.updated">Po zmianie rekordu</option>
                <option value="record.deleted">Po usunięciu rekordu</option>
                <option value="report.completed">Po zakończeniu harmonogramu raportu</option>
              </select>
            </label>
            {workflow.trigger.event === "manual" && (
              <ManualParameterEditor
                parameters={workflow.trigger.parameters ?? []}
                mode="manual"
                onChange={(parameters) => update(index, {
                  trigger: { ...workflow.trigger, parameters },
                })}
              />
            )}
            {workflow.trigger.event === "webhook" && (
              <>
                <label>
                  ID webhooka
                  <input
                    value={workflow.trigger.webhook_id ?? ""}
                    pattern="[a-z][a-z0-9_]{0,62}"
                    maxLength={63}
                    onChange={(event) => update(index, {
                      trigger: { ...workflow.trigger, webhook_id: event.target.value },
                    })}
                  />
                </label>
                <ManualParameterEditor
                  parameters={workflow.trigger.parameters ?? []}
                  mode="webhook"
                  onChange={(parameters) => update(index, {
                    trigger: { ...workflow.trigger, parameters },
                  })}
                />
                <label>
                  Uruchom jako rola
                  <select
                    value={workflow.run_as_role ?? ""}
                    onChange={(event) => update(index, { run_as_role: event.target.value })}
                  >
                    <option value="" disabled>Wybierz rolę</option>
                    {roles.map((role) => <option key={role.name} value={role.name}>{role.label}</option>)}
                  </select>
                </label>
                <p>Klucz HMAC konfiguruje administrator serwera. Nie zapisuj sekretu w Blueprincie.</p>
              </>
            )}
            {workflow.trigger.event.startsWith("record.") && (
              <label>
                Encja zdarzenia
                <select
                  value={workflow.trigger.entity ?? ""}
                  onChange={(event) =>
                    update(index, { trigger: { ...workflow.trigger, entity: event.target.value } })
                  }
                >
                  <option value="" disabled>Wybierz encję</option>
                  {entities.map((entity) => <option key={entity.name} value={entity.name}>{entity.label}</option>)}
                </select>
              </label>
            )}
            {workflow.trigger.event === "report.completed" && (
              <>
                <label>
                  Raport źródłowy
                  <select
                    aria-label="Raport źródłowy wyzwalacza"
                    value={reportTargets.some((target) => target.pageId === workflow.trigger.page_id
                      && target.reportId === workflow.trigger.report_id)
                      ? scheduledReportValue({ pageId: workflow.trigger.page_id!, reportId: workflow.trigger.report_id! })
                      : ""}
                    disabled={reportTargets.length === 0}
                    onChange={(event) => {
                      const target = reportTargets.find((item) => scheduledReportValue(item) === event.target.value);
                      if (target) {
                        update(index, {
                          trigger: { ...workflow.trigger, page_id: target.pageId, report_id: target.reportId },
                        });
                      }
                    }}
                  >
                    <option value="">Wybierz raport</option>
                    {reportTargets.map((target) => (
                      <option key={scheduledReportValue(target)} value={scheduledReportValue(target)}>
                        {target.pageTitle} · {target.reportTitle} ({target.reportId})
                      </option>
                    ))}
                  </select>
                </label>
                {reportTargets.length === 0 ? (
                  <p className="bs-error" role="alert">Dodaj komponent Raport do strony projektu, aby użyć tego wyzwalacza.</p>
                ) : !reportTargets.some((target) => target.pageId === workflow.trigger.page_id
                  && target.reportId === workflow.trigger.report_id) ? (
                  <p className="bs-error" role="alert">Wybierz istniejący raport źródłowy dla tego wyzwalacza.</p>
                ) : null}
              </>
            )}
            {workflow.trigger.event === "scheduled" && (
              <>
                <label>
                  Typ harmonogramu
                  <select
                    aria-label="Typ harmonogramu"
                    value={workflow.trigger.daily_time ? "daily" : "interval"}
                    onChange={(event) => update(index, {
                      trigger: event.target.value === "daily"
                        ? {
                            ...workflow.trigger,
                            interval_seconds: null,
                            daily_time: workflow.trigger.daily_time ?? "09:00",
                            timezone: workflow.trigger.timezone ?? "Europe/Warsaw",
                          }
                        : {
                            ...workflow.trigger,
                            interval_seconds: workflow.trigger.interval_seconds ?? 3600,
                            daily_time: null,
                            timezone: null,
                          },
                    })}
                  >
                    <option value="interval">Co określony interwał</option>
                    <option value="daily">Codziennie o wybranej godzinie</option>
                  </select>
                </label>
                {workflow.trigger.daily_time ? (
                  <>
                    <label>
                      Godzina lokalna
                      <input
                        type="time"
                        aria-label="Godzina lokalna harmonogramu"
                        value={workflow.trigger.daily_time}
                        onChange={(event) => update(index, {
                          trigger: { ...workflow.trigger, daily_time: event.target.value },
                        })}
                      />
                    </label>
                    <label>
                      Strefa czasowa IANA
                      <input
                        type="text"
                        aria-label="Strefa czasowa harmonogramu"
                        placeholder="Europe/Warsaw"
                        value={workflow.trigger.timezone ?? "Europe/Warsaw"}
                        onChange={(event) => update(index, {
                          trigger: { ...workflow.trigger, timezone: event.target.value },
                        })}
                      />
                    </label>
                    <p className="bs-workflow-help">
                      Zmiana czasu: pominięta nieistniejąca godzina; przy powtórzonej godzinie uruchomienie nastąpi raz, przy pierwszym wystąpieniu.
                    </p>
                  </>
                ) : (
                  <label>
                    Interwał (sekundy, min. 60)
                    <input
                      type="number"
                      min={60}
                      max={86400}
                      value={workflow.trigger.interval_seconds ?? 3600}
                      onChange={(event) => update(index, {
                        trigger: { ...workflow.trigger, interval_seconds: Number(event.target.value) },
                      })}
                    />
                  </label>
                )}
                <label>
                  Uruchom jako rola
                  <select
                    value={workflow.run_as_role ?? ""}
                    onChange={(event) => update(index, { run_as_role: event.target.value })}
                  >
                    <option value="" disabled>Wybierz rolę</option>
                    {roles.map((role) => <option key={role.name} value={role.name}>{role.label}</option>)}
                  </select>
                </label>
              </>
            )}
          </div>

          <ConditionEditor
            label="Warunek uruchomienia (opcjonalny)"
            value={workflow.condition ?? null}
            entityName={workflow.trigger.entity ?? ""}
            triggerEvent={workflow.trigger.event}
            entities={entities}
            references={workflowTriggerReferences(workflow.trigger, entities)}
            onChange={(condition) => update(index, { condition })}
          />

          <WorkflowStepList
            steps={workflow.steps}
            entities={entities}
            integrationCatalog={integrationCatalog}
            projectId={projectId ?? null}
            connectionAccessKey={connectionAccessKey ?? ""}
            testConnections={testConnections}
            connectionLoadError={connectionLoadError}
            triggerEntity={workflow.trigger.entity ?? ""}
            triggerEvent={workflow.trigger.event}
            triggerParameters={workflow.trigger.parameters ?? []}
            triggerLabel={workflowTriggerLabel(workflow.trigger, entities)}
            onChange={(steps) => update(index, { steps })}
          />
          {integrationCatalogError && <p className="bs-error" role="status">Katalog integracji: {integrationCatalogError}</p>}
          <WorkflowOutputsEditor
            workflow={workflow}
            entities={entities}
            onChange={(outputs) => update(index, { outputs })}
          />
          {workflow.trigger.event === "manual" && (
            <section className="bs-workflow-test" aria-label={`Test workflow ${workflow.name}`}>
              <WorkflowTestRunner
                key={`${workflow.id}:${(workflow.trigger.parameters ?? []).map((item) => `${item.name}:${item.type}:${item.required}`).join("|")}`}
                parameters={workflow.trigger.parameters ?? []}
                busy={runBusy}
                disabled={!previewId || !previewCurrent || !workflow.enabled || runBusy}
                hint={!previewId
                  ? "Uruchom Live Preview, aby testować workflow na izolowanych danych."
                  : !previewCurrent
                    ? "Blueprint zmienił się od ostatniego Preview. Odśwież Preview przed testem."
                    : !workflow.enabled
                      ? "Aktywuj workflow, aby móc go przetestować."
                      : null}
                onRun={(parameters) => runWorkflow(workflow, parameters)}
              />
              {runs.filter((run) => run.workflow_id === workflow.id).length > 0 && (
                <WorkflowRunHistory runs={runs.filter((run) => run.workflow_id === workflow.id)} />
              )}
            </section>
          )}
          <p className="bs-workflow-help">
            Referencje do pól wyzwalacza i zmiennych z wcześniejszych kroków wybierzesz z listy. Własne ścieżki danych są dostępne w ustawieniach zaawansowanych.
            Dostępne formularze obejmują zmienne, operacje na danych,
            IF/ELSE, pętle i obsługę błędów. Integracja wymaga skonfigurowanego providera.
          </p>
        </article>
      ))}
      {previewId && (
        <div className="bs-workflow-history-actions">
          <button type="button" disabled={!previewCurrent || runBusy} onClick={() => void loadRuns()}>
            {runBusy ? "Pobieranie…" : "Odśwież historię wykonań"}
          </button>
          <span>{previewCurrent ? "Historia pochodzi z bieżącej, odizolowanej instancji Preview." : "Odśwież Preview, aby odczytać historię dla aktualnego Blueprintu."}</span>
        </div>
      )}
      {previewId && (
        <section className="bs-workflow-job-monitor" aria-label="Kolejka zadań workflow">
          <div className="bs-workflow-job-monitor-heading">
            <h3>Trwałe zadania ({jobs.length})</h3>
            <span>Ostatnie zadania kolejki z bieżącego Live Preview.</span>
          </div>
          {!previewCurrent ? (
            <p>Odśwież Preview, aby zobaczyć zadania dla aktualnego Blueprintu.</p>
          ) : jobs.length === 0 ? (
            <p>Brak zadań w kolejce.</p>
          ) : (
            <ol>
              {jobs.map((job) => {
                const createdLabel = formatWorkflowRunDate(job.created_at);
                const availableLabel = job.available_at ? formatWorkflowRunDate(job.available_at) : null;
                const heartbeatLabel = job.heartbeat_at ? formatWorkflowRunDate(job.heartbeat_at) : null;
                return (
                  <li key={job.id} data-status={job.status}>
                    <div className="bs-workflow-job-heading">
                      <strong data-status={job.status}>{workflowJobStatusLabel(job.status)}</strong>
                      <span>#{job.id}</span>
                      {createdLabel && <time dateTime={job.created_at}>{createdLabel}</time>}
                    </div>
                    <div className="bs-workflow-job-metadata">
                      <span>{job.workflow_ids.join(", ")}</span>
                      <span>{workflowRunEventLabel(job.event)}</span>
                      {job.entity && <span>Encja: {job.entity}</span>}
                      <span>Próba {job.attempts}/{job.max_attempts}</span>
                      {availableLabel && <span>Następna próba: {availableLabel}</span>}
                      {heartbeatLabel && <span>Heartbeat: {heartbeatLabel}</span>}
                    </div>
                    {job.last_error && <p className="bs-workflow-job-error">{job.last_error.slice(0, 500)}</p>}
                    {job.status === "failed" && (
                      <button
                        type="button"
                        disabled={!previewCurrent || runBusy}
                        onClick={() => void retryJob(job.id)}
                        aria-label={`Ponów nieudane zadanie ${job.id}`}
                      >
                        {runBusy ? "Ponawianie…" : "Ponów zadanie"}
                      </button>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      )}
      {runError && <p className="bs-error" role="alert">{runError}</p>}
    </section>
  );
}

type WorkflowRunStep = { type?: string; name?: string; entity?: string; status?: string };
type WorkflowRun = {
  id: number;
  workflow_id: string;
  status: string;
  event?: string;
  started_at?: string;
  finished_at?: string;
  entity?: string | null;
  steps?: WorkflowRunStep[];
  detail?: { steps?: WorkflowRunStep[]; error?: string | null };
  error?: string | null;
};

type WorkflowJob = {
  id: number;
  workflow_ids: string[];
  event: string;
  entity?: string | null;
  status: string;
  attempts: number;
  max_attempts: number;
  available_at?: string;
  heartbeat_at?: string | null;
  created_at: string;
  last_error?: string | null;
};

function workflowJobStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    pending: "Oczekuje",
    running: "W trakcie",
    completed: "Zakończono",
    failed: "Niepowodzenie",
  };
  return labels[status] ?? `Status: ${status}`;
}

async function previewJson<T>(response: Response): Promise<T> {
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new Error("Live Preview zwrócił nieczytelną odpowiedź.");
  }
  if (!response.ok) {
    const message = typeof payload === "object" && payload !== null && "detail" in payload && typeof payload.detail === "string"
      ? payload.detail
      : `Żądanie Live Preview nie powiodło się (${response.status}).`;
    throw new Error(message);
  }
  return payload as T;
}

export function WorkflowRunHistory({ runs }: { runs: WorkflowRun[] }) {
  return (
    <details className="bs-workflow-run-history">
      <summary>Historia ({runs.length})</summary>
      <ol>
        {runs.map((run) => {
          const steps = run.steps ?? run.detail?.steps ?? [];
          const error = run.error ?? run.detail?.error;
          const duration = workflowRunDuration(run.started_at, run.finished_at);
          const startedLabel = run.started_at ? formatWorkflowRunDate(run.started_at) : null;
          return (
            <li key={run.id}>
              <div className="bs-workflow-run-heading">
                <strong className="bs-workflow-run-status" data-status={run.status}>{workflowRunStatusLabel(run.status)}</strong>
                {run.started_at && startedLabel && <time dateTime={run.started_at}>{startedLabel}</time>}
              </div>
              <div className="bs-workflow-run-metadata">
                {run.event && <span>{workflowRunEventLabel(run.event)}</span>}
                {run.entity && <span>Encja: {run.entity}</span>}
                {duration && <span>Czas: {duration}</span>}
                <span>{steps.length} kroków</span>
              </div>
              {error && <span className="bs-error">{error.slice(0, 500)}</span>}
              {steps.length > 0 && (
                <ul>{steps.map((step, index) => (
                  <li key={`${run.id}-${index}`} data-status={step.status ?? "success"}>
                    {step.status === "failed" && <span className="bs-workflow-step-failed-marker">Krok, który zawiódł: </span>}
                    {workflowStepLabel(step.type)}
                    {step.entity && ` · ${step.entity}`}
                    {step.name && ` · ${step.name}`}
                    {`: ${workflowStepStatusLabel(step.status)}`}
                  </li>
                ))}</ul>
              )}
            </li>
          );
        })}
      </ol>
    </details>
  );
}

function JsonEditor<T extends object | null>({
  label,
  value,
  placeholder,
  nullable = false,
  onChange,
}: {
  label: string;
  value: T;
  placeholder?: string;
  nullable?: boolean;
  onChange: (value: T) => void;
}) {
  const text = value === null ? "" : JSON.stringify(value, null, 2);
  const [draft, setDraft] = useState(text);
  const [invalid, setInvalid] = useState(false);

  useEffect(() => {
    setDraft(text);
    setInvalid(false);
  }, [text]);

  return (
    <label className="bs-workflow-json">
      {label}
      <textarea
        value={draft}
        placeholder={placeholder ?? "Wpisz poprawny JSON"}
        spellCheck={false}
        onChange={(event) => {
          const draftText = event.target.value;
          setDraft(draftText);
          const next = draftText.trim();
          if (!next) {
            setInvalid(false);
            if (nullable) onChange(null as T);
            return;
          }
          try {
            const parsed: unknown = JSON.parse(next);
            if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
              throw new TypeError("Wartość musi być obiektem JSON.");
            }
            onChange(parsed as T);
            setInvalid(false);
          } catch {
            setInvalid(true);
          }
        }}
      />
      {invalid && <span className="bs-error" role="alert">Niepoprawny JSON — popraw składnię, aby zapisać tę zmianę.</span>}
    </label>
  );
}

type StepType = WorkflowStep["type"];

function makeStep(type: StepType, entities: Entity[]): WorkflowStep {
  const first = entities[0];
  const firstField = first?.fields[0];
  switch (type) {
    case "set_variable": return { type, name: "result", value: "" };
    case "create_record": return { type, entity: first?.name ?? "", values: firstField ? { [firstField.name]: "" } : {} };
    case "update_record": return { type, entity: first?.name ?? "", record_id: { ref: "trigger.record.id" }, values: firstField ? { [firstField.name]: "" } : {} };
    case "delete_record": return { type, entity: first?.name ?? "", record_id: { ref: "trigger.record.id" } };
    case "query_records": return { type, entity: first?.name ?? "", variable: "records", limit: 100 };
    case "branch": return { type, condition: { ref: "trigger.event", operator: "is_set" }, then_steps: [], else_steps: [] };
    case "for_each": return { type, items: { ref: "variables.records" }, item_variable: "item", steps: [{ type: "set_variable", name: "result", value: true }] };
    case "try_catch": return { type, try_steps: [{ type: "set_variable", name: "result", value: true }], catch_steps: [{ type: "set_variable", name: "error_handled", value: true }] };
    case "integration_call": return { type, integration: "", payload: {}, result_variable: "result" };
  }
}

function isReference(value: unknown): value is { ref: string } {
  return typeof value === "object" && value !== null && "ref" in value && typeof (value as { ref: unknown }).ref === "string";
}

function workflowReferenceLabel(reference: string): string {
  if (reference === "trigger.event") return "Wyzwalacz: typ zdarzenia";
  if (reference === "trigger.entity") return "Wyzwalacz: encja";
  if (reference === "trigger.record.id") return "Wyzwalacz: identyfikator rekordu";
  if (reference.startsWith("trigger.params.")) return `Parametr workflow: ${reference.slice("trigger.params.".length)}`;
  if (reference.startsWith("trigger.record.")) {
    return `Wyzwalacz: pole rekordu „${reference.slice("trigger.record.".length)}”`;
  }
  if (reference.startsWith("variables.")) {
    return `Zmienna workflow: ${reference.slice("variables.".length)}`;
  }
  return reference;
}

function ManualParameterEditor({
  parameters,
  mode,
  onChange,
}: {
  parameters: WorkflowParameter[];
  mode: "manual" | "webhook";
  onChange: (parameters: WorkflowParameter[]) => void;
}) {
  function updateParameter(index: number, patch: Partial<WorkflowParameter>) {
    onChange(parameters.map((parameter, parameterIndex) =>
      parameterIndex === index ? { ...parameter, ...patch } : parameter,
    ));
  }

  function addParameter() {
    let suffix = parameters.length + 1;
    let name = `input_${suffix}`;
    while (parameters.some((parameter) => parameter.name === name)) {
      suffix += 1;
      name = `input_${suffix}`;
    }
    onChange([...parameters, { name, label: `Parametr ${suffix}`, type: "text", required: true }]);
  }

  return (
    <fieldset className="bs-workflow-parameters">
      <legend>{mode === "webhook" ? "Pola wejściowe webhooka" : "Parametry uruchomienia"}</legend>
      <p>{mode === "webhook"
        ? "Dozwolone pola JSON będą dostępne w krokach jako parametry workflow."
        : "Runtime poprosi o te wartości. W krokach workflow będą dostępne na liście referencji."}</p>
      {parameters.map((parameter, index) => (
        <div className="bs-workflow-parameter" key={`${parameter.name}-${index}`}>
          <label>Nazwa techniczna
            <input
              value={parameter.name}
              pattern="[a-z][a-z0-9_]{0,62}"
              maxLength={63}
              onChange={(event) => updateParameter(index, { name: event.target.value })}
            />
          </label>
          <label>Etykieta
            <input
              value={parameter.label}
              maxLength={120}
              onChange={(event) => updateParameter(index, { label: event.target.value })}
            />
          </label>
          <label>Typ
            <select
              value={parameter.type}
              onChange={(event) => updateParameter(index, { type: event.target.value as WorkflowParameter["type"] })}
            >
              <option value="text">Tekst</option>
              <option value="number">Liczba</option>
              <option value="boolean">Tak/Nie</option>
              <option value="date">Data</option>
            </select>
          </label>
          <label className="bs-workflow-parameter-required">
            <input
              type="checkbox"
              checked={parameter.required !== false}
              onChange={(event) => updateParameter(index, { required: event.target.checked })}
            />
            Wymagany
          </label>
          <button type="button" aria-label={`Usuń parametr ${parameter.label}`} onClick={() => onChange(parameters.filter((_, itemIndex) => itemIndex !== index))}>
            Usuń
          </button>
        </div>
      ))}
      <button type="button" disabled={parameters.length >= 25} onClick={addParameter}>+ Dodaj parametr</button>
      {parameters.length >= 25 && <small>Workflow może przyjmować maksymalnie 25 parametrów.</small>}
    </fieldset>
  );
}

function WorkflowValueEditor({
  label,
  value,
  field,
  allowReference = false,
  references = [],
  onChange,
}: {
  label: string;
  value: WorkflowValue | undefined;
  field?: EntityField;
  allowReference?: boolean;
  references?: string[];
  onChange: (value: WorkflowValue | undefined) => void;
}) {
  const reference = isReference(value);
  const [kind, setKind] = useState<"text" | "number" | "boolean" | "reference">(() => {
    if (reference) return "reference";
    if (field?.type === "integer" || field?.type === "decimal" || field?.type === "relation") return "number";
    if (field?.type === "boolean" || typeof value === "boolean") return "boolean";
    if (typeof value === "number") return "number";
    return "text";
  });
  const activeKind = field
    ? kind === "reference" ? "reference"
      : field.type === "integer" || field.type === "decimal" || field.type === "relation" ? "number"
        : field.type === "boolean" ? "boolean" : "text"
    : kind;

  return (
    <div className="bs-workflow-value">
      <label>
        {label}
        {(!field || allowReference) && (
          <select aria-label={`${label} — typ wartości`} value={kind} onChange={(event) => {
            const next = event.target.value as typeof kind;
            setKind(next);
            if (next !== "reference") onChange(next === "boolean" ? false : next === "number" ? 0 : "");
          }}>
            {!field && <>
              <option value="text">Tekst</option>
              <option value="number">Liczba</option>
              <option value="boolean">Tak/Nie</option>
            </>}
            {field && <option value={field.type === "boolean" ? "boolean"
              : field.type === "integer" || field.type === "decimal" || field.type === "relation" ? "number" : "text"}>
              {field.type === "boolean" ? "Tak/Nie"
                : field.type === "integer" || field.type === "decimal" || field.type === "relation" ? "Liczba" : "Tekst"}
            </option>}
            <option value="reference">Referencja danych</option>
          </select>
        )}
        {activeKind === "reference" ? (
          <div className="bs-workflow-reference-picker">
            <select
              aria-label={`${label} — wybierz referencję`}
              value={reference ? value.ref : ""}
              onChange={(event) => onChange(event.target.value ? { ref: event.target.value } : undefined)}
            >
              <option value="" disabled>— wybierz źródło danych —</option>
              {references.map((item) => <option key={item} value={item}>{workflowReferenceLabel(item)}</option>)}
              {reference && !references.includes(value.ref) && <option value={value.ref}>{workflowReferenceLabel(value.ref)} · własna ścieżka</option>}
            </select>
            {reference && !references.includes(value.ref) && <small role="status">Ta ścieżka nie jest wykryta w bieżącym przepływie.</small>}
            <details className="bs-workflow-reference-advanced">
              <summary>Własna ścieżka danych</summary>
              <input
                aria-label={`${label} — własna referencja`}
                value={reference ? value.ref : ""}
                placeholder="variables.result.field"
                onChange={(event) => onChange(event.target.value ? { ref: event.target.value } : undefined)}
              />
            </details>
          </div>
        ) : field?.type === "enum" ? (
          <select aria-label={label} value={typeof value === "string" ? value : ""} onChange={(event) => onChange(event.target.value)}>
            <option value="">Wybierz wartość</option>
            {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
        ) : activeKind === "boolean" ? (
          <select aria-label={label} value={typeof value === "boolean" ? String(value) : ""} onChange={(event) => onChange(event.target.value === "true")}>
            <option value="" disabled>Wybierz wartość</option>
            <option value="true">Tak</option>
            <option value="false">Nie</option>
          </select>
        ) : field?.type === "long_text" ? (
          <textarea aria-label={label} value={typeof value === "string" ? value : ""} onChange={(event) => onChange(event.target.value)} />
        ) : (
          <input
            aria-label={label}
            type={activeKind === "number" ? "number" : field?.type === "date" ? "date" : field?.type === "datetime" ? "datetime-local" : "text"}
            value={typeof value === "string" || typeof value === "number" ? String(value) : ""}
            onChange={(event) => {
              const next = event.target.value;
              onChange(activeKind === "number" ? (next === "" ? undefined : Number(next)) : next);
            }}
          />
        )}
      </label>
      {field && (
        <label className="bs-workflow-reference-toggle">
          <input
            type="checkbox"
            checked={activeKind === "reference"}
            onChange={(event) => {
              if (event.target.checked) {
                setKind("reference");
                return;
              }
              const nextKind = field.type === "integer" || field.type === "decimal" || field.type === "relation"
                ? "number"
                : field.type === "boolean" ? "boolean" : "text";
              setKind(nextKind);
              onChange(field.type === "boolean" ? false : nextKind === "number" ? 0 : "");
            }}
          />
          Wartość z danych
        </label>
      )}
    </div>
  );
}

const workflowQueryOperatorLabels: Record<WorkflowQueryFilter["operator"], string> = {
  equals: "Równa się",
  contains: "Zawiera",
  gt: "Większe niż",
  gte: "Większe lub równe",
  lt: "Mniejsze niż",
  lte: "Mniejsze lub równe",
};

function workflowQueryOperators(field: EntityField | undefined): WorkflowQueryFilter["operator"][] {
  if (!field || field.type === "tags") return [];
  const operators: WorkflowQueryFilter["operator"][] = ["equals"];
  if (["text", "long_text", "email", "phone", "enum"].includes(field.type)) {
    operators.push("contains");
  }
  if (["integer", "decimal", "date", "datetime"].includes(field.type)) {
    operators.push("gt", "gte", "lt", "lte");
  }
  return operators;
}

function WorkflowQueryFiltersEditor({
  entity,
  filters,
  references,
  onChange,
}: {
  entity: Entity | undefined;
  filters: WorkflowQueryFilter[];
  references: string[];
  onChange: (filters: WorkflowQueryFilter[]) => void;
}) {
  const fields = (entity?.fields ?? []).filter((field) => field.type !== "tags");
  const updateFilter = (index: number, filter: WorkflowQueryFilter) => {
    onChange(filters.map((current, itemIndex) => itemIndex === index ? filter : current));
  };

  return (
    <fieldset className="bs-workflow-query-filters">
      <legend>Filtry rekordów</legend>
      {filters.map((filter, index) => {
        const field = fields.find((item) => item.name === filter.field);
        const operators = workflowQueryOperators(field);
        return (
          <div className="bs-workflow-grid" key={`${index}-${filter.field}`}>
            <label>
              Pole filtra {index + 1}
              <select
                aria-label={`Pole filtra ${index + 1}`}
                value={filter.field}
                onChange={(event) => updateFilter(index, {
                  field: event.target.value,
                  operator: "equals",
                  value: "",
                })}
              >
                {fields.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
              </select>
            </label>
            <label>
              Warunek filtra {index + 1}
              <select
                aria-label={`Warunek filtra ${index + 1}`}
                value={operators.includes(filter.operator) ? filter.operator : "equals"}
                onChange={(event) => updateFilter(index, {
                  ...filter,
                  operator: event.target.value as WorkflowQueryFilter["operator"],
                })}
              >
                {operators.map((operator) => (
                  <option key={operator} value={operator}>{workflowQueryOperatorLabels[operator]}</option>
                ))}
              </select>
            </label>
            <WorkflowValueEditor
              key={`${index}-${filter.field}-value`}
              label={`Wartość filtra ${index + 1}`}
              value={filter.value}
              field={field}
              references={references}
              onChange={(value) => updateFilter(index, { ...filter, value: value ?? "" })}
            />
            <button
              type="button"
              aria-label={`Usuń filtr ${index + 1}`}
              onClick={() => onChange(filters.filter((_, itemIndex) => itemIndex !== index))}
            >
              Usuń filtr
            </button>
          </div>
        );
      })}
      <button
        type="button"
        disabled={!fields.length || filters.length >= 12}
        onClick={() => {
          const first = fields[0];
          if (!first) return;
          onChange([...filters, { field: first.name, operator: "equals", value: "" }]);
        }}
      >
        + Dodaj filtr
      </button>
      <small>
        Maksymalnie 12 filtrów. Wyniki są ograniczone limitem rekordów; jeśli filtr dopasuje więcej,
        workflow zakończy się błędem zamiast działać na części wyników.
      </small>
    </fieldset>
  );
}

function ConditionEditor({
  label,
  value,
  entityName,
  triggerEvent,
  entities,
  references,
  required = false,
  onChange,
}: {
  label: string;
  value: WorkflowCondition | null;
  entityName: string;
  triggerEvent: WorkflowTrigger["event"];
  entities: Entity[];
  references?: string[];
  required?: boolean;
  onChange: (value: WorkflowCondition | null) => void;
}) {
  const refs = references ?? workflowTriggerReferences({ event: triggerEvent, entity: entityName || null }, entities);
  return (
    <section className="bs-workflow-condition">
      <h4>{label}</h4>
      {!value ? (
        <button type="button" onClick={() => onChange({ ref: refs[0]!, operator: "is_set" })}>+ Dodaj warunek</button>
      ) : (
        <>
          <div className="bs-workflow-condition-grid">
            <label>
              Pole / referencja
              <select aria-label={`${label} — pole lub referencja`} value={value.ref} onChange={(event) => onChange({ ...value, ref: event.target.value })}>
                {refs.map((ref) => <option key={ref} value={ref}>{workflowReferenceLabel(ref)}</option>)}
                {!refs.includes(value.ref) && <option value={value.ref}>{workflowReferenceLabel(value.ref)} · własna ścieżka</option>}
              </select>
              {!refs.includes(value.ref) && (
                <details className="bs-workflow-reference-advanced">
                  <summary>Własna ścieżka danych</summary>
                  <input aria-label={`${label} — własna ścieżka referencji`} value={value.ref} onChange={(event) => onChange({ ...value, ref: event.target.value })} />
                </details>
              )}
            </label>
            <label>
              Porównanie
              <select value={value.operator} onChange={(event) => onChange({ ...value, operator: event.target.value as WorkflowCondition["operator"] })}>
                <option value="is_set">Ma wartość</option>
                <option value="eq">Równa się</option>
                <option value="ne">Różni się</option>
                <option value="contains">Zawiera</option>
                <option value="gt">Większe niż</option>
                <option value="gte">Większe lub równe</option>
                <option value="lt">Mniejsze niż</option>
                <option value="lte">Mniejsze lub równe</option>
              </select>
            </label>
            {value.operator !== "is_set" && (
              <WorkflowValueEditor
                label="Wartość porównania"
                value={value.value}
                references={refs}
                onChange={(next) => onChange({ ...value, value: next })}
              />
            )}
          </div>
          {!required && <button type="button" className="bs-danger" onClick={() => onChange(null)}>Usuń warunek</button>}
        </>
      )}
    </section>
  );
}

function WorkflowStepList({
  steps,
  entities,
  integrationCatalog,
  projectId,
  connectionAccessKey,
  testConnections,
  connectionLoadError,
  triggerEntity,
  triggerEvent,
  triggerParameters = [],
  triggerLabel,
  inheritedVariables = [],
  onChange,
  depth = 0,
  minSteps = 0,
  expandedOverride,
}: {
  steps: WorkflowStep[];
  entities: Entity[];
  integrationCatalog: IntegrationManifest[];
  projectId?: string | null;
  connectionAccessKey?: string;
  testConnections: IntegrationConnection[];
  connectionLoadError: string | null;
  triggerEntity: string;
  triggerEvent: WorkflowTrigger["event"];
  triggerParameters?: WorkflowParameter[];
  triggerLabel?: string;
  inheritedVariables?: string[];
  onChange: (steps: WorkflowStep[]) => void;
  depth?: number;
  minSteps?: number;
  expandedOverride?: boolean;
}) {
  const [newType, setNewType] = useState<StepType>(entities.length ? "create_record" : "set_variable");
  const [allExpanded, setAllExpanded] = useState(expandedOverride ?? true);
  useEffect(() => {
    if (expandedOverride !== undefined) setAllExpanded(expandedOverride);
  }, [expandedOverride]);
  function updateStep(index: number, step: WorkflowStep) {
    const updated = [...steps];
    updated[index] = step;
    onChange(updated);
  }
  function moveStep(index: number, offset: -1 | 1) {
    const target = index + offset;
    if (target < 0 || target >= steps.length) return;
    const updated = [...steps];
    [updated[index], updated[target]] = [updated[target]!, updated[index]!];
    onChange(updated);
  }
  return (
    <section className="bs-workflow-step-list" aria-label={depth === 0 ? "Projektant przepływu workflow" : "Kroki wewnętrzne workflow"}>
      <div className="bs-workflow-steps-header">
        <div>
          <h3>{depth === 0 ? "Przepływ automatyzacji" : "Kroki podrzędne"}</h3>
          <p>{depth === 0 ? "Połączony przepływ zachowuje kolejność wykonywania Runtime." : "Kroki wykonują się kolejno w tej sekcji."}</p>
        </div>
        <div>
          <label className="bs-workflow-add-step">
            Dodaj krok
            <select aria-label="Typ nowego kroku" value={newType} onChange={(event) => setNewType(event.target.value as StepType)}>
              <option value="set_variable">Ustaw zmienną</option>
              {entities.length > 0 && <>
                <option value="create_record">Utwórz rekord</option>
                <option value="update_record">Zmień rekord</option>
                <option value="delete_record">Usuń rekord</option>
                <option value="query_records">Odczytaj rekordy</option>
              </>}
              <option value="branch">Warunek IF / ELSE</option>
              <option value="for_each">Dla każdego (zaawansowane)</option>
              <option value="try_catch">Obsługa błędu (zaawansowane)</option>
              <option value="integration_call" disabled={!integrationCatalog.some((item) => item.actions.length > 0)}>Integracja</option>
            </select>
          </label>
          <button
            type="button"
            className="bs-workflow-collapse-toggle"
            aria-label={`${allExpanded ? "Zwiń" : "Rozwiń"} konfigurację wszystkich kroków`}
            disabled={steps.length === 0}
            onClick={() => setAllExpanded((expanded) => !expanded)}
          >
            {allExpanded ? "Zwiń wszystkie" : "Rozwiń wszystkie"}
          </button>
          <button type="button" disabled={depth >= 8 || steps.length >= 50 || (newType !== "set_variable" && newType !== "branch" && entities.length === 0)} onClick={() => onChange([...steps, makeStep(newType, entities)])}>+ Dodaj</button>
        </div>
      </div>
      {depth === 0 && (
        <div className="bs-workflow-terminal bs-workflow-terminal-start" aria-label={`Początek workflow: ${triggerLabel ?? "wyzwalacz"}`}>
          <span aria-hidden="true">▶</span>
          <div><small>START · WYZWALACZ</small><strong>{triggerLabel ?? "Wyzwalacz workflow"}</strong></div>
        </div>
      )}
      <div className="bs-workflow-flow">
        {steps.length === 0 && <p className="bs-empty">Dodaj pierwszy krok. Typowe operacje można skonfigurować formularzem.</p>}
        {steps.map((step, index) => (
          <WorkflowStepEditor
            key={`${step.type}-${index}`}
            step={step}
            index={index}
            stepCount={steps.length}
            entities={entities}
            integrationCatalog={integrationCatalog}
            projectId={projectId}
            connectionAccessKey={connectionAccessKey}
            testConnections={testConnections}
            connectionLoadError={connectionLoadError}
            triggerEntity={triggerEntity}
            triggerEvent={triggerEvent}
            triggerParameters={triggerParameters}
            references={workflowReferencesForStep(
              { event: triggerEvent, entity: triggerEntity || null, parameters: triggerParameters },
              entities,
              steps.slice(0, index),
              inheritedVariables,
            )}
            depth={depth}
            minSteps={minSteps}
            expandedByDefault={allExpanded}
            canDelete={steps.length > minSteps}
            onChange={(updated) => updateStep(index, updated)}
            onMove={(offset) => moveStep(index, offset)}
            onDelete={() => {
              if (steps.length > minSteps) onChange(steps.filter((_, itemIndex) => itemIndex !== index));
            }}
          />
        ))}
      </div>
      {depth === 0 && (
        <div className="bs-workflow-terminal bs-workflow-terminal-end" aria-label="Koniec workflow">
          <span aria-hidden="true">✓</span>
          <div><small>KONIEC</small><strong>Przepływ zakończony</strong></div>
        </div>
      )}
    </section>
  );
}

function WorkflowStepEditor({
  step,
  index,
  stepCount,
  entities,
  integrationCatalog,
  projectId,
  connectionAccessKey,
  testConnections,
  connectionLoadError,
  triggerEntity,
  triggerEvent,
  triggerParameters,
  references,
  depth,
  minSteps,
  expandedByDefault,
  canDelete,
  onChange,
  onMove,
  onDelete,
}: {
  step: WorkflowStep;
  index: number;
  stepCount: number;
  entities: Entity[];
  integrationCatalog: IntegrationManifest[];
  projectId?: string | null;
  connectionAccessKey?: string;
  testConnections: IntegrationConnection[];
  connectionLoadError: string | null;
  triggerEntity: string;
  triggerEvent: WorkflowTrigger["event"];
  triggerParameters: WorkflowParameter[];
  references: string[];
  depth: number;
  minSteps: number;
  expandedByDefault: boolean;
  canDelete: boolean;
  onChange: (step: WorkflowStep) => void;
  onMove: (offset: -1 | 1) => void;
  onDelete: () => void;
}) {
  const [expanded, setExpanded] = useState(expandedByDefault);
  useEffect(() => setExpanded(expandedByDefault), [expandedByDefault]);
  const entity = "entity" in step ? entities.find((item) => item.name === step.entity) : undefined;
  const editor = (() => {
    switch (step.type) {
      case "set_variable":
        return <div className="bs-workflow-grid">
          <label>Nazwa zmiennej<input value={step.name} onChange={(event) => onChange({ ...step, name: event.target.value })} /></label>
          <WorkflowValueEditor label="Wartość" value={step.value} references={references} onChange={(value) => value !== undefined && onChange({ ...step, value })} />
        </div>;
      case "create_record":
      case "update_record": {
        const values = step.values;
        const recordIdEditor = step.type === "update_record" ? (
          <WorkflowValueEditor label="ID rekordu" value={step.record_id} references={references} onChange={(value) => value !== undefined && onChange({ ...step, record_id: value })} />
        ) : null;
        return <div className="bs-workflow-grid">
          <label>Encja<select value={step.entity} onChange={(event) => {
            const nextEntity = entities.find((item) => item.name === event.target.value);
            const first = nextEntity?.fields[0];
            onChange({ ...step, entity: event.target.value, values: first ? { [first.name]: "" } : {} });
          }}>{entities.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}</select></label>
          {recordIdEditor}
          {entity?.fields.map((field) => (
            <WorkflowValueEditor
              key={field.name}
              label={field.label}
              field={field}
              value={values[field.name]}
              references={references}
              onChange={(value) => {
                const nextValues = { ...values };
                if (value === undefined) delete nextValues[field.name];
                else nextValues[field.name] = value;
                onChange({ ...step, values: nextValues });
              }}
            />
          ))}
        </div>;
      }
      case "delete_record":
        return <div className="bs-workflow-grid">
          <label>Encja<select value={step.entity} onChange={(event) => onChange({ ...step, entity: event.target.value })}>{entities.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}</select></label>
          <WorkflowValueEditor label="ID rekordu do usunięcia" value={step.record_id} references={references} onChange={(value) => value !== undefined && onChange({ ...step, record_id: value })} />
        </div>;
      case "query_records":
        return <div className="bs-workflow-grid">
          <label>Encja<select value={step.entity} onChange={(event) => onChange({ ...step, entity: event.target.value, filters: [] })}>{entities.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}</select></label>
          <label>Zapisz wynik jako<input value={step.variable} onChange={(event) => onChange({ ...step, variable: event.target.value })} /></label>
          <label>Maksymalna liczba rekordów<input type="number" min={1} max={100} value={step.limit ?? 100} onChange={(event) => onChange({ ...step, limit: Math.max(1, Math.min(100, Number(event.target.value) || 1)) })} /></label>
          <WorkflowQueryFiltersEditor
            entity={entity}
            filters={step.filters ?? []}
            references={references}
            onChange={(filters) => onChange({ ...step, filters })}
          />
        </div>;
      case "branch":
        return <>
          <ConditionEditor label="Warunek" value={step.condition} entityName={triggerEntity} triggerEvent={triggerEvent} entities={entities} references={references} required onChange={(condition) => condition && onChange({ ...step, condition })} />
          <div className="bs-workflow-branch">
            <section><h4>Jeśli warunek jest spełniony</h4><WorkflowStepList steps={step.then_steps} entities={entities} integrationCatalog={integrationCatalog} projectId={projectId} connectionAccessKey={connectionAccessKey} testConnections={testConnections} connectionLoadError={connectionLoadError} triggerEntity={triggerEntity} triggerEvent={triggerEvent} triggerParameters={triggerParameters} inheritedVariables={variableNamesFromReferences(references)} depth={depth + 1} expandedOverride={expandedByDefault} onChange={(then_steps) => onChange({ ...step, then_steps })} /></section>
            <section><h4>W przeciwnym razie</h4><WorkflowStepList steps={step.else_steps} entities={entities} integrationCatalog={integrationCatalog} projectId={projectId} connectionAccessKey={connectionAccessKey} testConnections={testConnections} connectionLoadError={connectionLoadError} triggerEntity={triggerEntity} triggerEvent={triggerEvent} triggerParameters={triggerParameters} inheritedVariables={variableNamesFromReferences(references)} depth={depth + 1} expandedOverride={expandedByDefault} onChange={(else_steps) => onChange({ ...step, else_steps })} /></section>
          </div>
        </>;
      case "for_each":
        return <>
          <div className="bs-workflow-grid">
            <WorkflowValueEditor label="Lista do przejścia" value={step.items} references={references} onChange={(items) => items !== undefined && onChange({ ...step, items })} />
            <label>Zmienne dla elementu<input value={step.item_variable} onChange={(event) => onChange({ ...step, item_variable: event.target.value })} /></label>
          </div>
          <WorkflowStepList
            steps={step.steps}
            entities={entities}
            integrationCatalog={integrationCatalog}
            projectId={projectId}
            connectionAccessKey={connectionAccessKey}
            testConnections={testConnections}
            connectionLoadError={connectionLoadError}
            triggerEntity={triggerEntity}
            triggerEvent={triggerEvent}
            triggerParameters={triggerParameters}
            inheritedVariables={[...variableNamesFromReferences(references), step.item_variable]}
            depth={depth + 1}
            minSteps={1}
            expandedOverride={expandedByDefault}
            onChange={(steps) => onChange({ ...step, steps })}
          />
        </>;
      case "try_catch":
        return <>
          <div className="bs-workflow-grid">
            <label>Zapisz błąd w zmiennej<input value={step.error_variable} onChange={(event) => onChange({ ...step, error_variable: event.target.value })} /></label>
          </div>
          <div className="bs-workflow-branch">
            <section><h4>Spróbuj wykonać</h4><WorkflowStepList steps={step.try_steps} entities={entities} integrationCatalog={integrationCatalog} projectId={projectId} connectionAccessKey={connectionAccessKey} testConnections={testConnections} connectionLoadError={connectionLoadError} triggerEntity={triggerEntity} triggerEvent={triggerEvent} triggerParameters={triggerParameters} inheritedVariables={variableNamesFromReferences(references)} depth={depth + 1} minSteps={1} expandedOverride={expandedByDefault} onChange={(try_steps) => onChange({ ...step, try_steps })} /></section>
            <section><h4>Jeśli wystąpi błąd</h4><WorkflowStepList steps={step.catch_steps} entities={entities} integrationCatalog={integrationCatalog} projectId={projectId} connectionAccessKey={connectionAccessKey} testConnections={testConnections} connectionLoadError={connectionLoadError} triggerEntity={triggerEntity} triggerEvent={triggerEvent} triggerParameters={triggerParameters} inheritedVariables={[...variableNamesFromReferences(references), step.error_variable ?? ""]} depth={depth + 1} expandedOverride={expandedByDefault} onChange={(catch_steps) => onChange({ ...step, catch_steps })} /></section>
          </div>
        </>;
      case "integration_call": {
        const integrationStep = step as Extract<WorkflowStep, { type: "integration_call" }>;
        const catalogManifest = integrationCatalog.find(
          (item) => item.id === integrationStep.integration
            && item.version === integrationStep.integration_version,
        );
        const manifestChanged = Boolean(
          catalogManifest && catalogManifest.manifest_sha256 !== integrationStep.integration_sha256,
        );
        const selectedManifest = manifestChanged ? undefined : catalogManifest;
        const selectedAction = selectedManifest?.actions.find((item) => item.id === integrationStep.action);
        const requiresTestConnection = Boolean(selectedAction?.rest || selectedAction?.email);
        const selectedVersion = integrationStep.integration && integrationStep.integration_version
          ? `${integrationStep.integration}@${integrationStep.integration_version}`
          : "";
        function chooseManifest(value: string) {
          const separator = value.lastIndexOf("@");
          const manifest = integrationCatalog.find(
            (item) => item.id === value.slice(0, separator) && item.version === value.slice(separator + 1),
          );
          const action = manifest?.actions[0];
          if (!manifest || !action) {
            onChange({
              ...integrationStep,
              integration: "",
              action: null,
              integration_version: null,
              integration_sha256: null,
              connection_name: null,
              payload: {},
            });
            return;
          }
          const payload = Object.fromEntries(
            Object.entries(integrationStep.payload ?? {}).filter(([id]) => action.inputs.some((input) => input.id === id)),
          );
          onChange({
            ...integrationStep,
            integration: manifest.id,
            integration_version: manifest.version,
            integration_sha256: manifest.manifest_sha256,
            action: action.id,
            connection_name: null,
            payload,
          });
        }
        function updateAction(action: IntegrationAction) {
          const payload = Object.fromEntries(
            Object.entries(integrationStep.payload ?? {}).filter(([id]) => action.inputs.some((input) => input.id === id)),
          );
          onChange({
            ...integrationStep,
            action: action.id,
            payload,
          });
        }
        function adoptUpdatedManifest() {
          if (!catalogManifest) return;
          const action = catalogManifest.actions.find((item) => item.id === integrationStep.action)
            ?? catalogManifest.actions[0];
          if (!action) return;
          const payload = Object.fromEntries(
            Object.entries(integrationStep.payload ?? {}).filter(([id]) => action.inputs.some((input) => input.id === id)),
          );
          onChange({
            ...integrationStep,
            action: action.id,
            integration_sha256: catalogManifest.manifest_sha256,
            payload,
          });
        }
        const manifestOptions = integrationCatalog.filter(
          (item) => item.actions.length > 0 && item.status === "active",
        );
        return <div className="bs-workflow-grid">
          <label>
            Integracja
            <select aria-label="Integracja" value={selectedVersion} onChange={(event) => chooseManifest(event.target.value)}>
              <option value="">Wybierz zarejestrowaną integrację</option>
              {manifestOptions.map((item) => (
                <option key={`${item.id}@${item.version}`} value={`${item.id}@${item.version}`}>
                  {item.name} · v{item.version}
                </option>
              ))}
            </select>
          </label>
          {manifestOptions.length === 0 && (
            <p className="bs-feature-note" role="status">
              Brak zarejestrowanych akcji. Katalog zawiera wyłącznie zaufane manifesty JSON; poświadczenia i kod wykonawczy pozostają poza Blueprintem.
            </p>
          )}
          {selectedManifest && selectedAction && <>
            {selectedAction.rest && <p className="bs-feature-note" role="status">
              HTTPS {selectedAction.rest.method} {selectedAction.rest.path}
              {selectedAction.rest.pagination ? ` · paginacja kursorem, maks. ${selectedAction.rest.pagination.max_pages} stron` : ""}
              {" · Origin kontroluje administrator serwera; Blueprint nie zawiera adresu ani sekretu."}
            </p>}
            {selectedAction.preview_only && <p className="bs-feature-note" role="status">
              Ta akcja działa tylko w Live Preview. Test nie wysyła wiadomości, a Blueprint z tą akcją nie może zostać wdrożony.
            </p>}
            {requiresTestConnection && <label>
              Połączenie testowe
              <select
                aria-label="Połączenie testowe integracji"
                value={integrationStep.connection_name ?? ""}
                disabled={!projectId || !connectionAccessKey}
                onChange={(event) => onChange({ ...integrationStep, connection_name: event.target.value || null })}
              >
                <option value="">Wybierz połączenie testowe</option>
                {testConnections
                  .filter((item) => item.integration_id === selectedManifest.id
                    && item.integration_version === selectedManifest.version
                    && item.environment === "test"
                    && item.enabled
                    && item.manifest_status === "current")
                  .map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}
              </select>
            </label>}
            {requiresTestConnection && !projectId && <p className="bs-feature-note" role="status">Najpierw zapisz projekt, aby powiązać jego połączenie testowe.</p>}
            {requiresTestConnection && projectId && !connectionAccessKey && <p className="bs-feature-note" role="status">Wprowadź klucz menedżera w panelu Połączenia, aby wybrać połączenie testowe.</p>}
            {requiresTestConnection && connectionLoadError && <p className="bs-error" role="alert">{connectionLoadError}</p>}
            {requiresTestConnection && projectId && connectionAccessKey && !connectionLoadError && testConnections.filter((item) => item.integration_id === selectedManifest.id && item.integration_version === selectedManifest.version && item.environment === "test" && item.enabled && item.manifest_status === "current").length === 0 && <p className="bs-feature-note" role="status">Brak aktywnego połączenia testowego tej wersji. Dodaj je w panelu Połączenia.</p>}
            <label>
              Akcja
              <select aria-label="Akcja integracji" value={selectedAction.id} onChange={(event) => {
                const next = selectedManifest.actions.find((item) => item.id === event.target.value);
                if (next) updateAction(next);
              }}>
                {selectedManifest.actions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
            {selectedManifest.status !== "active" && (
              <p className="bs-feature-note" role="status">Ta przypięta wersja integracji ma status: {selectedManifest.status}.</p>
            )}
            {selectedAction.description && <p className="bs-feature-note">{selectedAction.description}</p>}
          {selectedAction.inputs.map((input) => (
              <WorkflowValueEditor
                key={`${selectedManifest.id}:${selectedManifest.version}:${selectedAction.id}:${input.id}`}
                label={`${input.label}${input.required ? " *" : ""}`}
                allowReference
                field={{
                  name: input.id,
                  label: input.label,
                  type: input.type === "number" ? "decimal" : input.type === "array" ? "long_text" : input.type,
                  required: input.required,
                }}
                value={integrationStep.payload?.[input.id]}
                references={references}
                onChange={(value) => {
                  const payload = { ...(integrationStep.payload ?? {}) };
                  if (value === undefined) delete payload[input.id];
                  else payload[input.id] = value;
                  onChange({ ...integrationStep, payload });
                }}
              />
            ))}
            <label>
              Zapisz wynik jako
              <input value={integrationStep.result_variable ?? ""} onChange={(event) => onChange({ ...integrationStep, result_variable: event.target.value || null })} />
            </label>
            <p className="bs-feature-note">
              Wersja {selectedManifest.version} jest zapisana w Blueprint. Limit deklarowany przez manifest: {selectedManifest.limits.timeout_seconds} s, {selectedManifest.limits.requests_per_minute} wywołań/min. Poświadczenia nie są częścią tej konfiguracji.
            </p>
          </>}
          {manifestChanged && catalogManifest && (
            <p className="bs-feature-note" role="status">
              Treść manifestu {catalogManifest.id}@{catalogManifest.version} zmieniła się. Sprawdź zmianę i jawnie przypnij nowy SHA-256.
              <button type="button" onClick={adoptUpdatedManifest}>Przypnij aktualną treść manifestu</button>
            </p>
          )}
          {!selectedManifest && !manifestChanged && integrationStep.integration && (
            <>
              <p className="bs-feature-note" role="status">
                Ten krok używa starej integracji albo niezgodnego manifestu „{integrationStep.integration}”. Zachowaliśmy jego konfigurację. Wybierz manifest, aby przypiąć jego dokładną wersję, SHA-256 i akcję.
              </p>
              <JsonEditor<WorkflowStep> label="Zaawansowana konfiguracja starego kroku" value={integrationStep} onChange={onChange} />
            </>
          )}
        </div>;
      }
      default:
        return null;
    }
  })();
  return (
    <article className="bs-workflow-step" data-step-type={step.type}>
      <div className="bs-workflow-step-heading">
        <span className="bs-workflow-step-number">{index + 1}</span>
        <div className="bs-workflow-step-title">
          <small>{stepTypeLabel(step)}</small>
          <strong>{stepLabel(step)}</strong>
        </div>
        <button type="button" aria-label={`Przenieś krok ${index + 1} w górę`} disabled={index === 0} onClick={() => onMove(-1)}>↑</button>
        <button type="button" aria-label={`Przenieś krok ${index + 1} w dół`} disabled={index === stepCount - 1} onClick={() => onMove(1)}>↓</button>
        <button type="button" aria-expanded={expanded} aria-label={`${expanded ? "Zwiń" : "Rozwiń"} konfigurację kroku ${index + 1}`} onClick={() => setExpanded((value) => !value)}>
          {expanded ? "Zwiń" : "Edytuj"}
        </button>
        <button type="button" className="bs-danger" aria-label={`Usuń krok ${index + 1}`} disabled={!canDelete} onClick={onDelete}>Usuń krok</button>
      </div>
      {expanded && editor}
    </article>
  );
}

function workflowTriggerLabel(trigger: WorkflowTrigger, entities: Entity[]): string {
  if (trigger.event === "manual") return "Ręczne uruchomienie";
  if (trigger.event === "scheduled") {
    return trigger.daily_time
      ? `Harmonogram · codziennie ${trigger.daily_time} (${trigger.timezone ?? "brak strefy"})`
      : `Harmonogram · co ${trigger.interval_seconds ?? 3600} s`;
  }
  if (trigger.event === "webhook") return `Webhook · ${trigger.webhook_id ?? "bez ID"}`;
  if (trigger.event === "report.completed") return `Zakończenie raportu · ${trigger.report_id ?? "wybierz raport"}`;
  const eventLabel = trigger.event === "record.created" ? "Utworzenie rekordu"
    : trigger.event === "record.updated" ? "Zmiana rekordu" : "Usunięcie rekordu";
  const entity = entities.find((item) => item.name === trigger.entity);
  return entity ? `${eventLabel} · ${entity.label}` : eventLabel;
}

function WorkflowTestRunner({
  parameters,
  busy,
  disabled,
  hint,
  onRun,
}: {
  parameters: WorkflowParameter[];
  busy: boolean;
  disabled: boolean;
  hint: string | null;
  onRun: (parameters?: Record<string, unknown>) => void;
}) {
  const [values, setValues] = useState<Record<string, unknown>>(() => Object.fromEntries(
    parameters.map((parameter) => [parameter.name, parameter.type === "boolean" ? false : ""]),
  ));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const supplied = Object.fromEntries(parameters.flatMap((parameter) => {
      const value = values[parameter.name];
      if (value === "" && parameter.required === false) return [];
      return [[parameter.name, parameter.type === "number" && typeof value === "string" ? Number(value) : value]];
    }));
    onRun(parameters.length ? supplied : undefined);
  }

  return (
    <form className="bs-workflow-test-actions" onSubmit={submit}>
      {parameters.length > 0 && (
        <div className="bs-workflow-test-parameters">
          {parameters.map((parameter) => (
            <label key={parameter.name}>
              {parameter.label}
              {parameter.type === "boolean" ? (
                <input
                  type="checkbox"
                  checked={values[parameter.name] === true}
                  disabled={disabled}
                  onChange={(event) => setValues((current) => ({ ...current, [parameter.name]: event.target.checked }))}
                />
              ) : (
                <input
                  type={parameter.type === "number" ? "number" : parameter.type === "date" ? "date" : "text"}
                  value={String(values[parameter.name] ?? "")}
                  required={parameter.required !== false}
                  maxLength={parameter.type === "text" ? 5000 : undefined}
                  step={parameter.type === "number" ? "any" : undefined}
                  disabled={disabled}
                  onChange={(event) => setValues((current) => ({
                    ...current,
                    [parameter.name]: parameter.type === "number" && event.target.value !== ""
                      ? Number(event.target.value)
                      : event.target.value,
                  }))}
                />
              )}
            </label>
          ))}
        </div>
      )}
      <button type="submit" disabled={disabled}>{busy ? "Uruchamianie…" : "Uruchom test w Live Preview"}</button>
      {hint && <span>{hint}</span>}
    </form>
  );
}

function stepTypeLabel(step: WorkflowStep): string {
  switch (step.type) {
    case "set_variable": return "ZMIENNA";
    case "create_record": return "DANE · UTWÓRZ";
    case "update_record": return "DANE · ZMIEŃ";
    case "delete_record": return "DANE · USUŃ";
    case "query_records": return "DANE · ODCZYTAJ";
    case "branch": return "WARUNEK · IF / ELSE";
    case "for_each": return "PĘTLA";
    case "try_catch": return "OBSŁUGA BŁĘDU";
    case "integration_call": return "INTEGRACJA";
  }
}

function stepLabel(step: WorkflowStep): string {
  switch (step.type) {
    case "set_variable": return `Zmień zmienną: ${step.name}`;
    case "create_record": return `Utwórz rekord: ${step.entity}`;
    case "update_record": return `Zmień rekord: ${step.entity}`;
    case "delete_record": return `Usuń rekord: ${step.entity}`;
    case "query_records": return `Odczytaj rekordy: ${step.entity}`;
    case "for_each": return `Dla każdego: ${step.item_variable}`;
    case "try_catch": return "Obsługa błędu";
    case "integration_call": return `Integracja: ${step.integration}`;
    case "branch": return "Warunek IF / ELSE";
  }
}

