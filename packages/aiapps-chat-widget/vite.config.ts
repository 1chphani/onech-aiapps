import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vitest/config";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const entryFile = fileURLToPath(new URL("./src/index.ts", import.meta.url));

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    fs: {
      allow: [repoRoot],
    },
  },
  build: {
    lib: {
      entry: entryFile,
      name: "OnechAssistWidget",
      formats: ["es"],
      fileName: () => "index.js",
    },
    rollupOptions: {
      external: ["react", "react-dom", "react-dom/client", "react/jsx-runtime"],
    },
  },
  test: {
    environment: "node",
    globals: true,
    css: true,
    include: ["src/**/*.test.ts"],
  },
});
