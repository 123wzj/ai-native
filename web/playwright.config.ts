import { defineConfig } from '@playwright/test';

const external = process.env.ARCADE_BASE_URL;
const python = process.env.ARCADE_PYTHON ?? 'python';

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 65000,
  workers: 1,
  use: {
    baseURL: external ?? 'http://127.0.0.1:5179',
    browserName: 'chromium',
    launchOptions: { executablePath: process.env.ARCADE_BROWSER_EXECUTABLE },
    trace: 'retain-on-failure',
  },
  webServer: external ? undefined : [
    { command: `"${python}" ../backend/tests/dev_server.py`, url: 'http://127.0.0.1:8007/api/health', timeout: 90000 },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5179', url: 'http://127.0.0.1:5179',
      env: { API_PROXY_TARGET: 'http://127.0.0.1:8007' }, timeout: 45000 },
  ],
});
