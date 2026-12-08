import type { Page } from "@business-studio/renderer";

export interface NavigationNode {
  page: Page;
  children: NavigationNode[];
}

export function findPageForPath(pages: Page[], path: string): Page | undefined {
  return pages.find((page) => page.path === path);
}

export function buildNavigationTree(pages: Page[]): NavigationNode[] {
  const visiblePages = pages.filter((page) => page.in_menu !== false);
  const nodes = new Map(visiblePages.map((page) => [page.id, { page, children: [] as NavigationNode[] }]));
  const roots: NavigationNode[] = [];

  for (const node of nodes.values()) {
    let parentId = node.page.menu_parent_id ?? null;
    const visited = new Set([node.page.id]);
    let cyclic = false;
    while (parentId) {
      if (visited.has(parentId)) {
        cyclic = true;
        break;
      }
      visited.add(parentId);
      parentId = nodes.get(parentId)?.page.menu_parent_id ?? null;
    }
    const parent = cyclic ? undefined : nodes.get(node.page.menu_parent_id ?? "");
    if (parent) parent.children.push(node);
    else roots.push(node);
  }

  return roots;
}
