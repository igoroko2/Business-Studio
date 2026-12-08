import { createBuiltinRegistry } from "@business-studio/components";
import { emptyBlueprint, findNode, type Blueprint } from "@business-studio/renderer";
import { describe, expect, it } from "vitest";

import { createReducer, currentPage, initialState, slugify, type BuilderState } from "./state";

const reducer = createReducer(createBuiltinRegistry());

function withPage(): BuilderState {
  return reducer(initialState(emptyBlueprint()), { type: "addPage", title: "Klienci" });
}

function rootChildren(state: BuilderState): string[] {
  return (currentPage(state)?.root.children ?? []).map((c) => c.type);
}

describe("strony", () => {
  it("pierwsza strona dostaje ścieżkę /", () => {
    const state = withPage();
    expect(currentPage(state)?.path).toBe("/");
    expect(currentPage(state)?.id).toBe("klienci");
  });

  it("kolejne strony dostają unikalne id i ścieżki", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Klienci" });
    expect(state.blueprint.pages.map((p) => p.id)).toEqual(["klienci", "klienci_2"]);
    expect(state.blueprint.pages[1]?.path).toBe("/klienci-2");
  });

  it("usunięcie bieżącej strony przełącza na pierwszą", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, { type: "removePage", pageId: "oferty" });
    expect(state.pageId).toBe("klienci");
  });
});

describe("komponenty", () => {
  it("dodaje komponent z wartościami domyślnymi i zaznacza go", () => {
    const state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    const node = findNode(currentPage(state)!.root, state.selectedId!);
    expect(node?.type).toBe("button");
    expect(node?.props?.["text"]).toBe("Zapisz");
  });

  it("ignoruje nieznany komponent", () => {
    const before = withPage();
    expect(reducer(before, { type: "addComponent", componentType: "nie-ma" })).toBe(before);
  });

  it("wstawia do zaznaczonego kontenera", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "card" });
    const cardId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const card = findNode(currentPage(state)!.root, cardId);
    expect(card?.children?.map((c) => c.type)).toEqual(["text"]);
  });

  it("obok zaznaczonego liścia, nie do jego środka", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    state = reducer(state, { type: "addComponent", componentType: "text" });
    expect(rootChildren(state)).toEqual(["button", "text"]);
  });

  it("usuwa zaznaczony i zaznacza rodzica", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "card" });
    const cardId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "text" });
    state = reducer(state, { type: "removeSelected" });
    expect(state.selectedId).toBe(cardId);
    expect(findNode(currentPage(state)!.root, cardId)?.children).toEqual([]);
  });

  it("nie usuwa korzenia strony", () => {
    let state = withPage();
    state = reducer(state, { type: "select", nodeId: "root" });
    expect(reducer(state, { type: "removeSelected" })).toBe(state);
  });

  it("ustawia właściwość", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    state = reducer(state, { type: "setProp", nodeId: state.selectedId!, name: "text", value: "Wyślij" });
    expect(findNode(currentPage(state)!.root, state.selectedId!)?.props?.["text"]).toBe("Wyślij");
  });

  it("nie przenosi do komponentu, który nie jest kontenerem", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    const buttonId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: null });
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const textId = state.selectedId!;
    expect(reducer(state, { type: "moveNode", nodeId: textId, parentId: buttonId })).toBe(state);
  });
});

