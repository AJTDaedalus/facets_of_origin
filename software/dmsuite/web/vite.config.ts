import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// Builds into the server's static folder, which FastAPI serves. `npm run dev` proxies the API and the
// table socket to a server running on the default port.
export default defineConfig({
  plugins: [svelte()],
  build: { outDir: "../server/static", emptyOutDir: true },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8100",
      "/ws": { target: "ws://127.0.0.1:8100", ws: true },
    },
  },
});
