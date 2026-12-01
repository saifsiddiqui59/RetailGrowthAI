// Offline-only two-shop critical-flow configuration. Never hosted flags.
import { defineConfig } from '@playwright/test'
import base from './playwright.config.mjs'
export default defineConfig({
  ...base,
  testMatch: 'feature4-flow.f4-check.mjs',
  webServer: {
    ...base.webServer,
    env: {
      ...base.webServer.env,
      VITE_FEATURE4_PLAN_REVIEW_ENABLED: 'true',
      VITE_FEATURE4_PLAN_ISSUE_ENABLED: 'true',
      VITE_FEATURE4_CPU_RENDER_ENABLED: 'true',
    },
  },
})
