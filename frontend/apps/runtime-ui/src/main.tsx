import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

/**
 * Interfejs aplikacji klienta. Renderuje widoki z opublikowanego Blueprintu.
 * Na etapie 1 to szkielet — renderowanie dochodzi w etapie 4.
 */
function RuntimeApp() {
  return <main>Aplikacja klienta — Runtime Engine</main>;
}

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <RuntimeApp />
    </StrictMode>,
  );
}
