import { chromium, expect } from '@playwright/test'
import { readFile, stat, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { preview } from 'vite'

const [api, output] = process.argv.slice(2)
const viewport = { width: 1440, height: 1000 }
const portfolio = process.env.DOCUMIND_PORTFOLIO_SCREENSHOTS === '1'
const browser = await chromium.launch({ channel: process.env.DOCUMIND_TEST_BROWSER || 'chrome' })
let server

try {
  let baseURL = process.env.DOCUMIND_LIVE_FRONTEND_URL
  if (!baseURL) {
    server = await preview({
      preview: { host: '127.0.0.1', port: 0, proxy: { '/api': { target: api } } },
    })
    baseURL = `http://127.0.0.1:${server.httpServer.address().port}`
  }
  console.log(`Verifying frontend at ${baseURL}`)
  const page = await browser.newPage({ viewport, baseURL, acceptDownloads: true })
  const consoleErrors = []
  const workflowPosts = []
  const durations = {}
  page.on('pageerror', (error) => consoleErrors.push(error.message))
  page.on('console', (entry) => { if (entry.type() === 'error') consoleErrors.push(entry.text()) })
  page.on('request', (request) => {
    if (request.method() === 'POST' && /\/api\/workflows\/(analyze|compare)$/.test(request.url())) {
      workflowPosts.push(request.url())
    }
  })
  async function screenshot(name, fullPage = true, focus = null) {
    if (portfolio && focus) {
      await focus.evaluate((element) => element.scrollIntoView({ block: 'start' }))
    } else {
      await page.evaluate(() => window.scrollTo(0, 0))
    }
    await page.screenshot({ path: join(output, name), fullPage: fullPage && !portfolio, animations: 'disabled' })
  }
  const navigation = (name) => page.getByRole('navigation').getByRole('link', { name, exact: true })

  await page.goto('/documents')
  for (const filename of ['Synthetic Policy A.pdf', 'Synthetic Policy B.pdf']) {
    const pending = page.waitForResponse((response) => response.url().endsWith('/api/documents/upload'), { timeout: 120_000 })
    await page.getByLabel('PDF file').setInputFiles(join(output, filename))
    const response = await pending
    expect(response.ok()).toBeTruthy()
    await expect(page.getByRole('row').filter({ hasText: filename })).toBeVisible()
    console.log(`Uploaded ${filename}`)
  }

  await navigation('Document Analysis').click()
  await page.getByLabel('Document', { exact: true }).selectOption({ label: 'Synthetic Policy A.pdf' })
  for (const operation of ['Obligations', 'Deadlines', 'Financial requirements', 'Risk indicators']) {
    await page.getByRole('checkbox', { name: new RegExp(operation) }).check()
  }
  const analysisResponse = page.waitForResponse((response) => response.url().endsWith('/api/workflows/analyze'), { timeout: 130_000 })
  const analysisStarted = performance.now()
  await page.getByRole('button', { name: 'Run Analysis' }).click()
  await expect(page.getByText('Analysis in progress')).toBeVisible()
  const analysisHttp = await analysisResponse
  durations.analysis_ms = Math.round(performance.now() - analysisStarted)
  expect(analysisHttp.ok()).toBeTruthy()
  const analysis = await analysisHttp.json()
  expect(['completed', 'partial']).toContain(analysis.status)
  expect(analysis.result.findings.some((item) => item.operation === 'deadlines' && item.deadline_text.includes('14 calendar days'))).toBeTruthy()
  await expect(page.getByRole('heading', { name: 'Analysis results' })).toBeVisible()
  const deadline = page.locator('.finding-card').filter({ hasText: '14 calendar days' }).first()
  await deadline.locator('summary').first().click()
  await expect(deadline.locator('details[open] blockquote')).toContainText('14 calendar days')
  await screenshot('desktop-analysis.png', true, page.getByRole('heading', { name: 'Analysis results' }))
  console.log(`Analysis saved with ${analysis.result.findings.length} findings`)

  await navigation('Document Comparison').click()
  await page.getByLabel('Document A', { exact: true }).selectOption({ label: 'Synthetic Policy A.pdf' })
  await page.getByLabel('Document B', { exact: true }).selectOption({ label: 'Synthetic Policy B.pdf' })
  const compareResponse = page.waitForResponse((response) => response.url().endsWith('/api/workflows/compare'), { timeout: 130_000 })
  const comparisonStarted = performance.now()
  await page.getByRole('button', { name: 'Compare Documents' }).click()
  const comparisonHttp = await compareResponse
  durations.comparison_ms = Math.round(performance.now() - comparisonStarted)
  expect(comparisonHttp.ok()).toBeTruthy()
  const comparison = await comparisonHttp.json()
  const change = comparison.result.findings.find((item) => item.topic === 'Annual leave entitlement')
  expect(change?.document_a_passage).toContain('20')
  expect(change?.document_b_passage).toContain('24')
  expect(comparison.result.findings.some((item) => item.verification_status === 'uncertain')).toBeTruthy()
  const changed = page.locator('.finding-card').filter({ has: page.getByRole('heading', { name: 'Annual leave entitlement' }) })
  await expect(changed.locator('.evidence-side').first()).toContainText('20 paid annual leave days')
  await expect(changed.locator('.evidence-side').last()).toContainText('24 paid annual leave days')
  await changed.locator('summary').first().click()
  await changed.locator('summary').last().click()
  await expect(page.getByRole('heading', { name: 'Possible contradictions' })).toBeVisible()
  await screenshot('desktop-comparison.png', true, changed)
  console.log(`Comparison saved with ${comparison.result.findings.length} findings`)

  await navigation('Workflow History').click()
  await expect(page.locator('.workflow-row')).toHaveCount(2)
  await screenshot('desktop-history.png')
  const exports = []
  for (const [label, record] of [['Analysis', analysis], ['Comparison', comparison]]) {
    await page.locator('.workflow-row').filter({ hasText: label }).click()
    await expect(page.getByRole('heading', { name: `${label} results` })).toBeVisible()
    const persisted = await page.request.get(`/api/workflows/${record.workflow_id}`)
    expect(await persisted.json()).toEqual(record)
    if (portfolio && label === 'Comparison') await screenshot('desktop-exports.png')
    for (const format of ['pdf', 'csv', 'json']) {
      const started = performance.now()
      const pending = page.waitForEvent('download')
      const network = page.waitForResponse((response) => response.url().includes(`/export?format=${format}`))
      await page.getByRole('button', { name: `Download ${format.toUpperCase()} report` }).click()
      const [download, response] = await Promise.all([pending, network])
      expect(response.ok()).toBeTruthy()
      const filename = download.suggestedFilename()
      expect(filename).toBe(`documind-${record.workflow_type}-${record.workflow_id}.${format}`)
      await download.saveAs(join(output, filename))
      const elapsedMs = Math.round(performance.now() - started)
      exports.push({ workflow: label, format, filename, elapsed_ms: elapsedMs, bytes: (await stat(join(output, filename))).size })
      if (format === 'json') {
        const report = JSON.parse(await readFile(join(output, filename), 'utf8'))
        expect(report.workflow.workflow_id).toBe(record.workflow_id)
        expect(report.findings).toHaveLength(record.result.findings.length)
        const actual = report.findings.flatMap((item) => item.citations.map(({ page_number, quote }) => [page_number, quote]))
        const expected = record.result.findings.flatMap((item) => (
          item.evidence || [...item.document_a_citations, ...item.document_b_citations]
        ).map(({ page_number, quote }) => [page_number, quote]))
        expect(actual).toEqual(expected)
      }
    }
    await page.getByRole('main').getByRole('link', { name: 'Workflow History' }).click()
  }
  expect(workflowPosts).toHaveLength(2)

  await navigation('Dashboard').click()
  await expect(page.getByRole('term').filter({ hasText: 'Indexed pages' })).toBeVisible()
  await expect(page.getByRole('definition').nth(1)).toHaveText('12')
  await expect(page.getByText('Backend connected').last()).toBeVisible()
  await expect(page.locator('.recent-workflows .workflow-row')).toHaveCount(2)
  await screenshot('desktop-dashboard.png')
  await navigation('Documents').click()
  await expect(page.getByRole('row').filter({ hasText: 'Synthetic Policy B.pdf' })).toBeVisible()
  if (portfolio) await screenshot('desktop-library.png')
  await page.getByRole('link', { name: 'Ask about Synthetic Policy A.pdf' }).click()
  await page.getByRole('textbox', { name: 'Question' }).fill('How many paid annual leave days do employees receive per year?')
  const answerResponse = page.waitForResponse((response) => response.url().endsWith('/api/rag/ask'), { timeout: 165_000 })
  const ragStarted = performance.now()
  await page.getByRole('button', { name: 'Send' }).click()
  const answer = await (await answerResponse).json()
  durations.rag_ms = Math.round(performance.now() - ragStarted)
  expect(answer.status).toBe('answered')
  expect(answer.answer).toContain('20')
  expect(answer.citations.some((item) => item.page_number === 1 && item.filename === 'Synthetic Policy A.pdf')).toBeTruthy()
  await page.getByRole('button', { name: /Show source/ }).first().click()
  await expect(page.locator('details[open] blockquote')).toContainText('20 paid annual leave days')
  if (portfolio) await screenshot('desktop-assistant.png')

  const viewports = [viewport, { width: 820, height: 1100 }, { width: 390, height: 844 }]
  for (const [index, size] of viewports.entries()) {
    await page.setViewportSize(size)
    await page.goto(`/workflows/${comparison.workflow_id}`)
    if (index === 0 && !server) await page.reload()
    await expect(page.getByRole('heading', { name: 'Comparison results' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(size.width)
    if (index > 0) await screenshot(index === 1 ? 'tablet-comparison.png' : 'mobile-comparison.png')
  }
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await screenshot('mobile-navigation.png', false)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(consoleErrors).toEqual([])
  await writeFile(join(output, 'browser-results.json'), JSON.stringify({
    analysis: { workflow_id: analysis.workflow_id, status: analysis.status, findings: analysis.result.findings.length },
    comparison: { workflow_id: comparison.workflow_id, status: comparison.status, findings: comparison.result.findings.length },
    assistant: { status: answer.status, citations: answer.citations.length },
    exports, durations, viewports, console_errors: consoleErrors,
  }, null, 2))
} finally {
  await browser.close()
  if (server) await new Promise((resolve) => server.httpServer.close(resolve))
}
