/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

declare const process: { env: Record<string, string | undefined> };
const API = process.env.API_URL || "http://127.0.0.1:8000";
const proxy = { "/api": API, "/twin": API };

// Три страницы: витрина и страница заказа (/, /o/<token>), пульт демо (/demo/), админка (/admin/)
export default defineConfig({
  plugins: [react()],
  server: { host: "0.0.0.0", port: 5173, allowedHosts: true, proxy },
  preview: { host: "0.0.0.0", port: 4173, allowedHosts: true, proxy },
  build: {
    outDir: "../backend/static",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: { input: { shop: "index.html", demo: "demo/index.html", admin: "admin/index.html" } },
  },
  test: { environment: "jsdom", globals: false },
});
