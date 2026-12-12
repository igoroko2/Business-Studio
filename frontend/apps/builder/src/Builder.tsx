/**
 * Builder UI — główny panel: menu stron i palety, Canvas z podglądem,
 * panel właściwości. Canvas używa tego samego Renderera co aplikacja klienta.
 */

import { createBuiltinRegistry } from "@business-studio/components";
import {
  AppIcon,
  emptyBlueprint,
  applicationThemeStyle,
  findNode,
  findParent,
  RenderView,
  SampleDataSource,
  PAGE_MENU_ICONS,
  type ApplicationTheme,
  type Blueprint,
  type PageMenuIcon,
} from "@business-studio/renderer";
import { useEffect, useMemo, useReducer, useRef, useState } from "react";

import { validateBlueprint, type ValidationResult } from "./api";
import { Palette } from "./Palette";
import { DataModelPanel } from "./DataModelPanel";
import { WorkflowPanel } from "./WorkflowPanel";
import { RolesPanel } from "./RolesPanel";
import { ThemePanel } from "./ThemePanel";
import { ModuleCatalogPanel } from "./ModuleCatalogPanel";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { TemplateLibraryDialog } from "./TemplateLibraryDialog";
import { TemplateExportDialog } from "./TemplateExportDialog";
import { TemplateImportDialog } from "./TemplateImportDialog";
import {
  createProjectFromImportedTemplate,
  createProjectFromTemplate,
  createProjectFromTemplatePackage,
  exportProjectTemplate as exportProjectTemplatePackage,
  type PortableTemplatePackage,
  type TemplatePackageExportResponse,
} from "./templates";
import {
  configureModule as configureModuleInProject,
  detachModule as detachModuleFromProject,
  installModule as installModuleToProject,
  setModuleActivation as setModuleActivationInProject,
  upgradeModule as upgradeModuleInProject,
  type ModuleInstallConfiguration,
} from "./modules";
import { ReleasePanel } from "./ReleasePanel";
import { PropertiesPanel } from "./PropertiesPanel";
import { ProjectHistoryDialog } from "./ProjectHistoryDialog";
import { CommandPalette } from "./CommandPalette";
import type { BuilderCommand } from "./commandPaletteUtils";
import {
  canSetPageMenuParent,
  createReducer,
  currentPage,
  initialState,
  isValidPagePath,
  isReservedPagePath,
  type BuilderState,
} from "./state";
import { isLayerLocked, loadLayerState, omitHiddenLayers, saveLayerState } from "./layers";
import {
  loadBuilderPreferences,
  saveBuilderPreferences,
  type BuilderMode,
  type BuilderPreferences,
  type BuilderViewport,
} from "./preferences";
import { TreePanel } from "./TreePanel";
import {
  createProject as createSavedProject,
  getProject,
  listProjectRevisions,
  listProjects,
  ProjectRequestError,
  restoreProjectRevision,
  saveProject,
  type ProjectRevision,
  type ProjectSummary,
} from "./projects";

const registry = createBuiltinRegistry();
const reducer = createReducer(registry);

function containsComponentType(root: import("@business-studio/renderer").ViewNode, type: string): boolean {
  return root.type === type || (root.children ?? []).some((child) => containsComponentType(child, type));
}

