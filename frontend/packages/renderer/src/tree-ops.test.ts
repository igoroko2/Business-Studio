import { describe, expect, it } from "vitest";

import type { ViewNode } from "./blueprint";
import {
  collectIds,
  findNode,
  findParent,
  insertNode,
  isAncestor,
  moveNode,
  moveSibling,
  nextId,
  removeNode,
  setResponsive,
  setProp,
} from "./tree-ops";

function tree(): ViewNode {
  return {
    id: "root",
    type: "page",
    children: [
      { id: "a", type: "card", children: [{ id: "a1", type: "text" }] },
      { id: "b", type: "button" },
    ],
  };
}

describe("odczyt drzewa", () => {
  it("znajduje węzeł", () => {
    expect(findNode(tree(), "a1")?.type).toBe("text");
    expect(findNode(tree(), "nie-ma")).toBeUndefined();
  });

  it("znajduje rodzica i pozycję", () => {
    const found = findParent(tree(), "b");
    expect(found?.parent.id).toBe("root");
    expect(found?.index).toBe(1);
  });

  it("nie znajduje rodzica korzenia", () => {
    expect(findParent(tree(), "root")).toBeUndefined();
  });

  it("zbiera identyfikatory", () => {
    expect([...collectIds(tree())]).toEqual(["root", "a", "a1", "b"]);
  });

  it("generuje nowy, unikalny identyfikator", () => {
    const root = insertNode(tree(), "root", { id: "table_1", type: "table" });
    expect(nextId(root, "table")).toBe("table_2");
  });
});

describe("zmiany w drzewie", () => {
  it("nie zmienia wejścia", () => {
    const original = tree();
    const copy = JSON.parse(JSON.stringify(original));
    insertNode(original, "a", { id: "x", type: "text" });
    removeNode(original, "b");
    setProp(original, "b", "text", "Nowy");
    expect(original).toEqual(copy);
  });

  it("wstawia węzeł na końcu i na wskazanej pozycji", () => {
    const end = insertNode(tree(), "root", { id: "x", type: "text" });
    expect(end.children?.map((c) => c.id)).toEqual(["a", "b", "x"]);
    const first = insertNode(tree(), "root", { id: "x", type: "text" }, 0);
    expect(first.children?.map((c) => c.id)).toEqual(["x", "a", "b"]);
  });

  it("usuwa węzeł z poddrzewem", () => {
    const result = removeNode(tree(), "a");
    expect(findNode(result, "a")).toBeUndefined();
    expect(findNode(result, "a1")).toBeUndefined();
  });

  it("nie usuwa korzenia", () => {
    const root = tree();
    expect(removeNode(root, "root")).toBe(root);
  });

  it("ustawia i usuwa właściwość", () => {
    const set = setProp(tree(), "b", "text", "Zapisz");
    expect(findNode(set, "b")?.props?.["text"]).toBe("Zapisz");
    const cleared = setProp(set, "b", "text", undefined);
    expect(findNode(cleared, "b")?.props).toEqual({});
  });

  it("ustawia osobne nadpisanie bez zmiany właściwości desktop", () => {
    const root = setResponsive(tree(), "a", { mobile: { direction: "column", columns: 1 } });
    expect(findNode(root, "a")?.props).toBeUndefined();
    expect(findNode(root, "a")?.responsive?.mobile).toEqual({ direction: "column", columns: 1 });
    const cleared = setResponsive(root, "a", undefined);
    expect(findNode(cleared, "a")?.responsive).toBeUndefined();
  });

  it("przesuwa wśród rodzeństwa", () => {
    const down = moveSibling(tree(), "a", 1);
    expect(down.children?.map((c) => c.id)).toEqual(["b", "a"]);
  });

  it("nie przesuwa poza zakres", () => {
    const root = tree();
    expect(moveSibling(root, "a", -1)).toBe(root);
    expect(moveSibling(root, "b", 1)).toBe(root);
  });
});

describe("przenoszenie między rodzicami", () => {
  it("przenosi węzeł", () => {
    const result = moveNode(tree(), "b", "a");
    expect(findParent(result, "b")?.parent.id).toBe("a");
    expect(result.children?.map((c) => c.id)).toEqual(["a"]);
  });

  it("odmawia przeniesienia węzła do własnego potomka", () => {
    const root = tree();
    expect(moveNode(root, "a", "a1")).toBe(root);
  });

  it("odmawia przeniesienia korzenia", () => {
    const root = tree();
    expect(moveNode(root, "root", "a")).toBe(root);
  });

  it("rozpoznaje przodka", () => {
    expect(isAncestor(tree(), "a", "a1")).toBe(true);
    expect(isAncestor(tree(), "b", "a1")).toBe(false);
  });
});
