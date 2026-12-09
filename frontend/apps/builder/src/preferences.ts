<<<<<<< codex/stage-9-module-registry-foundation
export type BuilderMode = "pages" | "data" | "workflows" | "permissions" | "theme" | "modules";
=======
export type BuilderMode = "pages" | "data" | "workflows" | "permissions" | "theme" | "releases";
>>>>>>> main
export type BuilderViewport = "desktop" | "tablet" | "mobile";
export type BuilderTheme = "light" | "dark";

export interface BuilderPreferences {
  mode: BuilderMode;
  viewport: BuilderViewport;
  theme: BuilderTheme;
  canvasZoom: number;
  snapToGrid: boolean;
  leftPanelWidth: number;
  inspectorWidth: number;
  leftPanelCollapsed: boolean;
  inspectorCollapsed: boolean;
}

type StorageLike = Pick<Storage, "getItem" | "setItem">;

const STORAGE_KEY = "business-studio.builder-preferences.v1";
export const DEFAULT_BUILDER_PREFERENCES: BuilderPreferences = {
  mode: "pages",
  viewport: "desktop",
  theme: "light",
  canvasZoom: 100,
  snapToGrid: true,
  leftPanelWidth: 276,
  inspectorWidth: 304,
  leftPanelCollapsed: false,
  inspectorCollapsed: false,
};

function boundedWidth(value: unknown, fallback: number, min: number, max: number): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  return Math.round(Math.min(max, Math.max(min, value)));
}

export function loadBuilderPreferences(storage?: StorageLike): BuilderPreferences {
  try {
    const raw = (storage ?? window.localStorage).getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_BUILDER_PREFERENCES };
    const value = JSON.parse(raw) as Partial<BuilderPreferences>;
    return {
<<<<<<< codex/stage-9-module-registry-foundation
      mode: value.mode === "data" || value.mode === "workflows" || value.mode === "permissions" || value.mode === "theme" || value.mode === "modules" ? value.mode : "pages",
=======
      mode: value.mode === "data" || value.mode === "workflows" || value.mode === "permissions" || value.mode === "theme" || value.mode === "releases" ? value.mode : "pages",
>>>>>>> main
      viewport: value.viewport === "tablet" || value.viewport === "mobile" ? value.viewport : "desktop",
      theme: value.theme === "dark" ? "dark" : "light",
      canvasZoom: boundedWidth(value.canvasZoom, 100, 50, 150),
      snapToGrid: value.snapToGrid !== false,
      leftPanelWidth: boundedWidth(value.leftPanelWidth, 276, 220, 460),
      inspectorWidth: boundedWidth(value.inspectorWidth, 304, 240, 460),
      leftPanelCollapsed: value.leftPanelCollapsed === true,
      inspectorCollapsed: value.inspectorCollapsed === true,
    };
  } catch {
    return { ...DEFAULT_BUILDER_PREFERENCES };
  }
}

export function saveBuilderPreferences(preferences: BuilderPreferences, storage?: StorageLike): void {
  try {
    (storage ?? window.localStorage).setItem(STORAGE_KEY, JSON.stringify(preferences));
  } catch {
    // Builder remains usable when browser storage is disabled or full.
  }
}
