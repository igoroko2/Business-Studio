import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Interfejs aplikacji klienta — pliki statyczne wystawiane przez Runtime Engine.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
