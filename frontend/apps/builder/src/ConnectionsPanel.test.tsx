import { describe, expect, it } from "vitest";

import { connectionPanelProjectKey, ConnectionsPanel } from "./ConnectionsPanel";

describe("ConnectionsPanel project boundary", () => {
  it("remounts the stateful panel when the active project changes", () => {
    const projectA = ConnectionsPanel({ projectId: "project-a", projectName: "Projekt A" });
    const projectB = ConnectionsPanel({ projectId: "project-b", projectName: "Projekt B" });
    const noProject = ConnectionsPanel({ projectId: null, projectName: null });

    expect(projectA.key).toBe("project:project-a");
    expect(projectB.key).toBe("project:project-b");
    expect(noProject.key).toBe("project:none");
    expect(connectionPanelProjectKey("project-a")).not.toBe(connectionPanelProjectKey("project-b"));
  });
});
