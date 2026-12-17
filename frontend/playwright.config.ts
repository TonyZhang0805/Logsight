import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:8010",
  },
  webServer: {
    command:
      "rm -f /tmp/logsight-e2e.db && cd ../backend && DB_PATH=/tmp/logsight-e2e.db LLM_MODE=mock AUTO_SEED=false WEB_SEARCH_PROVIDER=none uv run uvicorn app.main:app --host 127.0.0.1 --port 8010",
    url: "http://127.0.0.1:8010/api/health",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
