import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { emptyBlueprint, type Blueprint } from "@business-studio/renderer";

import { Builder, Toolbar, ValidationReport } from "./Builder";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { initialState } from "./state";

function blueprintWithPages(): Blueprint {
  const blueprint = emptyBlueprint();
  blueprint.pages = [
    { id: "pulpit", title: "Pulpit", path: "/", root: { id: "pulpit-root", type: "page", children: [] } },
    { id: "klienci", title: "Klienci", path: "/klienci", root: { id: "klienci-root", type: "page", children: [] } },
  ];
  return blueprint;
}

function renderToolbar(overrides: Partial<Parameters<typeof Toolbar>[0]> = {}): string {
  return renderToStaticMarkup(
    <Toolbar
      state={initialState(emptyBlueprint())}
      dispatch={() => undefined}
      checking={false}
      onCheck={() => undefined}
      theme="light"
      onToggleTheme={() => undefined}
      canvasZoom={100}
      snapToGrid
      showZoom
      viewport="desktop"
      showViewport
      onViewportChange={() => undefined}
      onCanvasZoom={() => undefined}
      onToggleSnap={() => undefined}
      onStartPreview={() => undefined}
      previewKey=""
      onPreviewKeyChange={() => undefined}
      onRefreshPreview={() => undefined}
      onStopPreview={() => undefined}
      preview={null}
      previewBusy={false}
      previewMessage={null}
      projects={[]}
      activeProject={null}
      saveStatus="saved"
      saveError={null}
      onOpenCommandPalette={() => undefined}
      onOpenProject={() => undefined}
      onCreateProject={() => undefined}
      onOpenHistory={() => undefined}
      onCreateCopy={() => undefined}
      onExportTemplate={() => undefined}
      onReloadServerVersion={() => undefined}
      onRetrySave={() => undefined}
      {...overrides}
    />,
  );
}

describe("Builder App Shell accessibility", () => {
  it("exposes the Canvas zoom controls as a labelled group", () => {
    // aria-label on a plain div is ignored by assistive technology without a role.
    expect(renderToolbar()).toContain('<div class="bs-zoom-control" role="group" aria-label="Powiększenie Canvas">');
  });

  it("announces the save error detail instead of keeping it only in a hover tooltip", () => {
    const markup = renderToolbar({ saveStatus: "error", saveError: "Serwer odrzucił zapis projektu." });
    expect(markup).toContain('role="status" aria-live="polite">Błąd zapisu</span>');
    expect(markup).toContain('<span class="bs-save-error" role="alert" title="Serwer odrzucił zapis projektu.">Serwer odrzucił zapis projektu.</span>');
    expect(markup).toContain(">Ponów zapis</button>");
  });

  it("labels each page reorder pair as a group in the page list", () => {
    const markup = renderToStaticMarkup(<Builder initial={blueprintWithPages()} />);
    expect(markup).toContain('<div class="bs-page-order" role="group" aria-label="Kolejność strony Pulpit">');
    expect(markup).toContain('aria-current="page"');
    expect(markup).toMatch(/aria-label="Przenieś stronę Pulpit wyżej"[^>]*disabled=""/);
  });

  it("keeps a focusable skip-link target in the Builder canvas", () => {
    const markup = renderToStaticMarkup(<Builder initial={blueprintWithPages()} />);
    expect(markup).toContain('<a class="bs-skip-link" href="#bs-main-content">');
    expect(markup).toMatch(/<main id="bs-main-content"[^>]*aria-label="Canvas"[^>]*tabindex="-1"/);
  });

  it("keeps the skip-link target focusable in the connections empty state", () => {
    const markup = renderToStaticMarkup(<ConnectionsPanel projectId={null} projectName={null} />);
    expect(markup).toMatch(/<main class="bs-connections" id="bs-main-content" tabindex="-1">/);
  });
});

describe("pre-publish validation report", () => {
  const valid = { valid: true, publishable: true, problems: [] };

  it("confirms a Blueprint that was checked and has not changed since", () => {
    const markup = renderToStaticMarkup(<ValidationReport result={valid} />);
    expect(markup).toContain("Blueprint jest poprawny i gotowy do publikacji.");
    expect(markup).toContain('role="status"');
  });

  it("does not report an edited Blueprint as ready to publish", () => {
    const markup = renderToStaticMarkup(<ValidationReport result={valid} stale />);
    expect(markup).not.toContain("gotowy do publikacji");
    expect(markup).toContain("Projekt zmienił się od ostatniego sprawdzenia.");
  });

  it("hides stale errors too, so fixed problems are not shown as current", () => {
    const failed = {
      valid: false,
      publishable: false,
      problems: [{ severity: "error" as const, where: "pages[0]", message: "Komponent 'form' wymaga wskazania encji." }],
    };
    expect(renderToStaticMarkup(<ValidationReport result={failed} />)).toContain("Błędy do poprawienia:");
    const stale = renderToStaticMarkup(<ValidationReport result={failed} stale />);
    expect(stale).not.toContain("wymaga wskazania encji");
    expect(stale).toContain("Uruchom „Sprawdź Blueprint” ponownie");
  });
});
