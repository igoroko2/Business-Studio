/**
 * Builder UI — główny panel: menu stron i palety, Canvas z podglądem,
 * panel właściwości. Canvas używa tego samego Renderera co aplikacja klienta.
 */

import { createBuiltinRegistry } from "@business-studio/components";
import {
  emptyBlueprint,
  findNode,
  RenderView,
  SampleDataSource,
  type Blueprint,
} from "@business-studio/renderer";
import { useMemo, useReducer, useState } from "react";

import { validateBlueprint, type ValidationResult } from "./api";
import { Palette } from "./Palette";
import { DataModelPanel } from "./DataModelPanel";
import { WorkflowPanel } from "./WorkflowPanel";
import { PropertiesPanel } from "./PropertiesPanel";
import { createReducer, currentPage, initialState, type BuilderState } from "./state";
import { TreePanel } from "./TreePanel";

const registry = createBuiltinRegistry();
const reducer = createReducer(registry);

export function Builder({ initial }: { initial?: Blueprint }) {
  const [state, dispatch] = useReducer(reducer, initial ?? emptyBlueprint(), initialState);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [mode, setMode] = useState<"pages" | "data" | "workflows">("pages");
  const [previewKey, setPreviewKey] = useState("");
  const [preview, setPreview] = useState<{ id: string; url: string } | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewMessage, setPreviewMessage] = useState<string | null>(null);

  const page = currentPage(state);
  const selectedNode = page && state.selectedId ? findNode(page.root, state.selectedId) : null;
  const data = useMemo(() => new SampleDataSource(state.blueprint.entities), [state.blueprint.entities]);

  async function check() {
    setChecking(true);
    try {
      setValidation(await validateBlueprint(state.blueprint));
    } catch (error) {
      setValidation({
        valid: false,
        publishable: false,
        problems: [{ severity: "error", where: "(sieć)", message: String(error) }],
      });
    } finally {
      setChecking(false);
    }
  }

  async function startPreview() {
    const key = previewKey || window.prompt("Wklej klucz API Live Preview:") || "";
    if (!key) return;
    setPreviewKey(key);
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const response = await fetch("/api/previews", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Preview-Key": key },
        body: JSON.stringify(state.blueprint),
      });
      const result = await previewResponse(response);
      setPreview({ id: result.id, url: result.preview_url });
      setPreviewMessage(`Podgląd działa na porcie ${result.port}.`);
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function refreshPreview() {
    if (!preview) return;
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const response = await fetch(`/api/previews/${encodeURIComponent(preview.id)}/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Preview-Key": previewKey },
        body: JSON.stringify(state.blueprint),
      });
      const result = await previewResponse(response);
      setPreview({ id: result.id, url: result.preview_url });
      setPreviewMessage(`Podgląd odświeżono na porcie ${result.port}.`);
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function stopPreview() {
    if (!preview) return;
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const response = await fetch(`/api/previews/${encodeURIComponent(preview.id)}`, {
        method: "DELETE",
        headers: { "X-Studio-Preview-Key": previewKey },
      });
      if (!response.ok) throw new Error(await previewError(response));
      setPreview(null);
      setPreviewMessage("Podgląd został zatrzymany.");
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  return (
    <div className="bs-builder">
      <Toolbar
        state={state}
        dispatch={dispatch}
        checking={checking}
        onCheck={check}
        mode={mode}
        onModeChange={setMode}
        onStartPreview={startPreview}
        onRefreshPreview={refreshPreview}
        onStopPreview={stopPreview}
        preview={preview}
        previewBusy={previewBusy}
        previewMessage={previewMessage}
      />
      <div className="bs-layout">
        <nav className="bs-sidebar" aria-label="Menu">
          {mode === "pages" ? (
            <>
              <Pages state={state} dispatch={dispatch} />
              <h4>Dodaj komponent</h4>
              <Palette registry={registry} onAdd={(t) => dispatch({ type: "addComponent", componentType: t })} disabled={!page} />
              {page && (
                <>
                  <h4>Drzewo strony</h4>
                  <TreePanel
                    registry={registry}
                    root={page.root}
                    selectedId={state.selectedId}
                    onSelect={(id) => dispatch({ type: "select", nodeId: id })}
                    onMove={(id, delta) => dispatch({ type: "moveSibling", nodeId: id, delta })}
                  />
                </>
              )}
            </>
          ) : mode === "data" ? (
            <div className="bs-model-summary">
              <h4>Model danych</h4>
              <p>{state.blueprint.entities.length} encji</p>
              <p>{state.blueprint.entities.reduce((count, entity) => count + entity.fields.length, 0)} pól</p>
              <p>Relacje: {state.blueprint.entities.reduce((count, entity) => count + entity.fields.filter((field) => field.type === "relation").length, 0)}</p>
            </div>
          ) : (
            <div className="bs-model-summary">
              <h4>Workflow</h4>
              <p>{state.blueprint.workflows?.length ?? 0} automatyzacji</p>
              <p>{state.blueprint.workflows?.filter((workflow) => workflow.enabled !== false).length ?? 0} aktywnych</p>
            </div>
          )}
        </nav>

        {mode === "data" ? (
          <main className="bs-model-canvas">
            <DataModelPanel
              entities={state.blueprint.entities}
              onChange={(entities) => dispatch({ type: "setEntities", entities })}
            />
          </main>
        ) : mode === "workflows" ? (
          <main className="bs-workflow-canvas">
            <WorkflowPanel
              workflows={state.blueprint.workflows ?? []}
              entities={state.blueprint.entities}
              roles={state.blueprint.roles}
              onChange={(workflows) => dispatch({ type: "setWorkflows", workflows })}
            />
          </main>
        ) : (
          <main className="bs-canvas" aria-label="Canvas" onClick={() => dispatch({ type: "select", nodeId: null })}>
            {page ? (
              <RenderView
                root={page.root}
                ctx={{
                  data,
                  entities: state.blueprint.entities,
                  editing: true,
                  selectedId: state.selectedId ?? undefined,
                  onSelect: (id) => dispatch({ type: "select", nodeId: id }),
                }}
              />
            ) : (
              <p className="bs-empty">Dodaj pierwszą stronę, aby zacząć.</p>
            )}
          </main>
        )}

        <aside className="bs-inspector" aria-label="Właściwości">
          {mode === "pages" && selectedNode ? (
            <button type="button" className="bs-danger" onClick={() => dispatch({ type: "removeSelected" })}>
              Usuń zaznaczony komponent
            </button>
          ) : (
            mode === "data" && <p className="bs-empty">Pola i relacje edytujesz w modelu danych.</p>
          )}
          {mode === "pages" && (
            <PropertiesPanel
              registry={registry}
              blueprint={state.blueprint}
              node={selectedNode ?? null}
              onChange={(name, value) =>
                state.selectedId &&
                dispatch({ type: "setProp", nodeId: state.selectedId, name, value })
              }
            />
          )}
          {validation && <ValidationReport result={validation} />}
        </aside>
      </div>
    </div>
  );
}

function Toolbar({
  state,
  dispatch,
  checking,
  onCheck,
  mode,
  onModeChange,
  onStartPreview,
  onRefreshPreview,
  onStopPreview,
  preview,
  previewBusy,
  previewMessage,
}: {
  state: BuilderState;
  dispatch: React.Dispatch<Parameters<ReturnType<typeof createReducer>>[1]>;
  checking: boolean;
  onCheck: () => void;
  mode: "pages" | "data" | "workflows";
  onModeChange: (mode: "pages" | "data" | "workflows") => void;
  onStartPreview: () => void;
  onRefreshPreview: () => void;
  onStopPreview: () => void;
  preview: { id: string; url: string } | null;
  previewBusy: boolean;
  previewMessage: string | null;
}) {
  return (
    <header className="bs-toolbar">
      <input
        className="bs-app-name"
        value={state.blueprint.meta.name}
        onChange={(e) => dispatch({ type: "rename", name: e.target.value })}
        aria-label="Nazwa aplikacji"
      />
      <button
        type="button"
        className={mode === "pages" ? "bs-mode-active" : ""}
        aria-pressed={mode === "pages"}
        onClick={() => onModeChange("pages")}
      >
        Strony
      </button>
      <button
        type="button"
        className={mode === "data" ? "bs-mode-active" : ""}
        aria-pressed={mode === "data"}
        onClick={() => onModeChange("data")}
      >
        Model danych
      </button>
      <button
        type="button"
        className={mode === "workflows" ? "bs-mode-active" : ""}
        aria-pressed={mode === "workflows"}
        onClick={() => onModeChange("workflows")}
      >
        Workflow
      </button>
      <span className="bs-spacer" />
      <button type="button" disabled={state.past.length === 0} onClick={() => dispatch({ type: "undo" })}>
        Cofnij
      </button>
      <button type="button" disabled={state.future.length === 0} onClick={() => dispatch({ type: "redo" })}>
        Ponów
      </button>
      <button type="button" onClick={onCheck} disabled={checking}>
        {checking ? "Sprawdzam…" : "Sprawdź Blueprint"}
      </button>
      {preview ? (
        <>
          <a href={preview.url} target="_blank" rel="noreferrer">Otwórz podgląd</a>
          <button type="button" onClick={onRefreshPreview} disabled={previewBusy}>
            Odśwież podgląd
          </button>
          <button type="button" onClick={onStopPreview} disabled={previewBusy}>
            Zatrzymaj
          </button>
        </>
      ) : (
        <button type="button" onClick={onStartPreview} disabled={previewBusy}>
          {previewBusy ? "Uruchamiam…" : "Uruchom Live Preview"}
        </button>
      )}
      {previewMessage && <span role="status">{previewMessage}</span>}
      {state.dirty && <span className="bs-dirty" title="Niezapisane zmiany">●</span>}
    </header>
  );
}

async function previewResponse(response: Response): Promise<{
  id: string;
  port: number;
  preview_url: string;
}> {
  let result: { id?: string; port?: number; preview_url?: string; detail?: unknown };
  try {
    result = await response.json() as typeof result;
  } catch {
    result = {};
  }
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : `Live Preview: ${response.status}.`);
  }
  if (!result.id || !result.port || !result.preview_url) {
    throw new Error("Serwer zwrócił niekompletną odpowiedź Live Preview.");
  }
  return { id: result.id, port: result.port, preview_url: result.preview_url };
}

async function previewError(response: Response): Promise<string> {
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // Keep the HTTP status when the server does not return JSON.
  }
  return `Live Preview: ${response.status}.`;
}

function Pages({
  state,
  dispatch,
}: {
  state: BuilderState;
  dispatch: React.Dispatch<Parameters<ReturnType<typeof createReducer>>[1]>;
}) {
  return (
    <div className="bs-pages">
      <h4>Strony</h4>
      <ul>
        {state.blueprint.pages.map((p) => (
          <li key={p.id}>
            <button
              type="button"
              className={p.id === state.pageId ? "bs-selected" : ""}
              onClick={() => dispatch({ type: "selectPage", pageId: p.id })}
            >
              {p.title} <code>{p.path}</code>
            </button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => {
          const title = window.prompt("Tytuł nowej strony:");
          if (title) dispatch({ type: "addPage", title });
        }}
      >
        + Nowa strona
      </button>
    </div>
  );
}

function ValidationReport({ result }: { result: ValidationResult }) {
  if (result.problems.length === 0) {
    return <p className="bs-ok">Blueprint jest poprawny i gotowy do publikacji.</p>;
  }
  return (
    <div className="bs-validation">
      <strong>{result.publishable ? "Można publikować (są ostrzeżenia):" : "Błędy do poprawienia:"}</strong>
      <ul>
        {result.problems.map((p, i) => (
          <li key={i} className={`bs-${p.severity}`}>
            <code>{p.where}</code> {p.message}
          </li>
        ))}
      </ul>
    </div>
  );
}
