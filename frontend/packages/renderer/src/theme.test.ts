import { describe, expect, it } from "vitest";

import { DEFAULT_APPLICATION_THEME } from "./blueprint";
import { applicationThemeStyle, contrastRatio, resolveApplicationTheme } from "./theme";

describe("application theme safety and contrast", () => {
  it("uses bounded defaults when old or malformed blueprints have no valid theme", () => {
    expect(resolveApplicationTheme()).toEqual(DEFAULT_APPLICATION_THEME);
    expect(resolveApplicationTheme({
      primary_color: "red; background:url(javascript:alert(1))",
      font_family: "remote-font" as never,
      logo_text: "x".repeat(100),
    })).toMatchObject({
      primary_color: DEFAULT_APPLICATION_THEME.primary_color,
      font_family: "system",
      logo_text: "x".repeat(80),
    });
  });

  it("chooses readable foreground for the configured primary color", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21);
    const pale = applicationThemeStyle({ ...DEFAULT_APPLICATION_THEME, primary_color: "#FFFF00" });
    expect(pale["--app-primary-foreground"]).toBe("#000000");
    const dark = applicationThemeStyle({ ...DEFAULT_APPLICATION_THEME, primary_color: "#111111" });
    expect(dark["--app-primary-foreground"]).toBe("#ffffff");
  });
});
