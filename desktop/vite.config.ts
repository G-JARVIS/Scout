import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
// defineConfig comes from vitest so that the `test` block below is typed.
import { defineConfig } from "vitest/config";

// Tauri drives this dev server, so the port is fixed and failures must be loud
// rather than silently moving to another port.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
  },
  build: {
    target: "es2022",
    sourcemap: true,
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
