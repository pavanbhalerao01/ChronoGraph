import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: { manualChunks: { recharts: ["recharts"], xyflow: ["@xyflow/react"], react: ["react", "react-dom"] } },
    },
  },
  server: {
    port: 5173,
    // Same-origin API calls in dev; the backend also allows CORS from :5173.
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: true } },
  },
});
