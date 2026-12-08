import { createBuiltinRegistry } from "@business-studio/components";
import { emptyBlueprint, findNode, type Blueprint } from "@business-studio/renderer";
import { describe, expect, it } from "vitest";

import {
  createReducer,
  currentPage,
  initialState,
  isValidPagePath,
  slugify,
  type BuilderState,
} from "./state";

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

  it("odrzuca ścieżki zajęte przez endpointy Studio i Runtime", () => {
    for (const path of ["/api", "/api/klienci", "/healthz", "/docs", "/redoc"]) {
      expect(isValidPagePath(path)).toBe(false);
    }
    expect(isValidPagePath("/klienci/dane")).toBe(true);
  });

  it("kolejne strony dostają unikalne id i ścieżki", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Klienci" });
    expect(state.blueprint.pages.map((p) => p.id)).toEqual(["klienci", "klienci_2"]);
    expect(state.blueprint.pages[1]?.path).toBe("/klienci-2");
  });

  it("zmienia nazwę i widoczność strony w menu jako jedną zmianę historii", () => {
    let state = withPage();
    state = reducer(state, { type: "updatePage", pageId: "klienci", changes: { title: "Baza klientów", in_menu: false } });
    expect(state.blueprint.pages[0]).toMatchObject({ title: "Baza klientów", in_menu: false });
    expect(state.past).toHaveLength(2);
    expect(reducer(state, { type: "undo" }).blueprint.pages[0]).toMatchObject({ title: "Klienci", in_menu: true });
  });

  it("edytuje trasę, ikonę i hierarchię menu dla strony", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, {
      type: "updatePage",
      pageId: "oferty",
      changes: { path: "/sprzedaz/oferty", menu_parent_id: "klienci", menu_icon: "file" },
    });
    expect(state.blueprint.pages[1]).toMatchObject({
      path: "/sprzedaz/oferty",
      menu_parent_id: "klienci",
      menu_icon: "file",
    });
  });

  it("odrzuca nieprawidłowe, powielone ścieżki oraz cykliczne menu", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    expect(reducer(state, { type: "updatePage", pageId: "oferty", changes: { path: "/" } })).toBe(state);
    expect(reducer(state, { type: "updatePage", pageId: "oferty", changes: { path: "/oferty/" } })).toBe(state);
    state = reducer(state, { type: "updatePage", pageId: "klienci", changes: { menu_parent_id: "oferty" } });
    expect(reducer(state, { type: "updatePage", pageId: "oferty", changes: { menu_parent_id: "klienci" } })).toBe(state);
  });

  it("odrzuca pustą nazwę strony", () => {
    const state = withPage();
    expect(reducer(state, { type: "updatePage", pageId: "klienci", changes: { title: "  " } })).toBe(state);
  });

  it("zmienia kolejność stron bez zmiany ich identyfikatorów", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, { type: "movePage", pageId: "oferty", delta: -1 });
    expect(state.blueprint.pages.map((page) => page.id)).toEqual(["oferty", "klienci"]);
    expect(state.pageId).toBe("oferty");
  });

  it("usunięcie bieżącej strony przełącza na pierwszą", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, { type: "removePage", pageId: "oferty" });
    expect(state.pageId).toBe("klienci");
  });

  it("usuwa skasowaną stronę z jawnych list dostępu ról", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, {
      type: "setRoles",
      roles: [{ name: "sprzedawca", label: "Sprzedawca", pages: ["klienci", "oferty"] }],
    });
    state = reducer(state, { type: "removePage", pageId: "oferty" });
    expect(state.blueprint.roles[0]?.pages).toEqual(["klienci"]);
  });

  it("usuwa nadrzędną stronę z hierarchii jej podstron", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, { type: "updatePage", pageId: "oferty", changes: { menu_parent_id: "klienci" } });
    state = reducer(state, { type: "removePage", pageId: "klienci" });
    expect(state.blueprint.pages[0]?.menu_parent_id).toBeNull();
  });

  it("awansuje podstrony do menu głównego po ukryciu rodzica", () => {
    let state = withPage();
    state = reducer(state, { type: "addPage", title: "Oferty" });
    state = reducer(state, { type: "updatePage", pageId: "oferty", changes: { menu_parent_id: "klienci" } });
    state = reducer(state, { type: "updatePage", pageId: "klienci", changes: { in_menu: false } });
    expect(state.blueprint.pages[1]?.menu_parent_id).toBeNull();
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

  it("zapisuje resize jako jedną operację historii", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "container" });
    const nodeId = state.selectedId!;
    const before = state.past.length;
    state = reducer(state, {
      type: "setProps",
      nodeId,
      values: { width_percent: 70, min_height: 240 },
    });
    expect(findNode(currentPage(state)!.root, nodeId)?.props).toMatchObject({
      width_percent: 70,
      min_height: 240,
    });
    expect(state.past).toHaveLength(before + 1);
    expect(reducer(state, { type: "undo" }).blueprint.pages[0]?.root.children?.[0]?.props).not.toHaveProperty("width_percent");
  });

  it("nie przenosi do komponentu, który nie jest kontenerem", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "button" });
    const buttonId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: null });
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const textId = state.selectedId!;
    expect(reducer(state, { type: "moveNode", nodeId: textId, parentId: buttonId })).toBe(state);
  });

  it("przenosi element do wybranego kontenera i zapisuje hierarchię w Blueprint", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "card" });
    const cardId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: null });
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const textId = state.selectedId!;
    state = reducer(state, { type: "moveNode", nodeId: textId, parentId: cardId });
    expect(findNode(currentPage(state)!.root, cardId)?.children?.map((node) => node.id)).toEqual([textId]);
    expect(state.dirty).toBe(true);
  });

  it("duplikuje zagnieżdżone drzewo z nowymi identyfikatorami", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "card" });
    const cardId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "container" });
    const containerId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const textId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: containerId });
    state = reducer(state, { type: "duplicateSelected" });
    const duplicate = findNode(currentPage(state)!.root, state.selectedId!);
    expect(duplicate?.id).not.toBe(containerId);
    expect(duplicate?.children?.[0]?.id).not.toBe(textId);
    expect(duplicate?.children?.[0]?.type).toBe("text");
    expect(findNode(currentPage(state)!.root, cardId)?.children?.map((node) => node.id)).toEqual([
      containerId,
      duplicate?.id,
    ]);
  });

  it("kopiuje i wkleja zagnieżdżone drzewo jako rodzeństwo bez powielania ID", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "container" });
    const sourceId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const childId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: sourceId });
    state = reducer(state, { type: "copySelected" });
    expect(state.clipboard?.nodes[0]?.id).toBe(sourceId);
    state = reducer(state, { type: "pasteCopied" });

    const root = currentPage(state)!.root;
    const nodes = root.children ?? [];
    const pasted = nodes[1];
    expect(nodes).toHaveLength(2);
    expect(pasted?.type).toBe("container");
    expect(pasted?.id).not.toBe(sourceId);
    expect(pasted?.children?.[0]?.id).not.toBe(childId);
    expect(findNode(root, pasted?.children?.[0]?.id ?? "missing")?.type).toBe("text");
    expect(state.selectedIds).toEqual([pasted?.id]);
    expect(state.past).toHaveLength(4);
  });

  it("zaznacza wiele elementów i grupuje rodzeństwo w jeden kontener", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "text" });
    const firstId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "button" });
    const secondId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: firstId });
    state = reducer(state, { type: "select", nodeId: secondId, additive: true });
    expect(state.selectedIds).toEqual([firstId, secondId]);

    const before = state.past.length;
    state = reducer(state, { type: "groupSelected" });
    const group = findNode(currentPage(state)!.root, state.selectedId!);
    expect(group?.type).toBe("container");
    expect(group?.children?.map((node) => node.id)).toEqual([firstId, secondId]);
    expect(state.selectedIds).toEqual([group?.id]);
    expect(state.past).toHaveLength(before + 1);
  });

  it("nie grupuje elementów z różnych rodziców", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "card" });
    const cardId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "text" });
    const nestedId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: cardId });
    state = reducer(state, { type: "select", nodeId: nestedId, additive: true });
    expect(reducer(state, { type: "groupSelected" })).toBe(state);
  });

  it("kopiuje, wkleja i duplikuje wiele wybranych elementów", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "text" });
    const firstId = state.selectedId!;
    state = reducer(state, { type: "addComponent", componentType: "button" });
    const secondId = state.selectedId!;
    state = reducer(state, { type: "select", nodeId: firstId });
    state = reducer(state, { type: "select", nodeId: secondId, additive: true });
    state = reducer(state, { type: "copySelected" });
    expect(state.clipboard?.nodes.map((node) => node.id)).toEqual([firstId, secondId]);
    state = reducer(state, { type: "pasteCopied" });
    expect(currentPage(state)?.root.children?.map((node) => node.type)).toEqual([
      "text", "button", "text", "button",
    ]);
    expect(state.selectedIds).toHaveLength(2);
    expect(new Set(currentPage(state)?.root.children?.map((node) => node.id)).size).toBe(4);
    state = reducer(state, { type: "duplicateSelected" });
    expect(currentPage(state)?.root.children).toHaveLength(6);
    expect(state.selectedIds).toHaveLength(2);
  });
});

