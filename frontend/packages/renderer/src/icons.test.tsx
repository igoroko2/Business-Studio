import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { AppIcon, type AppIconName } from "./icons";

const iconNames: AppIconName[] = [
  "builder", "data", "workflow", "permissions", "theme",
  "home", "users", "briefcase", "file", "chart", "calendar", "inventory", "settings",
];

describe("shared navigation icons", () => {
  it("renders every Builder and application menu icon as an accessible decorative SVG", () => {
    const markup = renderToStaticMarkup(
      <>{iconNames.map((name) => <AppIcon key={name} name={name} />)}</>,
    );

    expect(markup.match(/<svg\b/g)).toHaveLength(iconNames.length);
    expect(markup).not.toContain("<svg><svg");
    expect(markup.match(/aria-hidden="true"/g)).toHaveLength(iconNames.length);
    expect(markup).toContain("stroke-linecap=\"round\"");
  });
});
