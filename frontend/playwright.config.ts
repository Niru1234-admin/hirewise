import { defineConfig, devices } from '@playwright/test'

const baseURL = 'http://127.0.0.1:4177'
const python = process.env.PLAYWRIGHT_PYTHON ?? 'python'
const chromiumChannel = process.env.PLAYWRIGHT_CHROMIUM_CHANNEL

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  outputDir: 'test-results/artifacts',
  reporter: [
    ['list'],
    ['html', { outputFolder: 'playwright-report', open: 'never' }],
    ['junit', { outputFile: 'test-results/junit.xml' }],
  ],
  timeout: 90_000,
  use: { baseURL, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [{
    name: 'chromium',
    use: { ...devices['Desktop Chrome'], ...(chromiumChannel ? { channel: chromiumChannel } : {}) },
  }],
  webServer: [
    {
      command: `"${python}" -m interview_playwright_server`,
      cwd: '../backend',
      url: 'http://127.0.0.1:8017/__playwright/fixtures',
      timeout: 60_000,
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 4177 --strictPort',
      env: {
        VITE_SUPABASE_URL: 'http://127.0.0.1:54321',
        VITE_SUPABASE_PUBLISHABLE_KEY: 'synthetic-browser-session',
        HIREWISE_DEV_API_URL: 'http://127.0.0.1:8017',
      },
      url: baseURL,
      timeout: 60_000,
    },
  ],
})
