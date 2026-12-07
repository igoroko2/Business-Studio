import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

/**
 * Builder UI — szkielet układu: menu, Canvas, panel właściwości.
 * Edycja wizualna dochodzi w etapie 3.
 */
function Builder() {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "220px 1fr 280px", height: "100vh" }}>
      <nav aria-label="Menu">Menu</nav>
      <main aria-label="Canvas">Canvas</main>
      <aside aria-label="Właściwości">Właściwości</aside>
    </div>
  );
}

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <Builder />
    </StrictMode>,
  );
}