describe("motyw aplikacji", () => {
  it("zapisuje ustawienia motywu w Blueprint i obsługuje cofanie", () => {
    let state = initialState(emptyBlueprint());
    state = reducer(state, {
      type: "setTheme",
      theme: { ...state.blueprint.theme!, primary_color: "#008877", navigation: "top" },
    });
    expect(state.blueprint.theme?.primary_color).toBe("#008877");
    expect(state.dirty).toBe(true);
    state = reducer(state, { type: "undo" });
    expect(state.blueprint.theme?.primary_color).toBe("#4F46E5");
    expect(state.blueprint.theme?.navigation).toBe("sidebar");
  });
});

describe("układy responsywne", () => {
  it("zapisuje ustawienia telefonu w Blueprint i obsługuje cofanie", () => {
    let state = reducer(withPage(), { type: "addComponent", componentType: "container" });
    const nodeId = state.selectedId!;
    state = reducer(state, { type: "setResponsive", nodeId, responsive: { mobile: { direction: "column", columns: 1 } } });
    expect(findNode(currentPage(state)!.root, nodeId)?.responsive?.mobile?.columns).toBe(1);
    state = reducer(state, { type: "undo" });
    expect(findNode(currentPage(state)!.root, nodeId)?.responsive).toBeUndefined();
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
        {
          name: "task",
          label: "Zadanie",
          fields: [{ name: "customer_id", label: "Klient", type: "relation", target: "customer" }],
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
      workflows: [{
        id: "customer_changed",
        name: "Aktualizacja klienta",
        trigger: { event: "record.updated", entity: "customer" },
        condition: {
          ref: "trigger.record.name",
          operator: "is_set",
          value: { ref: "trigger.record.name" },
        },
        steps: [
          { type: "set_variable", name: "changedName", value: { ref: "trigger.record.name" } },
          {
            type: "update_record",
            entity: "customer",
            record_id: { ref: "trigger.record.name" },
            values: { name: { ref: "trigger.record.name" } },
          },
          {
            type: "delete_record",
            entity: "customer",
            record_id: { ref: "trigger.record.name" },
          },
          {
            type: "branch",
            condition: { ref: "trigger.record.name", operator: "is_set" },
            then_steps: [{ type: "query_records", entity: "customer", variable: "customers" }],
            else_steps: [{
              type: "for_each",
              items: { ref: "variables.customers" },
              item_variable: "customer",
              steps: [{
                type: "try_catch",
                try_steps: [{
                  type: "create_record",
                  entity: "customer",
                  values: { name: { ref: "trigger.record.name" } },
                }],
                catch_steps: [{
                  type: "integration_call",
                  integration: "audit",
                  payload: { changed_name: { ref: "trigger.record.name" } },
                }],
              }],
            }],
          },
        ],
      }],
    };
    const state = reducer(initialState(blueprint), {
      type: "setEntities",
      entities: [
        {
          name: "client",
          label: "Klient",
          display_field: "display_name",
          fields: [{ name: "display_name", label: "Nazwa", type: "text" }],
        },
        {
          name: "task",
          label: "Zadanie",
          fields: [{ name: "client_id", label: "Klient", type: "relation", target: "client" }],
        },
      ],
    });

    expect(state.blueprint.roles[0]?.permissions?.[0]?.entity).toBe("client");
    expect(state.blueprint.entities[1]?.fields[0]?.target).toBe("client");
    expect(state.blueprint.pages[0]?.root.children?.[0]?.props).toEqual({
      entity: "client",
      columns: ["display_name"],
    });
    expect(state.blueprint.entities[0]?.display_field).toBe("display_name");
    expect(state.blueprint.workflows?.[0]).toEqual({
      ...blueprint.workflows?.[0],
      trigger: { event: "record.updated", entity: "client" },
      condition: {
        ref: "trigger.record.display_name",
        operator: "is_set",
        value: { ref: "trigger.record.display_name" },
      },
      steps: [
        { type: "set_variable", name: "changedName", value: { ref: "trigger.record.display_name" } },
        {
          type: "update_record",
          entity: "client",
          record_id: { ref: "trigger.record.display_name" },
          values: { display_name: { ref: "trigger.record.display_name" } },
        },
        {
          type: "delete_record",
          entity: "client",
          record_id: { ref: "trigger.record.display_name" },
        },
        {
          type: "branch",
          condition: { ref: "trigger.record.display_name", operator: "is_set" },
          then_steps: [{ type: "query_records", entity: "client", variable: "customers" }],
          else_steps: [{
            type: "for_each",
            items: { ref: "variables.customers" },
            item_variable: "customer",
            steps: [{
              type: "try_catch",
              try_steps: [{
                type: "create_record",
                entity: "client",
                values: { display_name: { ref: "trigger.record.display_name" } },
              }],
              catch_steps: [{
                type: "integration_call",
                integration: "audit",
                payload: { changed_name: { ref: "trigger.record.display_name" } },
              }],
            }],
          }],
        },
      ],
    });

    const undone = reducer(state, { type: "undo" });
    expect(undone.blueprint.workflows).toEqual(blueprint.workflows);
    expect(undone.blueprint.entities).toEqual(blueprint.entities);
  });
});

describe("role i uprawnienia", () => {
  it("zapisuje role w Blueprincie i cofa zmianę", () => {
    const state = initialState(emptyBlueprint());
    const roles: Blueprint["roles"] = [{
      name: "operator",
      label: "Operator",
      permissions: [{ entity: "customer", actions: ["read"], scope: "own" }],
      pages: [],
    }];
    const changed = reducer(state, { type: "setRoles", roles });
    expect(changed.blueprint.roles).toEqual(roles);
    expect(changed.dirty).toBe(true);
    expect(reducer(changed, { type: "undo" }).blueprint.roles).toEqual(state.blueprint.roles);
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

  it("spóźniony autosave nie oznacza nowszych zmian jako zapisanych", () => {
    const first = withPage();
    const savedBlueprint = first.blueprint;
    const newer = reducer(first, { type: "addComponent", componentType: "button" });

    const afterSave = reducer(newer, { type: "markSaved", blueprint: savedBlueprint });

    expect(afterSave).toBe(newer);
    expect(afterSave.dirty).toBe(true);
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
