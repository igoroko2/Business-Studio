import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Entity } from "@business-studio/renderer";
import { DataModelPanel } from "./DataModelPanel";

describe("DataModelPanel analytics indexes", () => {
  it("shows optional index controls and explains automatic indexes", () => {
    const entity: Entity = {
      name: "customer",
      label: "Klient",
      fields: [
        { name: "name", label: "Nazwa", type: "text" },
        { name: "email", label: "E-mail", type: "email", unique: true },
        { name: "tags", label: "Tagi", type: "tags" },
        { name: "notes", label: "Notatki", type: "long_text" },
      ],
    };

    const markup = renderToStaticMarkup(
      <DataModelPanel
        blueprint={{ entities: [entity], pages: [], roles: [], workflows: [] }}
        baselineEntities={[entity]}
        onChange={() => undefined}
      />,
    );

    expect(markup).toContain("Indeks dla filtrów i raportów");
    expect(markup).toContain("Pole unikalne otrzymuje indeks automatycznie.");
    expect(markup).toContain("Indeks nie jest dostępny dla tagów, długiego tekstu ani tekstu dłuższego niż 500 znaków.");
    expect(markup).toContain("Wyłączenie opcji nie usuwa istniejącego indeksu; wymaga on osobnej migracji.");
  });
});
