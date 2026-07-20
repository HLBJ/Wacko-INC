import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import { resolve } from "node:path";

export default defineConfig({
  plugins: [vue()],
  root: resolve(__dirname),
  base: "/static/",
  build: {
    outDir: resolve(__dirname, "../api/static"),
    emptyOutDir: true,
    assetsDir: "assets",
  },
});
