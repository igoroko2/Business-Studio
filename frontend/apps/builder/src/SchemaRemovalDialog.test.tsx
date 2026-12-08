import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SchemaRemovalDialog } from "./SchemaRemovalDialog";
import type { SchemaRemovalPlan } from "./schemaRemoval";

const plan: SchemaRemovalPlan = {
  title: "Usunąć encję z projektu?",
  subject: "Klient",
  summary: "Usunięcie definicji nie kasuje automatycznie tabeli ani rekordów.",
  references: ["Zlecenie · Klient"],
  blockerTitle: "Najpierw zmień lub usuń te pola relacyjne:",
  canConfirm: false,
  confirmLabel: "Usuń encję",
};

describe("SchemaRemovalDialog", () => {
  it("announces the destructive action and disables confirmation while relations remain", () => {
    const markup = renderToStaticMarkup(
      <SchemaRemovalDialog plan={plan} onCancel={() => undefined} onConfirm={() => undefined} />,
    );

    expect(markup).toContain('role="alertdialog"');
    expect(markup).toContain('aria-modal="true"');
    expect(markup).toContain("Usunięcie definicji nie kasuje automatycznie tabeli ani rekordów.");
    expect(markup).toContain("Zlecenie · Klient");
    expect(markup).toContain('disabled=""');
    expect(markup).toContain("Anuluj");
  });
});
