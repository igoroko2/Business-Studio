import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { createBuiltinRegistry } from "@business-studio/components";

import { Palette } from "./Palette";

describe("biblioteka komponentów", () => {
  it("oznacza globalny filtr dat jako komponent danych i blokuje jego duplikat", () => {
    const markup = renderToStaticMarkup(
      <Palette registry={createBuiltinRegistry()} onAdd={() => undefined} disabledComponents={["date_filter"]} />,
    );

    expect(markup).toContain("Zakres dat");
    expect(markup).toContain("Filtruj kategorię komponentów");
    expect(markup).toContain('aria-label="Dodaj Zakres dat"');
    expect(markup).toContain('disabled=""');
    expect(markup).toContain("Na stronie może być tylko jeden taki element.");
  });

  it("pokazuje globalny filtr wyboru jako komponent danych", () => {
    const markup = renderToStaticMarkup(
      <Palette registry={createBuiltinRegistry()} onAdd={() => undefined} />,
    );

    expect(markup).toContain("Filtr wyboru");
    expect(markup).toContain('aria-label="Dodaj Filtr wyboru"');
    expect(markup).toContain("Wspólny filtr wartości wyboru, Tak/Nie lub relacji");
  });

  it("opisuje obsługiwaną akcję przycisku zamiast zapowiadać nieistniejący podetap", () => {
    const markup = renderToStaticMarkup(
      <Palette registry={createBuiltinRegistry()} onAdd={() => undefined} />,
    );

    expect(markup).toContain("Uruchamia aktywny workflow ręczny przypisany w Inspectorze.");
    expect(markup).not.toContain("uruchamianie akcji pojawi się w następnym podetapie");
  });
});
