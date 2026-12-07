/** Paleta komponentów — lista z katalogu, klik wstawia komponent na stronę. */

import type { ComponentRegistry } from "@business-studio/components";

interface Props {
  registry: ComponentRegistry;
  onAdd: (componentType: string) => void;
  disabled?: boolean;
}

export function Palette({ registry, onAdd, disabled }: Props) {
  return (
    <div className="bs-palette">
      {registry
        .list()
        .filter((c) => c.type !== "page")
        .map((component) => (
          <button
            key={component.type}
            type="button"
            disabled={disabled}
            onClick={() => onAdd(component.type)}
            title={component.container ? "Kontener" : "Komponent"}
          >
            {component.label}
          </button>
        ))}
    </div>
  );
}
