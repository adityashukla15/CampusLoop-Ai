import { defineConfig } from '@playwright/test'
import { resolve } from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

if (
  process.env.CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE !== '1'
  || !process.env.CAMPUS_E2E_RUN_ID
  || !process.env.CAMPUS_E2E_DATABASE_URL
) {
  throw new Error('Use npm run test:e2e to provision an isolated disposable database.')
}

const baseURL = process.env.CAMPUS_E2E_BASE_URL
const apiBaseURL = process.env.VITE_API_BASE_URL
const frontendPort = process.env.CAMPUS_E2E_FRONTEND_PORT
const apiPort = process.env.CAMPUS_E2E_API_PORT
const backendPath = resolve(fileURLToPath(new URL('../backend/', import.meta.url)))
const workdir = process.env.CAMPUS_E2E_WORKDIR

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.js',
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: 'list',
  use: {
    baseURL,
    browserName: 'chromium',
    headless: true,
    trace: 'off',
  },
  webServer: [
    {
      command: `python -m uvicorn --app-dir "${backendPath}" app.main:app --host 127.0.0.1 --port ${apiPort}`,
      cwd: workdir,
      url: `${apiBaseURL}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        APP_ENV: 'testing',
        APP_COMPONENT: 'api',
        PYTHONPATH: backendPath,
        DATABASE_URL: process.env.CAMPUS_E2E_DATABASE_URL,
        TEST_DATABASE_URL: process.env.CAMPUS_E2E_DATABASE_URL,
        MIGRATION_MODE: 'postgres',
        AUTH_V2_ENABLED: 'true',
        AUTH_V2_ACCESS_TOKEN_SECRET: process.env.AUTH_V2_ACCESS_TOKEN_SECRET,
        AUTH_V2_REFRESH_TOKEN_SECRET: process.env.AUTH_V2_REFRESH_TOKEN_SECRET,
        AUTH_V2_PASSWORD_RESET_SECRET: process.env.AUTH_V2_PASSWORD_RESET_SECRET,
        FIREBASE_COMPATIBILITY_ROUTES_ENABLED: 'false',
        USE_FIREBASE_EMULATORS: 'false',
        RATE_LIMIT_AUTH_REQUESTS: '100',
        RATE_LIMIT_AUTH_WINDOW_SECONDS: '60',
        WEB_PUSH_ENABLED: 'false',
        FCM_ENABLED: 'false',
        FRONTEND_URL: baseURL,
        CORS_ORIGINS: JSON.stringify([baseURL]),
      },
    },
    {
      command: `npm run dev -- --host 127.0.0.1 --port ${frontendPort} --strictPort`,
      cwd: fileURLToPath(new URL('.', import.meta.url)),
      url: baseURL,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        VITE_API_BASE_URL: apiBaseURL,
        VITE_WEB_PUSH_PUBLIC_KEY: '',
      },
    },
  ],
})
