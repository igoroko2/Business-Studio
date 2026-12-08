import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { Builder } from "./Builder";
import "../../../packages/renderer/src/responsive.css";
import "./styles.css";

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <Builder />
    </StrictMode>,
  );
}
