import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// base './'：构建产物不绑根路径，可挂任意子路径（如 aite serve 的 /ui/）
export default defineConfig({
  plugins: [vue()],
  base: "./",
  server: {
    // dev 直连同源 /api → 真实后端（与 web-ui/mockups/serve.py 反代同一口径；AITE_API 覆盖）
    proxy: {
      "/api": {
        target: process.env.AITE_API || "http://127.0.0.1:8300",
        changeOrigin: true,
      },
    },
  },
});
