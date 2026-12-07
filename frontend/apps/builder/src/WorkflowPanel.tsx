import type {
  Workflow,
  WorkflowCondition,
  WorkflowStep,
  WorkflowTrigger,
} from "@business-studio/renderer";
import { useEffect, useState } from "react";

type Entity = { name: string; label: string };
type Role = { name: string; label: string };

export function WorkflowPanel({
  workflows,
  entities,
  roles,
  onChange,
}: {
  workflows: Workflow[];
  entities: Entity[];
  roles: Role[];
  onChange: (workflows: Workflow[]) => void;
}) {
  function update(index: number, patch: Partial<Workflow>) {
    onChange(workflows.map((workflow, i) => (i === index ? { ...workflow, ...patch } : workflow)));
  }

  function addWorkflow() {
    const id = `workflow_${workflows.length + 1}`;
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
                value={workflow.trigger.event}
                onChange={(event) => {
                  const trigger: WorkflowTrigger = {
                    event: event.target.value as WorkflowTrigger["event"],
                    ...(event.target.value.startsWith("record.")
                      ? { entity: workflow.trigger.entity ?? entities[0]?.name ?? "" }
                      : {}),
                    ...(event.target.value === "scheduled"
                      ? { interval_seconds: workflow.trigger.interval_seconds ?? 3600 }
                      : {}),
                  };
                  update(index, {
                    trigger,
                    run_as_role:
                      event.target.value === "scheduled" ? workflow.run_as_role ?? "admin" : null,
                  });
                }}
              >
                <option value="manual">Ręczne uruchomienie (administrator)</option>
                <option value="scheduled">Harmonogram cykliczny</option>
                <option value="record.created">Po utworzeniu rekordu</option>
                <option value="record.updated">Po zmianie rekordu</option>
                <option value="record.deleted">Po usunięciu rekordu</option>
              </select>
            </label>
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
            {workflow.trigger.event === "scheduled" && (
              <>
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

          <JsonEditor<WorkflowCondition | null>
            label="Warunek uruchomienia (opcjonalny)"
            value={workflow.condition ?? null}
            nullable
            placeholder={'{"ref":"trigger.record.status","operator":"eq","value":"open"}'}
            onChange={(condition) => update(index, { condition })}
          />

          <div className="bs-workflow-steps-header">
            <h3>Kroki</h3>
            <div>
              <button
                type="button"
                onClick={() => update(index, {
                  steps: [...workflow.steps, { type: "set_variable", name: "result", value: true }],
                })}
              >
                + Ustaw zmienną
              </button>
              {entities[0] && (
                <button
                  type="button"
                  onClick={() => update(index, {
                    steps: [...workflow.steps, {
                      type: "create_record",
                      entity: entities[0]!.name,
                      values: {},
                    }],
                  })}
                >
                  + Utwórz rekord
                </button>
              )}
              {entities[0] && (
                <button
                  type="button"
                  onClick={() => update(index, {
                    steps: [...workflow.steps, {
                      type: "query_records",
                      entity: entities[0]!.name,
                      variable: "records",
                      limit: 100,
                    }],
                  })}
                >
                  + Odczytaj rekordy
                </button>
              )}
              <button
                type="button"
                onClick={() => update(index, {
                  steps: [...workflow.steps, {
                    type: "branch",
                    condition: { ref: "trigger.event", operator: "is_set" },
                    then_steps: [],
                    else_steps: [],
                  }],
                })}
              >
                + Warunek IF / ELSE
              </button>
            </div>
          </div>
          {workflow.steps.map((step, stepIndex) => (
            <div className="bs-workflow-step" key={stepIndex}>
              <span className="bs-workflow-step-number">{stepIndex + 1}</span>
              <strong>{stepLabel(step)}</strong>
              <JsonEditor<WorkflowStep>
                label="Konfiguracja kroku"
                value={step}
                onChange={(value) => {
                  const steps = [...workflow.steps];
                  steps[stepIndex] = value;
                  update(index, { steps });
                }}
              />
              <button
                type="button"
                className="bs-danger"
                aria-label={`Usuń krok ${stepIndex + 1}`}
                onClick={() => update(index, { steps: workflow.steps.filter((_, i) => i !== stepIndex) })}
              >
                Usuń krok
              </button>
            </div>
          ))}
          <p className="bs-workflow-help">
            Odwołanie do danych ma postać <code>{'{"ref":"trigger.record.name"}'}</code> lub
            <code>{'{"ref":"variables.result"}'}</code>. Dopuszczone kroki: zmienna, utworzenie,
            zmiana i usunięcie rekordu oraz gałąź IF/ELSE.
          </p>
        </article>
      ))}
    </section>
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

