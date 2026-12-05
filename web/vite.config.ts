import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The site is static (Cloudflare Pages). The API is a separate origin (Render), set at build time
// with VITE_API_BASE. No third-party script or font is loaded (CSP in public/_headers).
export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", sourcemap: false, assetsInlineLimit: 0 },
  server: { port: 5173, strictPort: true },
});
