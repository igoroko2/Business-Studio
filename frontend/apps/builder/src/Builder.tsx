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
import { PropertiesPanel } from "./PropertiesPanel";
import { createReducer, currentPage, initialState, type BuilderState } from "./state";
import { TreePanel } from "./TreePanel";

const registry = createBuiltinRegistry();
const reducer = createReducer(registry);

export function Builder({ initial }: { initial?: Blueprint }) {
  const [state, dispatch] = useReducer(reducer, initial ?? emptyBlueprint(), initialState);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [checking, setChecking] = useState(false);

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

  return (
    <div className="bs-builder">
      <Toolbar state={state} dispatch={dispatch} checking={checking} onCheck={check} />
      <div className="bs-layout">
        <nav className="bs-sidebar" aria-label="Menu">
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
        </nav>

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

        <aside className="bs-inspector" aria-label="Właściwości">
          {selectedNode && (
            <button type="button" className="bs-danger" onClick={() => dispatch({ type: "removeSelected" })}>
              Usuń zaznaczony komponent
            </button>
          )}
          <PropertiesPanel
            registry={registry}
            blueprint={state.blueprint}
            node={selectedNode ?? null}
            onChange={(name, value) =>
              state.selectedId &&
              dispatch({ type: "setProp", nodeId: state.selectedId, name, value })
            }
          />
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
}: {
  state: BuilderState;
  dispatch: React.Dispatch<Parameters<ReturnType<typeof createReducer>>[1]>;
  checking: boolean;
  onCheck: () => void;
}) {
  return (
    <header className="bs-toolbar">
      <input
        className="bs-app-name"
        value={state.blueprint.meta.name}
        onChange={(e) => dispatch({ type: "rename", name: e.target.value })}
        aria-label="Nazwa aplikacji"
      />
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
      {state.dirty && <span className="bs-dirty" title="Niezapisane zmiany">●</span>}
    </header>
  );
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
