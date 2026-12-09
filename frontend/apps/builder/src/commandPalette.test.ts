import { describe, expect, it, vi } from "vitest";

import { commandOptionId, filterBuilderCommands, type BuilderCommand } from "./commandPaletteUtils";

describe("wyszukiwarka poleceń Buildera", () => {
  const commands: BuilderCommand[] = [
    { id: "pages", label: "Otwórz strony", keywords: ["builder", "menu"], run: vi.fn() },
    { id: "validate", label: "Sprawdź Blueprint", detail: "Walidacja", keywords: ["błędy", "publikacja"], run: vi.fn() },
    { id: "preview", label: "Uruchom Live Preview", keywords: ["testy", "runtime"], disabled: true, run: vi.fn() },
  ];

  it("wyszukuje bez rozróżniania polskich znaków i łączy wszystkie słowa zapytania", () => {
    expect(filterBuilderCommands(commands, "sprawdz bledy").map(({ id }) => id)).toEqual(["validate"]);
    expect(filterBuilderCommands(commands, "menu strony").map(({ id }) => id)).toEqual(["pages"]);
  });

  it("zwraca wszystkie polecenia dla pustego zapytania i pustą listę bez dopasowania", () => {
    expect(filterBuilderCommands(commands, " ")).toHaveLength(3);
    expect(filterBuilderCommands(commands, "nieistniejace")).toEqual([]);
  });

  it("tworzy stabilne identyfikatory opcji bez spacji i znaków specjalnych", () => {
    expect(commandOptionId("page /klienci")).toBe("bs-command-option-page--klienci");
  });
});
