import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Builder jest budowany do plików statycznych, które wystawia backend Studia
// (patrz docs/adr/0003). Na Raspberry Pi nie działa serwer deweloperski Node.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
