import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";
import { PRODUCTION_CSP } from "./csp.mjs";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    fs: {
      allow: [repoRoot],
    },
  },
  // Serve the built app with the same CSP as CloudFront so e2e tests catch violations (#35).
  preview: {
    headers: {
      "Content-Security-Policy": PRODUCTION_CSP,
    },
  },
  test: {
    environment: "node",
    globals: true,
    include: ["src/**/*.test.ts"],
  },
});
