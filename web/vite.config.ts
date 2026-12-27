import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Addresses relative to the page, so the website works under any name on GitHub Pages.
  base: "./",
  worker: { format: "es" },
  // Finds its own database files next to itself, which bundling it for `npm run dev` would break.
  optimizeDeps: { exclude: ["@electric-sql/pglite"] },
});