export function Builder({ initial }: { initial?: Blueprint }) {
  const [state, dispatch] = useReducer(reducer, initial ?? emptyBlueprint(), initialState);
  const [baselineEntities, setBaselineEntities] = useState(initial?.entities ?? []);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [activeProject, setActiveProject] = useState<ProjectSummary | null>(null);
  const [workspaceLoading, setWorkspaceLoading] = useState(!initial);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  // Set only when the start-up read of the project list failed, so the start screen can
  // offer a retry instead of looking like an empty workspace.
  const [workspaceLoadFailed, setWorkspaceLoadFailed] = useState(false);
  const [workspaceLoadAttempt, setWorkspaceLoadAttempt] = useState(0);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveStatus, setSaveStatus] = useState<"loading" | "saved" | "dirty" | "saving" | "error" | "conflict">(
    initial ? "saved" : "loading",
  );
  const [showCreateProject, setShowCreateProject] = useState(false);
  const [showTemplateLibrary, setShowTemplateLibrary] = useState(false);
  const [showTemplateImport, setShowTemplateImport] = useState(false);
  const [showTemplateExport, setShowTemplateExport] = useState(false);
  const [showCommandPalette, setShowCommandPalette] = useState(false);
  const [showProjectHistory, setShowProjectHistory] = useState(false);
  const [historyProject, setHistoryProject] = useState<ProjectSummary | null>(null);
  const [projectRevisions, setProjectRevisions] = useState<ProjectRevision[] | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyLoadingMore, setHistoryLoadingMore] = useState(false);
  const [historyHasMore, setHistoryHasMore] = useState(false);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [newProjectName, setNewProjectName] = useState("");
  const [copyCurrentProject, setCopyCurrentProject] = useState(false);
  // The result is kept together with the Blueprint it describes, so an edit made after the
  // check can never leave "gotowy do publikacji" on screen for a different Blueprint.
  const [validation, setValidation] = useState<{ result: ValidationResult; snapshot: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const [preferences, setPreferences] = useState<BuilderPreferences>(loadBuilderPreferences);
  const mode = preferences.mode;
  const [previewKey, setPreviewKey] = useState("");
  const [connectionAccessKey, setConnectionAccessKey] = useState("");
  const [preview, setPreview] = useState<{ id: string; url: string } | null>(null);
  const [previewBlueprintSnapshot, setPreviewBlueprintSnapshot] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewMessage, setPreviewMessage] = useState<string | null>(null);
  const [deploymentKey, setDeploymentKey] = useState("");
  const [canvasMenu, setCanvasMenu] = useState<{ x: number; y: number } | null>(null);
  const [layerRevision, setLayerRevision] = useState(0);
  const activeProjectRef = useRef<ProjectSummary | null>(null);
  const stateRef = useRef(state);
  const canvasMenuRef = useRef<HTMLDivElement | null>(null);
  const revisionsRef = useRef(new Map<string, number>());
  const saveQueueRef = useRef<Promise<void>>(Promise.resolve());
  const saveTimerRef = useRef<number | null>(null);
  const moduleInstallConflictRef = useRef(false);
  const connectionProjectIdRef = useRef<string | null>(activeProject?.id ?? null);

  activeProjectRef.current = activeProject;
  stateRef.current = state;

  useEffect(() => {
    const projectId = activeProject?.id ?? null;
    if (connectionProjectIdRef.current !== projectId) {
      connectionProjectIdRef.current = projectId;
      setConnectionAccessKey("");
    }
  }, [activeProject?.id]);

  const page = currentPage(state);
  const layerProjectId = activeProject?.id ?? "scratch";
  const layerState = useMemo(() => {
    try {
      return loadLayerState(layerProjectId, page?.id ?? null, typeof window === "undefined" ? undefined : window.localStorage);
    } catch {
      return { hiddenIds: [], lockedIds: [] };
    }
  }, [layerProjectId, page?.id, layerRevision]);
  const lockedLayerIds = useMemo(() => new Set(layerState.lockedIds), [layerState.lockedIds]);
  const hiddenLayerIds = useMemo(() => new Set(layerState.hiddenIds), [layerState.hiddenIds]);
  const isNodeLocked = (nodeId: string) => Boolean(page && isLayerLocked(page.root, nodeId, lockedLayerIds));
  const hasLockedSelection = state.selectedIds.some(isNodeLocked);
  const editorRoot = page ? omitHiddenLayers(page.root, hiddenLayerIds) : null;

  function toggleLayerFlag(kind: "hiddenIds" | "lockedIds", nodeId: string) {
    const current = layerState[kind];
    const next = current.includes(nodeId) ? current.filter((id) => id !== nodeId) : [...current, nodeId];
    const updated = { ...layerState, [kind]: next };
    saveLayerState(layerProjectId, page?.id ?? null, updated, typeof window === "undefined" ? undefined : window.localStorage);
    setLayerRevision((revision) => revision + 1);
  }

  useEffect(() => {
    const timer = window.setTimeout(() => saveBuilderPreferences(preferences), 200);
    return () => window.clearTimeout(timer);
  }, [preferences]);

  function updatePreferences(update: Partial<BuilderPreferences>) {
    setPreferences((current) => ({ ...current, ...update }));
  }

  useEffect(() => {
    if (initial) return;
    let cancelled = false;
    setWorkspaceLoading(true);
    setWorkspaceError(null);
    setWorkspaceLoadFailed(false);
    void listProjects()
      .then(async (available) => {
        if (cancelled) return;
        setProjects(available);
        if (available.length === 0) {
          setWorkspaceLoading(false);
          setSaveStatus("saved");
          return;
        }
        const project = await getProject(available[0]!.id);
        if (cancelled) return;
        revisionsRef.current.set(project.project.id, project.project.revision);
        activeProjectRef.current = project.project;
        setActiveProject(project.project);
        setBaselineEntities(project.blueprint.entities);
        dispatch({ type: "load", blueprint: project.blueprint });
        setSaveStatus("saved");
        setWorkspaceLoading(false);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setWorkspaceError(error instanceof Error ? error.message : String(error));
        setWorkspaceLoadFailed(true);
        setSaveStatus("error");
        setWorkspaceLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initial, workspaceLoadAttempt]);

  function queueSave(projectId: string, snapshot: Blueprint): Promise<void> {
    const task = saveQueueRef.current.then(async () => {
      const expectedRevision = revisionsRef.current.get(projectId);
      if (expectedRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
      if (activeProjectRef.current?.id === projectId) setSaveStatus("saving");
      const saved = await saveProject(projectId, snapshot, expectedRevision);
      revisionsRef.current.set(projectId, saved.project.revision);
      setProjects((current) =>
        current.map((project) => (project.id === projectId ? saved.project : project)),
      );
      if (activeProjectRef.current?.id === projectId) {
        activeProjectRef.current = saved.project;
        setActiveProject(saved.project);
        if (stateRef.current.blueprint === snapshot) {
          dispatch({ type: "markSaved", blueprint: snapshot });
          setSaveError(null);
          setSaveStatus("saved");
        } else {
          setSaveStatus("dirty");
        }
      }
    });
    saveQueueRef.current = task.then(
      () => undefined,
      () => undefined,
    );
    return task.catch((error: unknown) => {
      if (activeProjectRef.current?.id === projectId) {
        if (error instanceof ProjectRequestError && error.status === 409) {
          setSaveStatus("conflict");
          setSaveError(
            error.currentRevision
              ? `Projekt ma już wersję ${error.currentRevision}. Twoje zmiany pozostały w edytorze.`
              : "Projekt zmienił się na serwerze. Twoje zmiany pozostały w edytorze.",
          );
        } else {
          setSaveStatus("error");
          setSaveError(error instanceof Error ? error.message : String(error));
        }
      }
      throw error;
    });
  }

  useEffect(() => {
    if (!activeProject || !state.dirty || moduleInstallConflictRef.current) return;
    const projectId = activeProject.id;
    const snapshot = state.blueprint;
    setSaveStatus("dirty");
    const timer = window.setTimeout(() => {
      saveTimerRef.current = null;
      void queueSave(projectId, snapshot).catch(() => undefined);
    }, 700);
    saveTimerRef.current = timer;
    return () => {
      window.clearTimeout(timer);
      if (saveTimerRef.current === timer) saveTimerRef.current = null;
    };
  }, [activeProject?.id, state.blueprint, state.dirty]);

  useEffect(() => {
    if (canvasMenu) canvasMenuRef.current?.querySelector("button")?.focus();
  }, [canvasMenu]);

  useEffect(() => {
    if (!canvasMenu) return;
    const closeOutside = (event: PointerEvent) => {
      const target = event.target;
      if (target instanceof Node && !canvasMenuRef.current?.contains(target)) setCanvasMenu(null);
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [canvasMenu]);

  useEffect(() => {
    function onShortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setShowCommandPalette((open) => !open);
        return;
      }
      if (event.key === "Escape" && showCommandPalette) {
        event.preventDefault();
        setShowCommandPalette(false);
        return;
      }
      if (event.key === "Escape" && canvasMenu) {
        event.preventDefault();
        setCanvasMenu(null);
        return;
      }
      if (!(event.ctrlKey || event.metaKey)) return;
      const target = event.target;
      if (target instanceof HTMLElement && target.closest("input, textarea, select, [contenteditable='true']")) return;
      const key = event.key.toLowerCase();
      if (key === "z" && event.shiftKey || key === "y") {
        event.preventDefault();
        if (state.future.length > 0) dispatch({ type: "redo" });
      } else if (key === "z") {
        event.preventDefault();
        if (state.past.length > 0) dispatch({ type: "undo" });
      } else if (key === "d" && mode === "pages" && state.selectedId && !hasLockedSelection) {
        event.preventDefault();
        dispatch({ type: "duplicateSelected" });
      } else if (key === "c" && mode === "pages" && state.selectedId) {
        event.preventDefault();
        dispatch({ type: "copySelected" });
      } else if (key === "v" && mode === "pages" && state.clipboard) {
        event.preventDefault();
        dispatch({ type: "pasteCopied" });
      } else if ((key === "delete" || key === "backspace") && mode === "pages" && state.selectedId && !hasLockedSelection) {
        event.preventDefault();
        dispatch({ type: "removeSelected" });
      }
    }
    window.addEventListener("keydown", onShortcut);
    return () => window.removeEventListener("keydown", onShortcut);
  }, [canvasMenu, hasLockedSelection, layerRevision, mode, page?.id, showCommandPalette, state.clipboard, state.future.length, state.past.length, state.selectedId]);

  const selectedNode = page && state.selectedId ? findNode(page.root, state.selectedId) : null;
  const selectedLocations = page ? state.selectedIds.map((id) => findParent(page.root, id)) : [];
  const canGroupSelected = selectedLocations.length > 1 && !hasLockedSelection &&
    selectedLocations.every((location) => location !== undefined) &&
    new Set(selectedLocations.map((location) => location?.parent.id)).size === 1;
  const data = useMemo(() => new SampleDataSource(state.blueprint.entities), [state.blueprint.entities]);
  const currentBlueprintSnapshot = useMemo(() => JSON.stringify(state.blueprint), [state.blueprint]);
  const previewIsCurrent = Boolean(preview && previewBlueprintSnapshot === currentBlueprintSnapshot);

  async function check() {
    setChecking(true);
    const blueprint = state.blueprint;
    const snapshot = JSON.stringify(blueprint);
    try {
      setValidation({ result: await validateBlueprint(blueprint), snapshot });
    } catch (error) {
      setValidation({
        result: {
          valid: false,
          publishable: false,
          problems: [{ severity: "error", where: "(sieć)", message: String(error) }],
        },
        snapshot,
      });
    } finally {
      setChecking(false);
    }
  }

  async function startPreview() {
    const key = previewKey.trim();
    if (!key) {
      setPreviewMessage("Wprowadź klucz API Live Preview.");
      return;
    }
    const snapshot = JSON.stringify(state.blueprint);
    setPreviewKey(key);
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const projectQuery = activeProject?.id
        ? `?project_id=${encodeURIComponent(activeProject.id)}`
        : "";
      const response = await fetch(`/api/previews${projectQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Preview-Key": key },
        body: snapshot,
      });
      const result = await previewResponse(response);
      setPreview({ id: result.id, url: result.preview_url });
      setPreviewBlueprintSnapshot(snapshot);
      setPreviewMessage(`Podgląd działa na porcie ${result.port}.`);
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function refreshPreview() {
    if (!preview) return;
    const snapshot = JSON.stringify(state.blueprint);
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const projectQuery = activeProject?.id
        ? `?project_id=${encodeURIComponent(activeProject.id)}`
        : "";
      const response = await fetch(`/api/previews/${encodeURIComponent(preview.id)}/refresh${projectQuery}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Preview-Key": previewKey },
        body: snapshot,
      });
      const result = await previewResponse(response);
      setPreview({ id: result.id, url: result.preview_url });
      setPreviewBlueprintSnapshot(snapshot);
      setPreviewMessage(`Podgląd odświeżono na porcie ${result.port}.`);
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function stopPreview() {
    if (!preview) return;
    setPreviewBusy(true);
    setPreviewMessage(null);
    try {
      const response = await fetch(`/api/previews/${encodeURIComponent(preview.id)}`, {
        method: "DELETE",
        headers: { "X-Studio-Preview-Key": previewKey },
      });
      if (!response.ok) throw new Error(await previewError(response));
      setPreview(null);
      setPreviewBlueprintSnapshot(null);
      setPreviewMessage("Podgląd został zatrzymany.");
    } catch (error) {
      setPreviewMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setPreviewBusy(false);
    }
  }

  async function openProject(projectId: string) {
    if (!projectId || projectId === activeProjectRef.current?.id) return;
    if (moduleInstallConflictRef.current) {
      setWorkspaceError("Najpierw wczytaj wersję serwera i rozwiąż lokalne zmiany po instalacji modułu.");
      return;
    }
    setWorkspaceError(null);
    try {
      const currentProject = activeProjectRef.current;
      if (currentProject && stateRef.current.dirty) {
        await queueSave(currentProject.id, stateRef.current.blueprint);
      }
      const opened = await getProject(projectId);
      revisionsRef.current.set(opened.project.id, opened.project.revision);
      activeProjectRef.current = opened.project;
      setActiveProject(opened.project);
      setBaselineEntities(opened.blueprint.entities);
      dispatch({ type: "load", blueprint: opened.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
      setWorkspaceLoadFailed(false);
    } catch (error) {
      setWorkspaceError(error instanceof Error ? error.message : String(error));
    }
  }

  // Creating another project replaces the editor state and cancels the debounced
  // autosave of the current one. Save its pending edits first, as switching projects
  // does, so an edit made just before "Utwórz projekt" is not lost.
  async function saveActiveProjectBeforeLeaving(): Promise<void> {
    const currentProject = activeProjectRef.current;
    if (!currentProject || !stateRef.current.dirty) return;
    if (moduleInstallConflictRef.current) {
      throw new Error("Najpierw wczytaj wersję serwera i rozwiąż lokalne zmiany po instalacji modułu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    await queueSave(currentProject.id, stateRef.current.blueprint);
  }

  function beginCreateProject(copyCurrent = false) {
    setCopyCurrentProject(copyCurrent);
    const baseName = activeProjectRef.current?.name ?? stateRef.current.blueprint.meta.name;
    setNewProjectName(copyCurrent ? `${baseName} — kopia` : "Nowa aplikacja");
    setShowCreateProject(true);
  }

  async function submitCreateProject() {
    const name = newProjectName.trim();
    if (!name) return;
    setWorkspaceError(null);
    setWorkspaceLoading(true);
    const source = copyCurrentProject ? stateRef.current.blueprint : emptyBlueprint(name);
    const blueprint: Blueprint = {
      ...source,
      meta: { ...source.meta, name },
    };
    try {
      await saveActiveProjectBeforeLeaving();
      const created = await createSavedProject(blueprint);
      revisionsRef.current.set(created.project.id, created.project.revision);
      activeProjectRef.current = created.project;
      setProjects((current) => [
        created.project,
        ...current.filter((project) => project.id !== created.project.id),
      ]);
      setActiveProject(created.project);
      setBaselineEntities(created.blueprint.entities);
      dispatch({ type: "load", blueprint: created.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
      setShowCreateProject(false);
    } catch (error) {
      setWorkspaceError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorkspaceLoading(false);
    }
  }

  async function submitCreateTemplate(templateId: string, version: string, projectName: string) {
    setWorkspaceError(null);
    try {
      await saveActiveProjectBeforeLeaving();
      const created = await createProjectFromTemplate(templateId, version, projectName);
      revisionsRef.current.set(created.project.id, created.project.revision);
      activeProjectRef.current = created.project;
      setProjects((current) => [
        created.project,
        ...current.filter((project) => project.id !== created.project.id),
      ]);
      setActiveProject(created.project);
      setBaselineEntities(created.blueprint.entities);
      dispatch({ type: "load", blueprint: created.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
      setShowTemplateLibrary(false);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setWorkspaceError(message);
      throw new Error(message);
    }
  }

  async function submitCreateImportedTemplate(templateId: string, projectName: string) {
    setWorkspaceError(null);
    try {
      await saveActiveProjectBeforeLeaving();
      const created = await createProjectFromImportedTemplate(templateId, projectName);
      revisionsRef.current.set(created.project.id, created.project.revision);
      activeProjectRef.current = created.project;
      setProjects((current) => [
        created.project,
        ...current.filter((project) => project.id !== created.project.id),
      ]);
      setActiveProject(created.project);
      setBaselineEntities(created.blueprint.entities);
      dispatch({ type: "load", blueprint: created.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
      setShowTemplateLibrary(false);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setWorkspaceError(message);
      throw new Error(message);
    }
  }

  async function submitImportTemplate(projectName: string, templatePackage: PortableTemplatePackage) {
    await saveActiveProjectBeforeLeaving();
    const created = await createProjectFromTemplatePackage(projectName, templatePackage);
    revisionsRef.current.set(created.project.id, created.project.revision);
    activeProjectRef.current = created.project;
    setProjects((current) => [
      created.project,
      ...current.filter((project) => project.id !== created.project.id),
    ]);
    setActiveProject(created.project);
    setBaselineEntities(created.blueprint.entities);
    dispatch({ type: "load", blueprint: created.blueprint });
    setSaveError(null);
    setSaveStatus("saved");
    setShowTemplateImport(false);
    return created;
  }

  async function exportActiveTemplate(name: string, description: string): Promise<TemplatePackageExportResponse> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw zapisz projekt, który chcesz wyeksportować.");
    if (moduleInstallConflictRef.current) {
      throw new Error("Najpierw rozwiąż konflikt lokalnych zmian po instalacji modułu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    await saveQueueRef.current;
    if (stateRef.current.dirty) {
      await queueSave(project.id, stateRef.current.blueprint);
      await saveQueueRef.current;
    }
    return exportProjectTemplatePackage(project.id, name, description);
  }

  async function reloadServerVersion() {
    const currentProject = activeProjectRef.current;
    if (!currentProject) return;
    const confirmed = window.confirm(
      "Odrzucić niezapisane zmiany w edytorze i wczytać najnowszą wersję z serwera?",
    );
    if (!confirmed) return;
    try {
      const latest = await getProject(currentProject.id);
      moduleInstallConflictRef.current = false;
      revisionsRef.current.set(latest.project.id, latest.project.revision);
      activeProjectRef.current = latest.project;
      setActiveProject(latest.project);
      setBaselineEntities(latest.blueprint.entities);
      dispatch({ type: "load", blueprint: latest.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : String(error));
      setSaveStatus("error");
    }
  }

  async function retryCurrentSave() {
    const project = activeProjectRef.current;
    if (!project) return;
    if (moduleInstallConflictRef.current) return;
    try {
      await queueSave(project.id, stateRef.current.blueprint);
    } catch {
      // The toolbar keeps the actionable error visible.
    }
  }

  async function installProjectModule(
    moduleId: string,
    version: string,
    configuration: ModuleInstallConfiguration,
  ): Promise<boolean> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw utwórz lub otwórz zapisany projekt.");
    if (saveStatus === "conflict") {
      throw new Error("Najpierw rozwiąż konflikt wersji projektu.");
    }

    // Flush the current editor snapshot first, so module installation cannot drop unsaved edits.
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const snapshot = stateRef.current.blueprint;
    await queueSave(project.id, snapshot);
    if (activeProjectRef.current?.id !== project.id) {
      throw new Error("Zmieniono aktywny projekt. Otwórz ponownie właściwy projekt i powtórz instalację.");
    }
    if (stateRef.current.blueprint !== snapshot) {
      throw new Error("Projekt zmienił się podczas zapisu. Ponów instalację po zapisaniu nowych zmian.");
    }
    const expectedRevision = revisionsRef.current.get(project.id);
    if (expectedRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
    const saved = await installModuleToProject(
      project.id,
      moduleId,
      version,
      expectedRevision,
      configuration,
    );
    revisionsRef.current.set(saved.project.id, saved.project.revision);
    setProjects((current) =>
      current.map((item) => (item.id === saved.project.id ? saved.project : item)),
    );
    if (activeProjectRef.current?.id === project.id) {
      activeProjectRef.current = saved.project;
      setActiveProject(saved.project);
      if (stateRef.current.blueprint === snapshot) {
        setBaselineEntities(saved.blueprint.entities);
        dispatch({ type: "load", blueprint: saved.blueprint });
        setSaveError(null);
        setSaveStatus("saved");
      } else {
        moduleInstallConflictRef.current = true;
        if (saveTimerRef.current !== null) {
          window.clearTimeout(saveTimerRef.current);
          saveTimerRef.current = null;
        }
        setSaveError(
          "Moduł zapisano na serwerze, ale edytor zmienił się podczas instalacji. Zapis zmian został wstrzymany; wczytaj wersję serwera i ponownie zastosuj lokalne edycje.",
        );
        setSaveStatus("conflict");
      }
    }
    return saved.installed;
  }

  async function upgradeProjectModule(
    moduleId: string,
    version: string,
    reviewedRevision: number,
  ): Promise<void> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw utwórz lub otwórz zapisany projekt.");
    if (saveStatus === "conflict") {
      throw new Error("Najpierw rozwiąż konflikt wersji projektu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const snapshot = stateRef.current.blueprint;
    await queueSave(project.id, snapshot);
    if (activeProjectRef.current?.id !== project.id) {
      throw new Error("Zmieniono aktywny projekt. Otwórz ponownie właściwy projekt.");
    }
    if (stateRef.current.blueprint !== snapshot) {
      throw new Error("Projekt zmienił się podczas zapisu. Zapisz zmiany i ponownie sprawdź plan aktualizacji.");
    }
    const currentRevision = revisionsRef.current.get(project.id);
    if (currentRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
    if (currentRevision !== reviewedRevision) {
      throw new Error("Projekt zmienił się od przygotowania planu. Sprawdź plan aktualizacji ponownie.");
    }
    const saved = await upgradeModuleInProject(project.id, moduleId, version, reviewedRevision);
    revisionsRef.current.set(saved.project.id, saved.project.revision);
    setProjects((current) =>
      current.map((item) => (item.id === saved.project.id ? saved.project : item)),
    );
    if (activeProjectRef.current?.id === project.id) {
      activeProjectRef.current = saved.project;
      setActiveProject(saved.project);
      if (stateRef.current.blueprint === snapshot) {
        setBaselineEntities(saved.blueprint.entities);
        dispatch({ type: "load", blueprint: saved.blueprint });
        setSaveError(null);
        setSaveStatus("saved");
      } else {
        moduleInstallConflictRef.current = true;
        if (saveTimerRef.current !== null) {
          window.clearTimeout(saveTimerRef.current);
          saveTimerRef.current = null;
        }
        setSaveError(
          "Moduł zaktualizowano na serwerze, ale edytor zmienił się podczas operacji. Zapis wstrzymano; wczytaj wersję serwera i ponownie zastosuj lokalne edycje.",
        );
        setSaveStatus("conflict");
      }
    }
  }

  async function configureProjectModule(
    moduleId: string,
    configuration: Record<string, string | number | boolean | null>,
    _reviewedRevision: number,
  ): Promise<void> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw utwórz lub otwórz zapisany projekt.");
    if (saveStatus === "conflict" || moduleInstallConflictRef.current) {
      throw new Error("Najpierw rozwiąż konflikt wersji projektu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const snapshot = stateRef.current.blueprint;
    await queueSave(project.id, snapshot);
    if (activeProjectRef.current?.id !== project.id || stateRef.current.blueprint !== snapshot) {
      throw new Error("Projekt zmienił się podczas zapisu. Ponów konfigurację po zapisaniu zmian.");
    }
    const expectedRevision = revisionsRef.current.get(project.id);
    if (expectedRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
    const saved = await configureModuleInProject(
      project.id,
      moduleId,
      expectedRevision,
      configuration,
    );
    revisionsRef.current.set(saved.project.id, saved.project.revision);
    setProjects((current) =>
      current.map((item) => (item.id === saved.project.id ? saved.project : item)),
    );
    if (activeProjectRef.current?.id === project.id) {
      activeProjectRef.current = saved.project;
      setActiveProject(saved.project);
      if (stateRef.current.blueprint === snapshot) {
        setBaselineEntities(saved.blueprint.entities);
        dispatch({ type: "load", blueprint: saved.blueprint });
        setSaveError(null);
        setSaveStatus("saved");
      } else {
        moduleInstallConflictRef.current = true;
        if (saveTimerRef.current !== null) {
          window.clearTimeout(saveTimerRef.current);
          saveTimerRef.current = null;
        }
        setSaveError(
          "Konfigurację zapisano na serwerze, ale edytor zmienił się podczas operacji. Zapis wstrzymano; wczytaj wersję serwera i ponownie zastosuj lokalne zmiany.",
        );
        setSaveStatus("conflict");
      }
    }
  }

  async function activateProjectModule(
    moduleId: string,
    enabled: boolean,
    reviewedRevision: number,
  ): Promise<void> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw utwórz lub otwórz zapisany projekt.");
    if (saveStatus === "conflict" || moduleInstallConflictRef.current) {
      throw new Error("Najpierw rozwiąż konflikt wersji projektu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const snapshot = stateRef.current.blueprint;
    await queueSave(project.id, snapshot);
    if (activeProjectRef.current?.id !== project.id || stateRef.current.blueprint !== snapshot) {
      throw new Error("Projekt zmienił się podczas zapisu. Sprawdź plan zmiany modułu ponownie.");
    }
    const expectedRevision = revisionsRef.current.get(project.id);
    if (expectedRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
    if (expectedRevision !== reviewedRevision) {
      throw new Error("Projekt zmienił się od przygotowania planu. Sprawdź plan ponownie.");
    }
    const saved = await setModuleActivationInProject(
      project.id,
      moduleId,
      enabled,
      reviewedRevision,
    );
    revisionsRef.current.set(saved.project.id, saved.project.revision);
    setProjects((current) =>
      current.map((item) => (item.id === saved.project.id ? saved.project : item)),
    );
    if (activeProjectRef.current?.id === project.id) {
      activeProjectRef.current = saved.project;
      setActiveProject(saved.project);
      if (stateRef.current.blueprint === snapshot) {
        setBaselineEntities(saved.blueprint.entities);
        dispatch({ type: "load", blueprint: saved.blueprint });
        setSaveError(null);
        setSaveStatus("saved");
      } else {
        moduleInstallConflictRef.current = true;
        if (saveTimerRef.current !== null) {
          window.clearTimeout(saveTimerRef.current);
          saveTimerRef.current = null;
        }
        setSaveError(
          "Stan modułu zapisano na serwerze, ale edytor zmienił się podczas operacji. Wczytaj wersję serwera i ponownie zastosuj lokalne zmiany.",
        );
        setSaveStatus("conflict");
      }
    }
  }

  async function detachProjectModule(
    moduleId: string,
    reviewedRevision: number,
  ): Promise<void> {
    const project = activeProjectRef.current;
    if (!project) throw new Error("Najpierw utwórz lub otwórz zapisany projekt.");
    if (saveStatus === "conflict" || moduleInstallConflictRef.current) {
      throw new Error("Najpierw rozwiąż konflikt wersji projektu.");
    }
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    const snapshot = stateRef.current.blueprint;
    await queueSave(project.id, snapshot);
    if (activeProjectRef.current?.id !== project.id || stateRef.current.blueprint !== snapshot) {
      throw new Error("Projekt zmienił się podczas zapisu. Sprawdź plan odłączenia ponownie.");
    }
    const expectedRevision = revisionsRef.current.get(project.id);
    if (expectedRevision === undefined) throw new Error("Nie znam aktualnej wersji projektu.");
    if (expectedRevision !== reviewedRevision) {
      throw new Error("Projekt zmienił się od przygotowania planu. Sprawdź plan ponownie.");
    }
    const saved = await detachModuleFromProject(project.id, moduleId, reviewedRevision);
    revisionsRef.current.set(saved.project.id, saved.project.revision);
    setProjects((current) =>
      current.map((item) => (item.id === saved.project.id ? saved.project : item)),
    );
    if (activeProjectRef.current?.id === project.id) {
      activeProjectRef.current = saved.project;
      setActiveProject(saved.project);
      if (stateRef.current.blueprint === snapshot) {
        setBaselineEntities(saved.blueprint.entities);
        dispatch({ type: "load", blueprint: saved.blueprint });
        setSaveError(null);
        setSaveStatus("saved");
      } else {
        moduleInstallConflictRef.current = true;
        if (saveTimerRef.current !== null) {
          window.clearTimeout(saveTimerRef.current);
          saveTimerRef.current = null;
        }
        setSaveError(
          "Moduł odłączono na serwerze, ale edytor zmienił się podczas operacji. Wczytaj wersję serwera i ponownie zastosuj lokalne zmiany.",
        );
        setSaveStatus("conflict");
      }
    }
  }

  async function openProjectHistory() {
    const project = activeProjectRef.current;
    if (!project) return;
    setHistoryProject(project);
    setShowProjectHistory(true);
    setProjectRevisions(null);
    setHistoryHasMore(false);
    setHistoryError(null);
    setHistoryLoading(true);
    try {
      const page = await listProjectRevisions(project.id);
      if (activeProjectRef.current?.id === project.id) {
        setProjectRevisions(page.revisions);
        setHistoryHasMore(page.has_more);
      }
    } catch (error) {
      if (activeProjectRef.current?.id === project.id) {
        setHistoryError(error instanceof Error ? error.message : String(error));
      }
    } finally {
      setHistoryLoading(false);
    }
  }

  async function loadOlderProjectRevisions() {
    const project = historyProject;
    const beforeRevision = projectRevisions?.[projectRevisions.length - 1]?.revision;
    if (!project || beforeRevision === undefined || historyLoadingMore || !historyHasMore) return;
    setHistoryLoadingMore(true);
    setHistoryError(null);
    try {
      const page = await listProjectRevisions(project.id, 25, beforeRevision);
      setProjectRevisions((current) => current ? [...current, ...page.revisions] : page.revisions);
      setHistoryHasMore(page.has_more);
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : String(error));
    } finally {
      setHistoryLoadingMore(false);
    }
  }

  function closeProjectHistory() {
    if (historyBusy) return;
    setShowProjectHistory(false);
    setHistoryProject(null);
    window.setTimeout(() => document.getElementById("bs-project-history-button")?.focus(), 0);
  }

  async function restoreDraftRevision(revision: number) {
    const project = activeProjectRef.current;
    if (!project || project.id !== historyProject?.id) return;
    const confirmed = window.confirm(
      `Przywrócić wersję ${revision} projektu „${project.name}”? Niezapisane zmiany zostaną najpierw zachowane jako wersja, a potem zastąpione przywróconą treścią.`,
    );
    if (!confirmed) return;

    setHistoryBusy(true);
    setHistoryError(null);
    try {
      if (stateRef.current.dirty) await queueSave(project.id, stateRef.current.blueprint);
      await saveQueueRef.current;
      const currentProject = activeProjectRef.current;
      if (!currentProject || currentProject.id !== project.id) throw new Error("Aktywny projekt zmienił się podczas przywracania.");
      const restored = await restoreProjectRevision(
        currentProject.id,
        revision,
        currentProject.revision,
      );
      revisionsRef.current.set(restored.project.id, restored.project.revision);
      activeProjectRef.current = restored.project;
      setActiveProject(restored.project);
      setProjects((current) => current.map((item) => item.id === restored.project.id ? restored.project : item));
      setBaselineEntities(restored.blueprint.entities);
      dispatch({ type: "load", blueprint: restored.blueprint });
      setSaveError(null);
      setSaveStatus("saved");
      setShowProjectHistory(false);
      setHistoryProject(null);
      window.setTimeout(() => document.getElementById("bs-project-history-button")?.focus(), 0);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setHistoryError(message);
      setSaveError(message);
      setSaveStatus(error instanceof ProjectRequestError && error.status === 409 ? "conflict" : "error");
    } finally {
      setHistoryBusy(false);
    }
  }

  const commands = useMemo<BuilderCommand[]>(() => {
    const tools: BuilderCommand[] = [
      { id: "tool-pages", label: "Otwórz Builder i strony", detail: "Projektowanie Canvas", keywords: ["builder", "canvas", "komponenty", "menu"], run: () => updatePreferences({ mode: "pages" }) },
      { id: "tool-data", label: "Otwórz model danych", detail: `${state.blueprint.entities.length} encji`, keywords: ["dane", "encje", "pola", "relacje"], run: () => updatePreferences({ mode: "data" }) },
      { id: "tool-workflows", label: "Otwórz Workflow", detail: `${state.blueprint.workflows?.length ?? 0} automatyzacji`, keywords: ["workflow", "automatyzacje", "warunki"], run: () => updatePreferences({ mode: "workflows" }) },
      { id: "tool-permissions", label: "Otwórz role i uprawnienia", detail: `${state.blueprint.roles.length} ról`, keywords: ["użytkownicy", "dostęp", "rbac"], run: () => updatePreferences({ mode: "permissions" }) },
      { id: "tool-theme", label: "Otwórz motyw aplikacji", detail: state.blueprint.theme?.appearance ?? "light", keywords: ["wygląd", "kolory", "logo", "responsywność"], run: () => updatePreferences({ mode: "theme" }) },
    ];
    const pages = state.blueprint.pages.map((item): BuilderCommand => ({
      id: `page-${item.id}`,
      label: `Otwórz stronę: ${item.title}`,
      detail: item.path,
      keywords: ["strona", "menu", "nawigacja"],
      run: () => {
        updatePreferences({ mode: "pages" });
        dispatch({ type: "selectPage", pageId: item.id });
      },
    }));
    const projectCommands = projects.map((project): BuilderCommand => ({
      id: `project-${project.id}`,
      label: `Otwórz projekt: ${project.name}`,
      detail: `Wersja robocza ${project.revision}`,
      keywords: ["projekt", "aplikacja", "przełącz"],
      disabled: project.id === activeProject?.id,
      run: () => { void openProject(project.id); },
    }));
    const actions: BuilderCommand[] = [
      { id: "new-page", label: "Utwórz nową stronę", detail: "Dodaj widok do aplikacji", keywords: ["dodaj", "nawigacja", "menu"], run: () => { updatePreferences({ mode: "pages" }); dispatch({ type: "addPage", title: "Nowa strona" }); } },
      { id: "new-project", label: "Utwórz nowy projekt", keywords: ["aplikacja", "CRM", "ERP"], run: () => beginCreateProject() },
      { id: "project-history", label: "Otwórz historię projektu", keywords: ["wersje", "przywróć", "cofnij"], disabled: !activeProject, run: () => { void openProjectHistory(); } },
      { id: "validate-blueprint", label: "Sprawdź Blueprint", detail: checking ? "Walidacja trwa" : "Zweryfikuj projekt", keywords: ["walidacja", "błędy", "publikacja"], disabled: checking, run: () => { void check(); } },
      { id: "undo", label: "Cofnij ostatnią zmianę", keywords: ["undo", "historia"], disabled: state.past.length === 0, run: () => dispatch({ type: "undo" }) },
      { id: "redo", label: "Ponów cofniętą zmianę", keywords: ["redo", "historia"], disabled: state.future.length === 0, run: () => dispatch({ type: "redo" }) },
      ...(preview
        ? [
            { id: "refresh-preview", label: "Odśwież Live Preview", detail: previewBusy ? "Operacja trwa" : "Zbuduj podgląd ponownie", keywords: ["runtime", "testy"], disabled: previewBusy, run: () => { void refreshPreview(); } },
            { id: "stop-preview", label: "Zatrzymaj Live Preview", keywords: ["runtime", "testy"], disabled: previewBusy, run: () => { void stopPreview(); } },
          ]
        : [{ id: "start-preview", label: "Uruchom Live Preview", detail: previewKey.trim() ? "Uruchom izolowany Runtime" : "Najpierw wpisz klucz Preview w pasku narzędzi", keywords: ["runtime", "testy", "podgląd"], disabled: previewBusy || !previewKey.trim(), run: () => { void startPreview(); } }]),
      { id: "toggle-theme", label: `Włącz motyw ${preferences.theme === "dark" ? "jasny" : "ciemny"}`, keywords: ["wygląd", "dark mode", "jasny", "ciemny"], run: () => updatePreferences({ theme: preferences.theme === "dark" ? "light" : "dark" }) },
    ];
    return [...tools, ...projectCommands, ...pages, ...actions];
  }, [activeProject, checking, preferences.theme, preview, previewBusy, previewKey, projects, state.blueprint, state.future.length, state.past.length]);

  if (!initial && workspaceLoading && !activeProject) {
    return (
      <div className="bs-project-home" data-theme={preferences.theme} role="status" aria-live="polite">
        <p>Wczytuję projekty Business Studio…</p>
      </div>
    );
  }

  if (!initial && !activeProject) {
    return (
      <div className="bs-project-home" data-theme={preferences.theme}>
        <main className="bs-project-home-card">
          <strong className="bs-brand">Business Studio</strong>
          <h1>Twoje projekty</h1>
          <p>Utwórz projekt aplikacji. Zmiany będą zapisywane automatycznie.</p>
          {workspaceLoadFailed ? (
            <div className="bs-workspace-load-error" role="alert">
              <p>
                {projects.length === 0
                  ? "Nie udało się wczytać listy projektów. Zapisane projekty nie zostały usunięte."
                  : "Nie udało się otworzyć ostatniego projektu. Wybierz projekt z listy albo spróbuj ponownie."}
              </p>
              <p className="bs-workspace-load-detail">{workspaceError}</p>
              <button type="button" onClick={() => setWorkspaceLoadAttempt((attempt) => attempt + 1)}>
                Spróbuj ponownie
              </button>
            </div>
          ) : (
            workspaceError && <p className="bs-error-message" role="alert">{workspaceError}</p>
          )}
          {projects.length > 0 && (
            <section aria-labelledby="bs-project-list-title">
              <h2 id="bs-project-list-title">Ostatnio otwierane</h2>
              <ul className="bs-project-list">
                {projects.map((project) => (
                  <li key={project.id}>
                    <button type="button" onClick={() => void openProject(project.id)}>
                      <span>{project.name}</span>
                      <small>Wersja robocza {project.revision}</small>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {workspaceLoadFailed && projects.length === 0 ? (
            // Without the list a new project could duplicate one that already exists.
            <p className="bs-workspace-load-hint">Tworzenie projektów będzie dostępne po wczytaniu listy.</p>
          ) : (
            <div className="bs-project-home-actions">
              <button type="button" className="bs-primary" onClick={() => beginCreateProject()}>
                Pusty projekt
              </button>
              <button type="button" onClick={() => setShowTemplateLibrary(true)}>
                Utwórz z szablonu
              </button>
              <button type="button" onClick={() => setShowTemplateImport(true)}>
                Importuj plik szablonu
              </button>
            </div>
          )}
        </main>
        {showCreateProject && (
          <ProjectDialog
            name={newProjectName}
            onNameChange={setNewProjectName}
            onCancel={() => setShowCreateProject(false)}
            onSubmit={() => void submitCreateProject()}
            busy={workspaceLoading}
          />
        )}
        {showTemplateLibrary && (
          <TemplateLibraryDialog
            onClose={() => setShowTemplateLibrary(false)}
            onCreate={submitCreateTemplate}
            onCreateImported={submitCreateImportedTemplate}
          />
        )}
        {showTemplateImport && (
          <TemplateImportDialog
            onClose={() => setShowTemplateImport(false)}
            onImport={submitImportTemplate}
          />
        )}
      </div>
    );
  }

  return (
    <div className="bs-builder" data-theme={preferences.theme}>
      <a className="bs-skip-link" href="#bs-main-content">Przejdź do edytora</a>
      <Toolbar
        state={state}
        dispatch={dispatch}
        checking={checking}
        onCheck={check}
        theme={preferences.theme}
        onToggleTheme={() => updatePreferences({ theme: preferences.theme === "dark" ? "light" : "dark" })}
        canvasZoom={preferences.canvasZoom}
        snapToGrid={preferences.snapToGrid}
        showZoom={mode === "pages"}
        viewport={preferences.viewport}
        showViewport={mode === "pages"}
        onViewportChange={(viewport) => updatePreferences({ viewport })}
        onCanvasZoom={(canvasZoom) => updatePreferences({ canvasZoom: Math.max(50, Math.min(150, canvasZoom)) })}
        onToggleSnap={() => updatePreferences({ snapToGrid: !preferences.snapToGrid })}
        onStartPreview={startPreview}
        previewKey={previewKey}
        onPreviewKeyChange={(value) => {
          setPreviewKey(value);
          if (value.trim()) setPreviewMessage(null);
        }}
        onRefreshPreview={refreshPreview}
        onStopPreview={stopPreview}
        preview={preview}
        previewBusy={previewBusy}
        previewMessage={previewMessage}
        projects={projects}
        activeProject={activeProject}
        saveStatus={activeProject ? saveStatus : "saved"}
        saveError={saveError}
        onOpenCommandPalette={() => setShowCommandPalette(true)}
        onOpenProject={openProject}
        onCreateProject={() => beginCreateProject()}
        onOpenHistory={() => void openProjectHistory()}
        onCreateCopy={() => beginCreateProject(true)}
        onExportTemplate={() => setShowTemplateExport(true)}
        onReloadServerVersion={() => void reloadServerVersion()}
        onRetrySave={() => void retryCurrentSave()}
      />
      {showCommandPalette && <CommandPalette commands={commands} onClose={() => setShowCommandPalette(false)} />}
      {workspaceError && <p className="bs-workspace-error" role="alert">{workspaceError}</p>}
      <div
        className="bs-layout"
        style={{
          "--left-panel-width": `${preferences.leftPanelCollapsed ? 44 : preferences.leftPanelWidth}px`,
          "--inspector-width": `${preferences.inspectorCollapsed ? 44 : preferences.inspectorWidth}px`,
        } as React.CSSProperties}
      >
        <ToolRail mode={mode} onModeChange={(nextMode) => updatePreferences({ mode: nextMode })} />
        <aside className={`bs-sidebar${preferences.leftPanelCollapsed ? " is-collapsed" : ""}`} aria-label="Panel narzędzia">
          <div className="bs-panel-heading">
            <strong>{mode === "pages" ? "Strony" : mode === "data" ? "Model danych" : mode === "workflows" ? "Workflow" : mode === "permissions" ? "Uprawnienia" : mode === "modules" ? "Katalog modułów" : mode === "connections" ? "Połączenia" : mode === "releases" ? "Wydania" : "Motyw"}</strong>
            <button
              type="button"
              aria-label={preferences.leftPanelCollapsed ? "Rozwiń panel narzędzia" : "Zwiń panel narzędzia"}
              aria-expanded={!preferences.leftPanelCollapsed}
              onClick={() => updatePreferences({ leftPanelCollapsed: !preferences.leftPanelCollapsed })}
            >
              {preferences.leftPanelCollapsed ? "›" : "‹"}
            </button>
          </div>
          {!preferences.leftPanelCollapsed && <div className="bs-sidebar-content">
          {mode === "pages" ? (
            <>
              <Pages state={state} dispatch={dispatch} />
              <h4>Biblioteka komponentów</h4>
              <Palette
                registry={registry}
                onAdd={(t) => dispatch({ type: "addComponent", componentType: t })}
                disabled={!page}
                disabledComponents={page && containsComponentType(page.root, "date_filter") ? ["date_filter"] : []}
              />
              {page && (
                <>
                  <h4>Drzewo strony</h4>
                  <TreePanel
                    registry={registry}
                    root={page.root}
                    selectedId={state.selectedId}
                    selectedIds={state.selectedIds}
                    layerState={layerState}
                    isLocked={isNodeLocked}
                    onToggleHidden={(id) => toggleLayerFlag("hiddenIds", id)}
                    onToggleLocked={(id) => toggleLayerFlag("lockedIds", id)}
                    onSelect={(id, additive) => dispatch({ type: "select", nodeId: id, additive })}
                    onMove={(id, delta) => { if (!isNodeLocked(id)) dispatch({ type: "moveSibling", nodeId: id, delta }); }}
                    onReparent={(nodeId, parentId, index) => {
                      if (!isNodeLocked(nodeId) && !isNodeLocked(parentId)) dispatch({ type: "moveNode", nodeId, parentId, index });
                    }}
                  />
                </>
              )}
            </>
          ) : mode === "data" ? (
            <div className="bs-model-summary">
              <h4>Model danych</h4>
              <p>{state.blueprint.entities.length} encji</p>
              <p>{state.blueprint.entities.reduce((count, entity) => count + entity.fields.length, 0)} pól</p>
              <p>Relacje: {state.blueprint.entities.reduce((count, entity) => count + entity.fields.filter((field) => field.type === "relation").length, 0)}</p>
            </div>
          ) : mode === "workflows" ? (
            <div className="bs-model-summary">
              <h4>Workflow</h4>
              <p>{state.blueprint.workflows?.length ?? 0} automatyzacji</p>
              <p>{state.blueprint.workflows?.filter((workflow) => workflow.enabled !== false).length ?? 0} aktywnych</p>
            </div>
          ) : mode === "permissions" ? (
            <div className="bs-model-summary">
              <h4>Role</h4>
              <p>{state.blueprint.roles.length} ról</p>
              <p>{state.blueprint.roles.filter((role) => role.admin).length} administratorów</p>
              <p>{state.blueprint.entities.length} encji z kontrolą dostępu</p>
            </div>
          ) : mode === "modules" ? (
            <div className="bs-model-summary">
              <h4>Moduły</h4>
              <p>Wersjonowane pakiety deklaratywne</p>
              <p>Podgląd zgodności i zależności</p>
              <p>Bez uruchamiania kodu modułu</p>
            </div>
          ) : mode === "connections" ? (
            <div className="bs-model-summary">
              <h4>Połączenia</h4>
              <p>Oddzielne ustawienia dla projektu</p>
              <p>Test i produkcja</p>
              <p>Sekrety zaszyfrowane po stronie serwera</p>
            </div>
          ) : mode === "releases" ? (
            <div className="bs-model-summary">
              <h4>Publikowanie</h4>
              <p>Wersje Blueprintu</p>
              <p>Rejestr wydań</p>
              <p>Bez wdrażania Runtime</p>
            </div>
          ) : (
            <div className="bs-model-summary">
              <h4>Motyw aplikacji</h4>
              <p>{state.blueprint.theme?.appearance ?? "light"}</p>
              <p>{state.blueprint.theme?.navigation === "top" ? "Nawigacja górna" : "Nawigacja boczna"}</p>
              <p>Wersjonowany razem z Blueprintem</p>
            </div>
          )}
          </div>}
        </aside>
        <PanelResizer
          label="Szerokość panelu narzędzia"
          value={preferences.leftPanelWidth}
          min={220}
          max={460}
          disabled={preferences.leftPanelCollapsed}
          onResize={(leftPanelWidth) => updatePreferences({ leftPanelWidth })}
        />

        {mode === "connections" ? (
          <ConnectionsPanel
            key={activeProject?.id ?? "no-project"}
            projectId={activeProject?.id ?? null}
            projectName={activeProject?.name ?? null}
            accessKey={connectionAccessKey}
            onAccessKeyChange={setConnectionAccessKey}
          />
        ) : mode === "modules" ? (
          <main id="bs-main-content" className="bs-modules-canvas" tabIndex={-1}>
            <ModuleCatalogPanel
              activeProject={activeProject}
              installedModules={state.blueprint.modules ?? []}
              canInstall={Boolean(activeProject && saveStatus !== "conflict" && !workspaceLoading)}
              onInstall={installProjectModule}
              onUpgrade={upgradeProjectModule}
              onConfigure={configureProjectModule}
              onActivation={activateProjectModule}
              onDetach={detachProjectModule}
            />
          </main>
        ) : mode === "data" ? (
          <main id="bs-main-content" className="bs-model-canvas" tabIndex={-1}>
            <DataModelPanel
              blueprint={state.blueprint}
              baselineEntities={baselineEntities}
              onChange={(entities) => dispatch({ type: "setEntities", entities })}
            />
          </main>
        ) : mode === "workflows" ? (
          <main id="bs-main-content" className="bs-workflow-canvas" tabIndex={-1}>
            <WorkflowPanel
              workflows={state.blueprint.workflows ?? []}
              entities={state.blueprint.entities}
              pages={state.blueprint.pages}
              roles={state.blueprint.roles}
              previewId={preview?.id ?? null}
              previewKey={previewKey}
              previewCurrent={previewIsCurrent}
              projectId={activeProject?.id ?? null}
              connectionAccessKey={connectionAccessKey}
              onChange={(workflows) => dispatch({ type: "setWorkflows", workflows })}
            />
          </main>
        ) : mode === "permissions" ? (
          <main id="bs-main-content" className="bs-roles-canvas" tabIndex={-1}>
            <RolesPanel
              roles={state.blueprint.roles}
              entities={state.blueprint.entities}
              pages={state.blueprint.pages}
              workflows={state.blueprint.workflows ?? []}
              onChange={(roles) => dispatch({ type: "setRoles", roles })}
            />
          </main>
        ) : mode === "theme" ? (
          <main id="bs-main-content" className="bs-theme-canvas" tabIndex={-1}>
            <ThemePanel
              theme={state.blueprint.theme}
              onChange={(theme: ApplicationTheme) => dispatch({ type: "setTheme", theme })}
            />
          </main>
        ) : mode === "releases" ? (
          <ReleasePanel
            key={activeProject?.id ?? "no-project"}
            project={activeProject}
            blueprint={state.blueprint}
            apiKey={deploymentKey}
            onApiKeyChange={setDeploymentKey}
            blueprintSaved={Boolean(activeProject && saveStatus === "saved")}
          />
        ) : (
          <main
            id="bs-main-content"
            className={`bs-canvas${preferences.snapToGrid ? " is-snapping" : ""}`}
            aria-label="Canvas"
            tabIndex={-1}
            onClickCapture={() => setCanvasMenu(null)}
            onClick={() => {
              setCanvasMenu(null);
              dispatch({ type: "select", nodeId: null });
            }}
            onContextMenu={(event) => {
              const target = event.target;
              if (!(target instanceof Element)) return;
              const node = target.closest<HTMLElement>("[data-node-id]");
              const nodeId = node?.dataset.nodeId;
              if (!nodeId || !page || nodeId === page.root.id) return;
              event.preventDefault();
              event.stopPropagation();
              dispatch({ type: "select", nodeId });
              const bounds = event.currentTarget.getBoundingClientRect();
              setCanvasMenu({
                x: Math.min(event.clientX - bounds.left + event.currentTarget.scrollLeft, event.currentTarget.scrollWidth - 180),
                y: Math.min(event.clientY - bounds.top + event.currentTarget.scrollTop, event.currentTarget.scrollHeight - 164),
              });
            }}
          >
            {!page ? (
              <section className="bs-canvas-empty">
                <span className="bs-empty-step">1</span>
                <h2>Utwórz pierwszą stronę</h2>
                <p>Strony tworzą menu aplikacji. Zacznij od strony głównej, a potem dodawaj kolejne widoki.</p>
                <button
                  type="button"
                  className="bs-primary"
                  onClick={(event) => {
                    event.stopPropagation();
                    dispatch({ type: "addPage", title: "Pulpit" });
                  }}
                >
                  Utwórz stronę „Pulpit”
                </button>
              </section>
            ) : (page.root.children?.length ?? 0) === 0 ? (
              <section className="bs-canvas-empty">
                <span className="bs-empty-step">2</span>
                <h2>Dodaj pierwszy element</h2>
                <p>Wybierz komponent z biblioteki po lewej albo zacznij od kontenera, który uporządkuje zawartość.</p>
                <button
                  type="button"
                  className="bs-primary"
                  onClick={(event) => {
                    event.stopPropagation();
                    dispatch({ type: "addComponent", componentType: "container" });
                  }}
                >
                  Dodaj kontener
                </button>
              </section>
            ) : (
              <div className="bs-canvas-zoom" style={{ zoom: preferences.canvasZoom / 100 }}>
                <div className="bs-canvas-device" data-viewport={preferences.viewport} style={{ width: `${preferences.viewport === "desktop" ? 1440 : preferences.viewport === "tablet" ? 768 : 390}px` }}>
                  <div
                    className="bs-client-theme-preview"
                    data-appearance={state.blueprint.theme?.appearance ?? "light"}
                    style={applicationThemeStyle(state.blueprint.theme)}
                  >
                  <RenderView
                    root={editorRoot ?? page.root}
                    scopeKey={page.id}
                    ctx={{
                  data,
                  entities: state.blueprint.entities,
                  editing: true,
                  selectedId: state.selectedId ?? undefined,
                  selectedIds: state.selectedIds,
                  snapToGrid: preferences.snapToGrid,
                  resizeBreakpoint: preferences.viewport === "desktop" ? undefined : preferences.viewport,
                  onSelect: (id, additive) => { if (!isNodeLocked(id)) dispatch({ type: "select", nodeId: id, additive }); },
                  canDropComponent: (parentId) => {
                    const target = findNode(page.root, parentId);
                    return Boolean(target && registry.get(target.type)?.container && !isNodeLocked(parentId));
                  },
                  onDropComponent: (componentType, parentId) => {
                    if (
                      componentType !== "page" && registry.has(componentType) && !isNodeLocked(parentId) &&
                      !(componentType === "date_filter" && containsComponentType(page.root, "date_filter"))
                    ) {
                      dispatch({ type: "addComponent", componentType, parentId });
                    }
                  },
                  onResizeNode: (nodeId, dimensions) => {
                    if (isNodeLocked(nodeId)) return;
                    const viewport = preferences.viewport;
                    if (viewport === "desktop") {
                      dispatch({ type: "setProps", nodeId, values: dimensions });
                      return;
                    }
                    const node = findNode(page.root, nodeId);
                    if (!node) return;
                    dispatch({
                      type: "setResponsive",
                      nodeId,
                      responsive: {
                        ...node.responsive,
                        [viewport]: { ...node.responsive?.[viewport], ...dimensions },
                      },
                    });
                  },
                    }}
                  />
                  </div>
                </div>
              </div>
            )}
            {canvasMenu && state.selectedId && (
              <div
                ref={canvasMenuRef}
                className="bs-canvas-context-menu"
                style={{ left: Math.max(8, canvasMenu.x), top: Math.max(8, canvasMenu.y) }}
                aria-label="Menu komponentu"
                onClick={(event) => event.stopPropagation()}
              >
                <button type="button" onClick={() => { dispatch({ type: "copySelected" }); setCanvasMenu(null); }}>Kopiuj <kbd>Ctrl+C</kbd></button>
                <button type="button" disabled={hasLockedSelection} onClick={() => { dispatch({ type: "duplicateSelected" }); setCanvasMenu(null); }}>Duplikuj <kbd>Ctrl+D</kbd></button>
                {state.clipboard && <button type="button" onClick={() => { dispatch({ type: "pasteCopied" }); setCanvasMenu(null); }}>Wklej <kbd>Ctrl+V</kbd></button>}
                <button type="button" className="bs-danger" disabled={hasLockedSelection} onClick={() => { dispatch({ type: "removeSelected" }); setCanvasMenu(null); }}>Usuń <kbd>Del</kbd></button>
              </div>
            )}
          </main>
        )}

        <PanelResizer
          label="Szerokość inspektora"
          value={preferences.inspectorWidth}
          min={240}
          max={460}
          direction={-1}
          disabled={preferences.inspectorCollapsed}
          onResize={(inspectorWidth) => updatePreferences({ inspectorWidth })}
        />
        <aside className={`bs-inspector${preferences.inspectorCollapsed ? " is-collapsed" : ""}`} aria-label="Inspektor">
          <div className="bs-panel-heading">
            {!preferences.inspectorCollapsed && <strong>{mode === "releases" ? "Informacje" : "Właściwości"}</strong>}
            <button
              type="button"
              aria-label={preferences.inspectorCollapsed ? "Rozwiń inspektor" : "Zwiń inspektor"}
              aria-expanded={!preferences.inspectorCollapsed}
              onClick={() => updatePreferences({ inspectorCollapsed: !preferences.inspectorCollapsed })}
            >
              {preferences.inspectorCollapsed ? "‹" : "›"}
            </button>
          </div>
          {!preferences.inspectorCollapsed && <div className="bs-inspector-content">
          {mode === "pages" && state.selectedIds.length > 1 ? (
            <div className="bs-component-actions">
              <p>{state.selectedIds.length} elementy zaznaczone</p>
              <button type="button" disabled={!canGroupSelected} onClick={() => dispatch({ type: "groupSelected" })}>
                Grupuj elementy
              </button>
              <button type="button" onClick={() => dispatch({ type: "copySelected" })}>Kopiuj zaznaczone</button>
              {state.clipboard && <button type="button" onClick={() => dispatch({ type: "pasteCopied" })}>Wklej</button>}
              <button type="button" disabled={hasLockedSelection} onClick={() => dispatch({ type: "duplicateSelected" })}>Duplikuj zaznaczone</button>
              <button type="button" className="bs-danger" disabled={hasLockedSelection} onClick={() => dispatch({ type: "removeSelected" })}>
                Usuń zaznaczone
              </button>
            </div>
          ) : mode === "pages" && selectedNode && page && selectedNode.id !== page.root.id ? (
            <div className="bs-component-actions">
              <button type="button" onClick={() => dispatch({ type: "copySelected" })}>
                Kopiuj
              </button>
              <button type="button" disabled={isNodeLocked(selectedNode.id)} onClick={() => dispatch({ type: "duplicateSelected" })}>
                Duplikuj
              </button>
              {state.clipboard && <button type="button" onClick={() => dispatch({ type: "pasteCopied" })}>Wklej</button>}
              <button type="button" className="bs-danger" disabled={isNodeLocked(selectedNode.id)} onClick={() => dispatch({ type: "removeSelected" })}>
                Usuń
              </button>
            </div>
          ) : (
            mode === "data" ? <p className="bs-empty">Pola i relacje edytujesz w modelu danych.</p> :
              mode === "permissions" ? <p className="bs-empty">Uprawnienia konfiguruje się w narzędziu „Uprawnienia”.</p> :
                mode === "theme" ? <p className="bs-empty">Motyw aplikacji klienta jest częścią Blueprintu. Motyw Buildera zmienia się osobno w górnym pasku.</p> :
                  mode === "modules" ? <p className="bs-empty">Wybierz moduł w katalogu, aby sprawdzić jego manifest i dodać go do bieżącego szkicu.</p> :
                  mode === "connections" ? <p className="bs-empty">Połączenia zawierają sekrety i nie są zapisywane w Blueprint.</p> :
                  mode === "releases" && <p className="bs-empty">Wersja opublikowana jest niezmienną kopią Blueprintu. Wdrożenie to oddzielna operacja.</p>
          )}
          {mode === "pages" && state.selectedIds.length <= 1 && (
            <PropertiesPanel
              registry={registry}
              blueprint={state.blueprint}
              node={selectedNode ?? null}
              pageRoot={page?.root}
              responsiveViewport={preferences.viewport}
              readOnly={Boolean(selectedNode && isNodeLocked(selectedNode.id))}
              onChange={(name, value) =>
                state.selectedId &&
                !isNodeLocked(state.selectedId) &&
                dispatch({ type: "setProp", nodeId: state.selectedId, name, value })
              }
              onChangeMany={(values) =>
                state.selectedId &&
                !isNodeLocked(state.selectedId) &&
                dispatch({ type: "setProps", nodeId: state.selectedId, values })
              }
              onResponsiveChange={(responsive) =>
                state.selectedId &&
                !isNodeLocked(state.selectedId) &&
                dispatch({ type: "setResponsive", nodeId: state.selectedId, responsive })
              }
            />
          )}
          {validation && <ValidationReport result={validation.result} stale={validation.snapshot !== currentBlueprintSnapshot} />}
          </div>}
        </aside>
      </div>
      {showCreateProject && (
        <ProjectDialog
          name={newProjectName}
          onNameChange={setNewProjectName}
          onCancel={() => setShowCreateProject(false)}
          onSubmit={() => void submitCreateProject()}
          busy={workspaceLoading}
          {...(!copyCurrentProject ? {
            onFromTemplate: () => {
              setShowCreateProject(false);
              setShowTemplateLibrary(true);
            },
            onImportTemplate: () => {
              setShowCreateProject(false);
              setShowTemplateImport(true);
            },
          } : {})}
        />
      )}
      {showTemplateLibrary && (
        <TemplateLibraryDialog
          onClose={() => setShowTemplateLibrary(false)}
          onCreate={submitCreateTemplate}
          onCreateImported={submitCreateImportedTemplate}
        />
      )}
      {showProjectHistory && historyProject && (
        <ProjectHistoryDialog
          projectName={historyProject.name}
          currentRevision={activeProject?.revision ?? historyProject.revision}
          revisions={projectRevisions}
          loading={historyLoading}
          loadingMore={historyLoadingMore}
          hasMore={historyHasMore}
          busy={historyBusy}
          error={historyError}
          onClose={closeProjectHistory}
          onLoadMore={() => void loadOlderProjectRevisions()}
          onRestore={(revision) => void restoreDraftRevision(revision)}
        />
      )}
      {showTemplateExport && activeProject && (
        <TemplateExportDialog
          project={activeProject}
          onClose={() => setShowTemplateExport(false)}
          onExport={exportActiveTemplate}
        />
      )}
      {showTemplateImport && (
        <TemplateImportDialog
          onClose={() => setShowTemplateImport(false)}
          onImport={submitImportTemplate}
        />
      )}
    </div>
  );
}

export function Toolbar({
  state,
  dispatch,
  checking,
  onCheck,
  theme,
  onToggleTheme,
  canvasZoom,
  snapToGrid,
  showZoom,
  viewport,
  showViewport,
  onViewportChange,
  onCanvasZoom,
  onToggleSnap,
  onStartPreview,
  previewKey,
  onPreviewKeyChange,
  onRefreshPreview,
  onStopPreview,
  preview,
  previewBusy,
  previewMessage,
  projects,
  activeProject,
  saveStatus,
  saveError,
  onOpenCommandPalette,
  onOpenProject,
  onCreateProject,
  onOpenHistory,
  onCreateCopy,
  onExportTemplate,
  onReloadServerVersion,
  onRetrySave,
}: {
  state: BuilderState;
  dispatch: React.Dispatch<Parameters<ReturnType<typeof createReducer>>[1]>;
  checking: boolean;
  onCheck: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  canvasZoom: number;
  snapToGrid: boolean;
  showZoom: boolean;
  viewport: BuilderViewport;
  showViewport: boolean;
  onViewportChange: (viewport: BuilderViewport) => void;
  onCanvasZoom: (zoom: number) => void;
  onToggleSnap: () => void;
  onStartPreview: () => void;
  previewKey: string;
  onPreviewKeyChange: (value: string) => void;
  onRefreshPreview: () => void;
  onStopPreview: () => void;
  preview: { id: string; url: string } | null;
  previewBusy: boolean;
  previewMessage: string | null;
  projects: ProjectSummary[];
  activeProject: ProjectSummary | null;
  saveStatus: "loading" | "saved" | "dirty" | "saving" | "error" | "conflict";
  saveError: string | null;
  onOpenCommandPalette: () => void;
  onOpenProject: (projectId: string) => void;
  onCreateProject: () => void;
  onOpenHistory: () => void;
  onCreateCopy: () => void;
  onExportTemplate: () => void;
  onReloadServerVersion: () => void;
  onRetrySave: () => void;
}) {
  const saveLabels = {
    loading: "Ładowanie…",
    saved: "Zapisano",
    dirty: "Niezapisane zmiany",
    saving: "Zapisywanie…",
    error: "Błąd zapisu",
    conflict: "Konflikt wersji",
  };
  return (
    <header className="bs-toolbar">
      <div className="bs-brand-group" aria-label="Business Studio Builder">
        <span className="bs-brand-mark" aria-hidden="true">BS</span>
        <strong>Business Studio</strong>
      </div>
      <input
        className="bs-app-name"
        value={state.blueprint.meta.name}
        onChange={(e) => dispatch({ type: "rename", name: e.target.value })}
        aria-label="Nazwa aplikacji"
      />
      <button
        id="bs-command-trigger"
        className="bs-command-trigger"
        type="button"
        onClick={onOpenCommandPalette}
        aria-keyshortcuts="Control+K Meta+K"
      >
        <span aria-hidden="true">⌕</span>
        <span>Szukaj</span>
        <kbd>Ctrl/⌘ K</kbd>
      </button>
      {activeProject && (
        <div className="bs-project-picker">
          <select
            aria-label="Projekt"
            value={activeProject.id}
            onChange={(event) => onOpenProject(event.target.value)}
          >
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
          <button type="button" onClick={onCreateProject} aria-label="Utwórz nowy projekt">
            + Projekt
          </button>
          <button type="button" id="bs-project-history-button" onClick={onOpenHistory}>
            Historia
          </button>
          <button type="button" onClick={onExportTemplate}>
            Zapisz jako szablon
          </button>
        </div>
      )}
      <span className={`bs-save-status bs-save-${saveStatus}`} role="status" aria-live="polite">
        {saveLabels[saveStatus]}
      </span>
      {saveStatus === "error" && <button type="button" onClick={onRetrySave}>Ponów zapis</button>}
      {saveStatus === "conflict" && (
        <>
          <button type="button" onClick={onReloadServerVersion}>Wczytaj wersję serwera</button>
          <button type="button" onClick={onCreateCopy}>Zapisz lokalną wersję jako projekt</button>
        </>
      )}
      {saveError && <span className="bs-save-error" role="alert" title={saveError}>{saveError}</span>}
      <span className="bs-spacer" />
      {showZoom && (
        <div className="bs-zoom-control" role="group" aria-label="Powiększenie Canvas">
          <button type="button" aria-label="Pomniejsz Canvas" disabled={canvasZoom <= 50} onClick={() => onCanvasZoom(canvasZoom - 10)}>−</button>
          <output aria-live="polite">{canvasZoom}%</output>
          <button type="button" aria-label="Powiększ Canvas" disabled={canvasZoom >= 150} onClick={() => onCanvasZoom(canvasZoom + 10)}>+</button>
        </div>
      )}
      {showViewport && (
        <div className="bs-viewport-picker" role="group" aria-label="Rozmiar podglądu aplikacji">
          {([
            ["desktop", "Desktop"],
            ["tablet", "Tablet"],
            ["mobile", "Telefon"],
          ] as const).map(([value, label]) => (
            <button type="button" key={value} aria-pressed={viewport === value} onClick={() => onViewportChange(value)}>{label}</button>
          ))}
        </div>
      )}
      {showZoom && (
        <button type="button" aria-pressed={snapToGrid} onClick={onToggleSnap} title="Przyciąganie wymiarów do siatki">
          {snapToGrid ? "Siatka włączona" : "Siatka wyłączona"}
        </button>
      )}
      <button type="button" disabled={state.past.length === 0} onClick={() => dispatch({ type: "undo" })}>
        Cofnij
      </button>
      <button type="button" disabled={state.future.length === 0} onClick={() => dispatch({ type: "redo" })}>
        Ponów
      </button>
      <button type="button" onClick={onCheck} disabled={checking}>
        {checking ? "Sprawdzam…" : "Sprawdź Blueprint"}
      </button>
      {!preview && (
        <input
          className="bs-preview-key-input"
          type="password"
          value={previewKey}
          onChange={(event) => onPreviewKeyChange(event.target.value)}
          placeholder="Klucz Live Preview"
          aria-label="Klucz API Live Preview"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          disabled={previewBusy}
        />
      )}
      {preview ? (
        <>
          <a href={preview.url} target="_blank" rel="noreferrer">Otwórz podgląd</a>
          <button type="button" onClick={onRefreshPreview} disabled={previewBusy}>
            Odśwież podgląd
          </button>
          <button type="button" onClick={onStopPreview} disabled={previewBusy}>
            Zatrzymaj
          </button>
        </>
      ) : (
        <button type="button" onClick={onStartPreview} disabled={previewBusy}>
          {previewBusy ? "Uruchamiam…" : "Uruchom Live Preview"}
        </button>
      )}
      {previewMessage && <span role="status">{previewMessage}</span>}
      <button type="button" onClick={onToggleTheme} aria-label={`Włącz motyw ${theme === "dark" ? "jasny" : "ciemny"}`}>
        {theme === "dark" ? "☀" : "☾"}
      </button>
    </header>
  );
}

function ToolRail({
  mode,
  onModeChange,
}: {
  mode: BuilderMode;
  onModeChange: (mode: BuilderMode) => void;
}) {
  const tools = [
    { id: "pages" as const, label: "Builder", icon: "builder" as const },
    { id: "data" as const, label: "Dane", icon: "data" as const },
    { id: "workflows" as const, label: "Workflow", icon: "workflow" as const },
    { id: "modules" as const, label: "Moduły", icon: "inventory" as const },
    { id: "connections" as const, label: "Połączenia", icon: "data" as const },
    { id: "permissions" as const, label: "Uprawnienia", icon: "permissions" as const },
    { id: "theme" as const, label: "Motyw", icon: "theme" as const },
    { id: "releases" as const, label: "Wydania", icon: "file" as const },
  ];
  return (
    <nav className="bs-tool-rail" aria-label="Narzędzia projektu">
      {tools.map((tool) => (
        <button
          key={tool.id}
          type="button"
          className={mode === tool.id ? "is-active" : ""}
          aria-pressed={mode === tool.id}
          onClick={() => onModeChange(tool.id)}
          title={tool.label}
        >
          <span className="bs-tool-icon"><AppIcon name={tool.icon} /></span>
          <span>{tool.label}</span>
        </button>
      ))}
    </nav>
  );
}

function PanelResizer({
  label,
  value,
  min,
  max,
  direction = 1,
  disabled = false,
  onResize,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  direction?: 1 | -1;
  disabled?: boolean;
  onResize: (width: number) => void;
}) {
  const drag = useRef({ x: 0, width: value });
  return (
    <div
      className={`bs-panel-resizer${disabled ? " is-disabled" : ""}`}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-disabled={disabled}
      tabIndex={0}
      onPointerDown={(event) => {
        if (disabled) return;
        drag.current = { x: event.clientX, width: value };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (disabled || event.buttons !== 1) return;
        onResize(Math.round(Math.min(max, Math.max(min, drag.current.width + (event.clientX - drag.current.x) * direction))));
      }}
      onKeyDown={(event) => {
        if (disabled || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
        event.preventDefault();
        const delta = event.key === "ArrowRight" ? 16 : -16;
        onResize(Math.min(max, Math.max(min, value + delta * direction)));
      }}
    />
  );
}

function ProjectDialog({
  name,
  onNameChange,
  onCancel,
  onSubmit,
  busy,
  onFromTemplate,
  onImportTemplate,
}: {
  name: string;
  onNameChange: (name: string) => void;
  onCancel: () => void;
  onSubmit: () => void;
  busy: boolean;
  // Offered while another project is open, where the start screen with these actions
  // is not shown.
  onFromTemplate?: () => void;
  onImportTemplate?: () => void;
}) {
  return (
    <div className="bs-dialog-backdrop">
      <section className="bs-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-project-dialog-title">
        <h2 id="bs-project-dialog-title">Nowy projekt</h2>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            onSubmit();
          }}
        >
          <label htmlFor="bs-project-name">Nazwa projektu</label>
          <input
            id="bs-project-name"
            autoFocus
            maxLength={120}
            value={name}
            onChange={(event) => onNameChange(event.target.value)}
          />
          {(onFromTemplate || onImportTemplate) && (
            <p className="bs-project-dialog-alternatives">
              Albo zacznij od gotowego punktu wyjścia:{" "}
              {onFromTemplate && <button type="button" onClick={onFromTemplate} disabled={busy}>Utwórz z szablonu</button>}{" "}
              {onImportTemplate && <button type="button" onClick={onImportTemplate} disabled={busy}>Importuj plik szablonu</button>}
            </p>
          )}
          <div className="bs-dialog-actions">
            <button type="button" onClick={onCancel} disabled={busy}>Anuluj</button>
            <button type="submit" className="bs-primary" disabled={busy || !name.trim()}>
              {busy ? "Tworzę…" : "Utwórz projekt"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

async function previewResponse(response: Response): Promise<{
  id: string;
  port: number;
  preview_url: string;
}> {
  let result: { id?: string; port?: number; preview_url?: string; detail?: unknown };
  try {
    result = await response.json() as typeof result;
  } catch {
    result = {};
  }
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : `Live Preview: ${response.status}.`);
  }
  if (!result.id || !result.port || !result.preview_url) {
    throw new Error("Serwer zwrócił niekompletną odpowiedź Live Preview.");
  }
  return { id: result.id, port: result.port, preview_url: result.preview_url };
}

async function previewError(response: Response): Promise<string> {
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // Keep the HTTP status when the server does not return JSON.
  }
  return `Live Preview: ${response.status}.`;
}

function Pages({
  state,
  dispatch,
}: {
  state: BuilderState;
  dispatch: React.Dispatch<Parameters<ReturnType<typeof createReducer>>[1]>;
}) {
  const [addingPage, setAddingPage] = useState(false);
  const [title, setTitle] = useState("");
  const selectedPage = state.blueprint.pages.find((page) => page.id === state.pageId);
  const [pageTitle, setPageTitle] = useState(selectedPage?.title ?? "");
  const [pagePath, setPagePath] = useState(selectedPage?.path ?? "");

  useEffect(() => {
    setPageTitle(selectedPage?.title ?? "");
    setPagePath(selectedPage?.path ?? "");
  }, [selectedPage?.id, selectedPage?.title, selectedPage?.path]);

  const normalizedPath = pagePath.trim();
  const duplicatePath = selectedPage !== undefined && state.blueprint.pages.some(
    (page) => page.id !== selectedPage.id && page.path === normalizedPath,
  );
  const pathError = isReservedPagePath(normalizedPath)
    ? "Ta ścieżka jest zarezerwowana przez endpointy Studio/Runtime."
    : !isValidPagePath(normalizedPath)
      ? "Użyj ścieżki rozpoczynającej się od /, bez spacji i końcowego ukośnika."
    : duplicatePath ? "Ta ścieżka jest już przypisana do innej strony." : null;

  return (
    <div className="bs-pages">
      <h4>Strony i menu</h4>
      <ul className="bs-page-list">
        {state.blueprint.pages.map((p, index) => (
          <li className="bs-page-row" key={p.id}>
            <button
              type="button"
              className={p.id === state.pageId ? "bs-selected" : ""}
              aria-current={p.id === state.pageId ? "page" : undefined}
              onClick={() => dispatch({ type: "selectPage", pageId: p.id })}
            >
              <span>
                {p.menu_icon && <span className="bs-page-icon"><AppIcon name={p.menu_icon} /></span>}
                {p.menu_parent_id && <span className="bs-page-child-mark" aria-hidden="true">↳ </span>}
                {p.title}
              </span>
              <code>{p.path}</code>
              {p.in_menu === false && <small>Poza menu</small>}
            </button>
            <div className="bs-page-order" role="group" aria-label={`Kolejność strony ${p.title}`}>
              <button
                type="button"
                aria-label={`Przenieś stronę ${p.title} wyżej`}
                title="Przenieś wyżej w menu"
                disabled={index === 0}
                onClick={() => dispatch({ type: "movePage", pageId: p.id, delta: -1 })}
              >↑</button>
              <button
                type="button"
                aria-label={`Przenieś stronę ${p.title} niżej`}
                title="Przenieś niżej w menu"
                disabled={index === state.blueprint.pages.length - 1}
                onClick={() => dispatch({ type: "movePage", pageId: p.id, delta: 1 })}
              >↓</button>
            </div>
          </li>
        ))}
      </ul>
      {selectedPage && (
        <form
          className="bs-page-settings"
          onSubmit={(event) => {
            event.preventDefault();
            if (pathError) return;
            dispatch({
              type: "updatePage",
              pageId: selectedPage.id,
              changes: { title: pageTitle, path: normalizedPath },
            });
          }}
        >
          <h5>Ustawienia strony</h5>
          <label htmlFor="bs-page-title">Nazwa w menu</label>
          <input
            id="bs-page-title"
            maxLength={120}
            required
            value={pageTitle}
            onChange={(event) => setPageTitle(event.target.value)}
          />
          <p className="bs-page-help">Nagłówek zawartości edytujesz bezpośrednio na Canvas.</p>
          <label htmlFor="bs-page-path">Ścieżka URL</label>
          <input
            id="bs-page-path"
            maxLength={240}
            required
            aria-invalid={Boolean(pathError)}
            aria-describedby={pathError ? "bs-page-path-error" : "bs-page-path-help"}
            value={pagePath}
            onChange={(event) => setPagePath(event.target.value)}
          />
          {pathError
            ? <p id="bs-page-path-error" className="bs-page-error" role="alert">{pathError}</p>
            : <p id="bs-page-path-help" className="bs-page-help">Adres otworzy tę stronę także po odświeżeniu.</p>}
          <label htmlFor="bs-page-parent">Pozycja menu</label>
          <select
            id="bs-page-parent"
            value={selectedPage.menu_parent_id ?? ""}
            onChange={(event) => dispatch({
              type: "updatePage",
              pageId: selectedPage.id,
              changes: { menu_parent_id: event.target.value || null },
            })}
          >
            <option value="">Poziom główny</option>
            {state.blueprint.pages
              .filter((page) => (
                page.in_menu !== false || page.id === selectedPage.menu_parent_id
              ) && canSetPageMenuParent(state.blueprint.pages, selectedPage.id, page.id))
              .map((page) => (
                <option key={page.id} value={page.id}>
                  {page.title}{page.in_menu === false ? " (ukryta)" : ""}
                </option>
              ))}
          </select>
          {state.blueprint.pages.some(
            (page) => page.id === selectedPage.menu_parent_id && page.in_menu === false,
          ) && (
            <p className="bs-page-help">Rodzic jest ukryty; Runtime pokaże tę pozycję jako główną.</p>
          )}
          <label htmlFor="bs-page-icon">Ikona menu</label>
          <select
            id="bs-page-icon"
            value={selectedPage.menu_icon ?? ""}
            onChange={(event) => dispatch({
              type: "updatePage",
              pageId: selectedPage.id,
              changes: { menu_icon: (event.target.value || null) as PageMenuIcon | null },
            })}
          >
            <option value="">Bez ikony</option>
            {PAGE_MENU_ICONS.map((icon) => (
              <option key={icon.id} value={icon.id}>{icon.glyph} {icon.label}</option>
            ))}
          </select>
          <label className="bs-page-menu-toggle">
            <input
              type="checkbox"
              checked={selectedPage.in_menu !== false}
              onChange={(event) => dispatch({
                type: "updatePage",
                pageId: selectedPage.id,
                changes: { in_menu: event.target.checked },
              })}
            />
            Pokaż w menu aplikacji
          </label>
          <p className="bs-page-help">Widoczność w menu nie nadaje dostępu. Dostęp strony ustawisz w narzędziu „Uprawnienia”.</p>
          <button
            type="submit"
            disabled={!pageTitle.trim() || Boolean(pathError) || (pageTitle.trim() === selectedPage.title && normalizedPath === selectedPage.path)}
          >
            Zapisz ustawienia
          </button>
        </form>
      )}
      <button
        type="button"
        onClick={() => setAddingPage((current) => !current)}
        aria-expanded={addingPage}
      >
        {addingPage ? "Anuluj" : "+ Nowa strona"}
      </button>
      {addingPage && (
        <form
          className="bs-new-page-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (!title.trim()) return;
            dispatch({ type: "addPage", title: title.trim() });
            setTitle("");
            setAddingPage(false);
          }}
        >
          <label htmlFor="bs-new-page-title">Nazwa strony</label>
          <input
            id="bs-new-page-title"
            autoFocus
            maxLength={120}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
          <button type="submit" className="bs-primary" disabled={!title.trim()}>Dodaj stronę</button>
        </form>
      )}
    </div>
  );
}

export function ValidationReport({ result, stale = false }: { result: ValidationResult; stale?: boolean }) {
  if (stale) {
    return (
      <p className="bs-validation-stale" role="status">
        Projekt zmienił się od ostatniego sprawdzenia. Uruchom „Sprawdź Blueprint” ponownie przed publikacją.
      </p>
    );
  }
  if (result.problems.length === 0) {
    return <p className="bs-ok" role="status">Blueprint jest poprawny i gotowy do publikacji.</p>;
  }
  return (
    <div className="bs-validation" role="status">
      <strong>{result.publishable ? "Można publikować (są ostrzeżenia):" : "Błędy do poprawienia:"}</strong>
      <ul>
        {result.problems.map((p, i) => (
          <li key={i} className={`bs-${p.severity}`}>
            <code>{p.where}</code> {p.message}
          </li>
        ))}
      </ul>
    </div>
  );
}
