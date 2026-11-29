import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const standaloneEntry = fileURLToPath(new URL("./src/standalone.ts", import.meta.url));

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    fs: {
      allow: [repoRoot],
    },
  },
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  build: {
    emptyOutDir: false,
    lib: {
      entry: standaloneEntry,
      name: "OnechAssistStandalone",
      formats: ["es"],
      fileName: () => "onech-assist.standalone.js",
    },
    rollupOptions: {
      external: [],
    },
  },
});
