import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.VITE_API_PROXY || "http://127.0.0.1:8000";
  const proxy = {
    target,
    changeOrigin: true,
  };
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/auth": proxy,
        "/documents": proxy,
        "/chat": proxy,
        "/conversations": proxy,
        "/health": proxy,
        "/search": proxy,
      },
    },
  };
});