describe("model danych", () => {
  it("zapisuje encje w Blueprincie i cofa zmianę", () => {
    const state = initialState(emptyBlueprint());
    const entities: Blueprint["entities"] = [
      {
        name: "customer",
        label: "Klient",
        fields: [{ name: "name", label: "Nazwa", type: "text", required: true }],
      },
    ];
    const changed = reducer(state, { type: "setEntities", entities });
    expect(changed.blueprint.entities).toEqual(entities);
    expect(changed.dirty).toBe(true);
    expect(reducer(changed, { type: "undo" }).blueprint.entities).toEqual([]);
  });

  it("aktualizuje relacje i widoki po zmianie identyfikatorów modelu", () => {
    const blueprint: Blueprint = {
      ...emptyBlueprint("CRM"),
      entities: [
        {
          name: "customer",
          label: "Klient",
          display_field: "name",
          fields: [{ name: "name", label: "Nazwa", type: "text" }],
        },
      ],
      pages: [{
        id: "customers",
        title: "Klienci",
        path: "/klienci",
        root: {
          id: "root",
          type: "page",
          children: [{ id: "table", type: "table", props: { entity: "customer", columns: ["name"] } }],
        },
      }],
      roles: [{
        name: "operator",
        label: "Operator",
        permissions: [{ entity: "customer", actions: ["read"] }],
      }],
    };
    const state = reducer(initialState(blueprint), {
      type: "setEntities",
      entities: [{
        name: "client",
        label: "Klient",
        display_field: "display_name",
        fields: [{ name: "display_name", label: "Nazwa", type: "text" }],
      }],
    });

    expect(state.blueprint.roles[0]?.permissions?.[0]?.entity).toBe("client");
    expect(state.blueprint.pages[0]?.root.children?.[0]?.props).toEqual({
      entity: "client",
      columns: ["display_name"],
    });
    expect(state.blueprint.entities[0]?.display_field).toBe("display_name");
  });
});

describe("historia", () => {
  it("cofa i ponawia", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    expect(rootChildren(state)).toEqual(["button"]);
    state = reducer(state, { type: "undo" });
    expect(rootChildren(state)).toEqual([]);
    state = reducer(state, { type: "redo" });
    expect(rootChildren(state)).toEqual(["button"]);
  });

  it("nowa zmiana czyści przyszłość", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    state = reducer(state, { type: "undo" });
    state = reducer(state, { type: "addComponent", componentType: "text" });
    expect(state.future).toEqual([]);
  });

  it("zaznaczanie nie trafia do historii", () => {
    const before = withPage();
    const after = reducer(before, { type: "select", nodeId: "root" });
    expect(after.past).toHaveLength(before.past.length);
  });

  it("cofanie bez historii nic nie robi", () => {
    const state = initialState(emptyBlueprint());
    expect(reducer(state, { type: "undo" })).toBe(state);
  });

  it("zmiana ustawia dirty, zapis go czyści", () => {
    let state = withPage();
    expect(state.dirty).toBe(true);
    state = reducer(state, { type: "markSaved" });
    expect(state.dirty).toBe(false);
  });

  it("zapis workflow trafia do historii zmian Blueprintu", () => {
    let state = initialState(emptyBlueprint());
    const workflows = [{
      id: "manual_task",
      name: "Zadanie ręczne",
      trigger: { event: "manual" as const },
      steps: [{ type: "set_variable" as const, name: "done", value: true }],
    }];
    state = reducer(state, { type: "setWorkflows", workflows });
    expect(state.blueprint.workflows).toEqual(workflows);
    expect(state.dirty).toBe(true);
    state = reducer(state, { type: "undo" });
    expect(state.blueprint.workflows).toEqual([]);
  });
});

describe("wczytanie Blueprintu", () => {
  it("otwiera pierwszą stronę i czyści historię", () => {
    const blueprint: Blueprint = {
      ...emptyBlueprint("Test"),
      pages: [{ id: "a", title: "A", path: "/", root: { id: "root", type: "page" } }],
    };
    const state = reducer(withPage(), { type: "load", blueprint });
    expect(state.pageId).toBe("a");
    expect(state.past).toEqual([]);
    expect(state.dirty).toBe(false);
  });
});

describe("slugify", () => {
  it("usuwa polskie znaki i spacje", () => {
    expect(slugify("Zgłoszenia serwisowe")).toBe("zgloszenia_serwisowe");
  });

  it("dodaje prefiks, gdy tytuł zaczyna się od cyfry", () => {
    expect(slugify("2026 raport")).toBe("strona_2026_raport");
  });

  it("wynik pasuje do wzorca identyfikatora backendu", () => {
    for (const title of ["Ą", "!!!", "Pulpit", "a b c", "Żółw"]) {
      expect(slugify(title)).toMatch(/^[a-z][a-z0-9_]{0,62}$/);
    }
  });
});
