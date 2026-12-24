import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  testMatch: '**/*.spec.js',
  workers: 1,
  globalSetup: './tests/vite-setup.js',
  use: {
    baseURL: 'http://127.0.0.1:5185',
    channel: process.env.DOCUMIND_TEST_BROWSER || 'chrome',
    screenshot: 'only-on-failure',
  },
})
