import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DEFAULT_APPLICATION_THEME } from "@business-studio/renderer";

import { ThemePanel } from "./ThemePanel";

describe("ThemePanel", () => {
  it("renders real theme controls and a live sample without external fonts or arbitrary CSS", () => {
    const markup = renderToStaticMarkup(<ThemePanel theme={DEFAULT_APPLICATION_THEME} onChange={() => undefined} />);

    expect(markup).toContain("Wygląd aplikacji");
    expect(markup).toContain("Kolor główny aplikacji");
    expect(markup).toContain("Pasek górny");
    expect(markup).toContain("Przykładowa karta");
    expect(markup).not.toContain("url(");
  });
});
