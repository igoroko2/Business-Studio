/**
 * Sprawdzanie drzewa widoku względem rejestru komponentów.
 * Szybka kontrola po stronie przeglądarki; pełną walidację robi backend.
 */

import type { ComponentRegistry } from "@business-studio/components";

import type { ViewNode } from "./blueprint";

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
