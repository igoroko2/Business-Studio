/**
 * Renderer — zamienia drzewo komponentów z Blueprintu na interfejs.
 *
 * Ten sam Renderer działa w Canvas Buildera i w aplikacji klienta
 * (patrz docs/ARCHITEKTURA.md, punkt 3).
 *
 * Na etapie 1 to szkielet: sprawdzenie drzewa względem rejestru komponentów.
 * Rysowanie w React dochodzi w etapie 3.
 */

import type { ComponentRegistry } from "@business-studio/components";

/** Węzeł drzewa widoku zapisany w Blueprincie. */
export interface ViewNode {
  id: string;
  type: string;
  props?: Record<string, unknown>;
  children?: ViewNode[];
}

export interface TreeProblem {
  nodeId: string;
  message: string;
}

/** Zwraca listę problemów w drzewie: nieznane typy i dzieci w nie-kontenerach. */
export function checkTree(registry: ComponentRegistry, root: ViewNode): TreeProblem[] {
  const problems: TreeProblem[] = [];

  const visit = (node: ViewNode): void => {
    const definition = registry.get(node.type);
    if (!definition) {
      problems.push({ nodeId: node.id, message: `Nieznany typ komponentu "${node.type}".` });
    } else if (!definition.container && node.children && node.children.length > 0) {
      problems.push({
        nodeId: node.id,
        message: `Komponent "${node.type}" nie może zawierać innych komponentów.`,
      });
    }
    node.children?.forEach(visit);
  };

  visit(root);
  return problems;
}
