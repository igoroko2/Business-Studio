import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { createBuiltinRegistry } from "@business-studio/components";
import { emptyBlueprint, type Entity, type ViewNode } from "@business-studio/renderer";

import { PropertiesPanel } from "./PropertiesPanel";

const entity: Entity = {
  name: "klient",
  label: "Klient",
  fields: [
    { name: "nazwa", label: "Nazwa", type: "text", required: true },
    { name: "wartosc", label: "Wartość", type: "decimal" },
    { name: "opiekun_id", label: "Opiekun", type: "relation", target: "pracownik" },
  ],
};

describe("PropertiesPanel field picker", () => {
  it("renders search, selected order controls, and relation-aware field names", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const node: ViewNode = {
      id: "table-klienci",
      type: "table",
      props: { entity: "klient", columns: ["wartosc", "nazwa"], filter_field: "deleted_field", sort_field: "wartosc" },
      children: [],
    };

    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('aria-label="Szukaj pól: Kolumny"');
    expect(markup).toContain("Szukaj pola: Pole filtra");
    expect(markup).toContain("Szukaj pola: Sortuj według");
    expect(markup).toContain("deleted_field · Pole nie istnieje");
    expect(markup).toContain("Powiązane pole „deleted_field” już nie istnieje.");
    expect(markup).toContain("Wybrane w tej kolejności");
    expect(markup).toContain('aria-label="Przesuń wartosc w górę"');
    expect(markup).toContain("Opiekun · opiekun_id · Relacja → pracownik");
    expect(markup).toContain("Wybrane: 2 z 3");
  });

  it("warns when a form omits required fields", () => {
    const blueprint = emptyBlueprint();
    blueprint.entities = [entity];
    const node: ViewNode = {
      id: "form-klient",
      type: "form",
      props: { entity: "klient", fields: ["wartosc"] },
      children: [],
    };

    const markup = renderToStaticMarkup(
      <PropertiesPanel
        registry={createBuiltinRegistry()}
        blueprint={blueprint}
        node={node}
        responsiveViewport="desktop"
        onResponsiveChange={() => undefined}
        onChange={() => undefined}
        onChangeMany={() => undefined}
      />,
    );

    expect(markup).toContain('role="tab" aria-selected="true"');
    expect(markup).toContain('role="tabpanel"');
    expect(markup).toContain('aria-label="Sekcje właściwości"');
    expect(markup).toContain("Formularz nie zawiera wymaganych pól: Nazwa.");
    expect(markup).toContain("Zapis rekordu może zostać odrzucony.");
  });
});
