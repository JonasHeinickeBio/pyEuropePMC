import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // During development, forward API calls to the FastAPI server started with uvicorn on port 8000.
    proxy: { "/api": "http://localhost:8000" },
  },
});
