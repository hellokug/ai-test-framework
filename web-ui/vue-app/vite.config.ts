import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// base './'：构建产物不绑根路径，可挂任意子路径（如 aite serve 的 /ui/）
export default defineConfig({
  plugins: [vue()],
  base: "./",
});
