import { describe, expect, it } from "vitest";

import { buildNavigationTree, findPageForPath } from "./navigation";

const page = (id: string, path: string, options: { parent?: string | null; inMenu?: boolean } = {}) => ({
  id,
  title: id,
  path,
  in_menu: options.inMenu ?? true,
  menu_parent_id: options.parent ?? null,
  root: { id: "root", type: "page" },
});

describe("Runtime navigation", () => {
  it("groups visible child pages while retaining their route metadata", () => {
    const tree = buildNavigationTree([
      page("clients", "/clients"),
      page("orders", "/orders", { parent: "clients" }),
    ]);
    expect(tree).toHaveLength(1);
    expect(tree[0]?.page.id).toBe("clients");
    expect(tree[0]?.children[0]?.page.path).toBe("/orders");
  });

  it("promotes a child when its parent is hidden or unavailable for the role", () => {
    const tree = buildNavigationTree([
      page("clients", "/clients", { inMenu: false }),
      page("orders", "/orders", { parent: "clients" }),
    ]);
    expect(tree.map((node) => node.page.id)).toEqual(["orders"]);
  });

  it("excludes pages explicitly hidden from the menu", () => {
    expect(buildNavigationTree([page("internal", "/internal", { inMenu: false })])).toEqual([]);
  });

  it("breaks malformed menu cycles defensively", () => {
    const tree = buildNavigationTree([
      page("a", "/a", { parent: "b" }),
      page("b", "/b", { parent: "a" }),
    ]);
    expect(tree).toHaveLength(2);
    expect(tree.every((node) => node.children.length === 0)).toBe(true);
  });

  it("resolves a route only from pages returned to the active role", () => {
    const allowedPages = [page("clients", "/clients")];
    expect(findPageForPath(allowedPages, "/clients")?.id).toBe("clients");
    expect(findPageForPath(allowedPages, "/payroll")).toBeUndefined();
  });
});
