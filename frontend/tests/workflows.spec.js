import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'

const date = '2027-01-01T12:00:00Z'
const documents = ['A', 'B'].map((letter) => ({
  document_id: `document-${letter}`, filename: `Policy ${letter}.pdf`, page_count: 2, chunk_count: 3,
  embedding_model: 'embeddinggemma', created_at: date,
}))
const quote = 'Travel claims must arrive promptly. <strong>Exact text</strong>'
const evidence = (doc, text, page = 1) => ({
  chunk_id: `${doc.document_id}-${page}`, document_id: doc.document_id, filename: doc.filename, page_number: page, quote: text,
})
const coverage = (document, complete = true) => ({
  document, complete, structured_sections_complete: false,
  inspected_chunks: complete ? 3 : 1, inspected_pages: complete ? [1, 2] : [1],
})
const base = { created_at: date, completed_at: date, duration_ms: 1200, error: null, steps: [] }
const analysis = {
  ...base, workflow_id: 'analysis-1', workflow_type: 'analyze', status: 'partial', document_id: documents[0].document_id,
  operations: ['deadlines'], result: {
    coverage: coverage(documents[0], false), operations: ['deadlines'], partial: true,
    limitations: ['Only one page was inspected.'], model_requests: 0, rejected_candidates: 0,
    findings: [{
      operation: 'deadlines', title: 'Unresolved reporting deadline', description: 'Timing is unresolved.',
      kind: 'unresolved', deadline_text: 'promptly', calendar_date: null, reference_text: null,
      verification_status: 'needs_review', evidence: [evidence(documents[0], quote)],
    }],
  },
}
const comparison = {
  ...base, workflow_id: 'comparison-1', workflow_type: 'compare', status: 'completed',
  document_a_id: documents[0].document_id, document_b_id: documents[1].document_id,
  result: {
    document_a: coverage(documents[0]), document_b: coverage(documents[1]), limitations: [], model_requests: 0,
    findings: [{
      finding_type: 'changed', topic: 'Annual leave',
      explanation: 'The cited values differ.', verification_status: 'verified',
      document_a_passage: '20 days', document_b_passage: '24 days',
      document_a_citations: [evidence(documents[0], 'Employees receive 20 days.', 2)],
      document_b_citations: [evidence(documents[1], 'Employees receive 24 days.', 2)],
    }],
  },
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok' } }))
  await page.route('**/api/documents', (route) => route.fulfill({ json: documents }))
  await page.route('**/api/documents/stats', (route) => route.fulfill({
    json: { document_count: 2, indexed_page_count: 3, indexed_chunk_count: 6 },
  }))
  await page.route('**/api/workflows?*', (route) => route.fulfill({ json: [] }))
})

test('analysis selects a document and operations, prevents duplicate submissions, and shows partial evidence', async ({ page }) => {
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const requests = []
  await page.route('**/api/workflows/analyze', async (route) => {
    requests.push(route.request().postDataJSON())
    await gate
    await route.fulfill({ status: 201, json: analysis })
  })
  await page.goto('/analysis')
  const run = page.getByRole('button', { name: 'Run Analysis' })
  await expect(run).toBeDisabled()
  await page.getByLabel('Document', { exact: true }).selectOption(documents[0].document_id)
  await expect(page.getByText('Indexed chunks', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Select all', exact: true }).click()
  await expect(page.getByText('5 of 5 selected')).toBeVisible()
  await page.getByRole('button', { name: 'Deselect all' }).click()
  await expect(run).toBeDisabled()
  await page.getByRole('checkbox', { name: /Deadlines/ }).check()
  await run.click()
  try {
    await expect(page.getByText('Analysis in progress')).toBeVisible()
    await expect(page.getByLabel('Elapsed execution time')).toBeVisible()
    await expect(run).toBeDisabled()
    await expect(page.getByLabel('Document', { exact: true })).toBeDisabled()
    expect(requests).toEqual([{ document_id: 'document-A', operations: ['deadlines'] }])
  } finally {
    release()
  }
  await expect(page.getByText('Partial results or limited document coverage')).toBeVisible()
  await expect(page.getByText('Only one page was inspected.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Deadlines', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Obligations', exact: true })).toHaveCount(0)
  const source = page.locator('details').filter({ hasText: 'Policy A.pdf' })
  await expect(source.locator('blockquote')).toBeHidden()
  await source.locator('summary').focus()
  await page.keyboard.press('Enter')
  await expect(source.locator('blockquote')).toHaveText(quote)
  await expect(source.locator('blockquote strong')).toHaveCount(0)
})

test('comparison rejects identical documents, swaps them, and displays both sources', async ({ page }) => {
  await page.route('**/api/workflows/compare', async (route) => {
    expect(route.request().postDataJSON()).toEqual({ document_a_id: 'document-A', document_b_id: 'document-B' })
    await route.fulfill({ status: 201, json: comparison })
  })
  await page.goto('/comparison')
  const a = page.getByLabel('Document A', { exact: true })
  const b = page.getByLabel('Document B', { exact: true })
  await a.selectOption('document-B')
  await b.selectOption('document-B')
  await expect(page.getByRole('alert')).toContainText('Choose two different PDFs')
  await expect(page.getByRole('button', { name: 'Compare Documents' })).toBeDisabled()
  await b.selectOption('document-A')
  await page.getByRole('button', { name: 'Swap' }).click()
  await expect(a).toHaveValue('document-A')
  await expect(b).toHaveValue('document-B')
  await page.getByRole('button', { name: 'Compare Documents' }).click()
  await expect(page.getByRole('heading', { name: 'Modified values and wording' })).toBeVisible()
  await expect(page.locator('.evidence-side').nth(0)).toContainText('20 days')
  await expect(page.locator('.evidence-side').nth(1)).toContainText('24 days')
})

test('workflow timeout directs the user to history', async ({ page }) => {
  await page.route('**/api/workflows/analyze', (route) => route.fulfill({ status: 504, json: { detail: 'Timed out' } }))
  await page.goto('/analysis')
  await page.getByLabel('Document', { exact: true }).selectOption('document-A')
  await page.getByRole('checkbox', { name: /Deadlines/ }).check()
  await page.getByRole('button', { name: 'Run Analysis' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('may still have completed or saved the workflow')
  await expect(alert.getByRole('link', { name: 'Workflow History' })).toHaveAttribute('href', '/workflows')
})

test('history paginates, filters the current page, refreshes and reopens persisted failure without a POST', async ({ page }) => {
  const failed = { ...analysis, workflow_id: 'failed-1', status: 'failed', result: null, error: { code: 'timeout', message: 'Execution timed out.' } }
  const offsets = []
  await page.route('**/api/workflows?*', (route) => {
    const params = new URL(route.request().url()).searchParams
    expect(params.get('limit')).toBe('11')
    const offset = Number(params.get('offset'))
    offsets.push(offset)
    return route.fulfill({ json: offset ? [failed] : [
      analysis, comparison, ...Array.from({ length: 9 }, (_, index) => ({ ...comparison, workflow_id: `other-${index}` })),
    ] })
  })
  await page.route('**/api/workflows/failed-1', (route) => route.fulfill({ json: failed }))
  const posts = []
  page.on('request', (request) => { if (request.method() === 'POST') posts.push(request.url()) })
  await page.goto('/workflows')
  await expect(page.locator('.workflow-row')).toHaveCount(10)
  await page.getByLabel('Workflow type').selectOption('analyze')
  await page.getByLabel('Status', { exact: true }).selectOption('partial')
  await expect(page.locator('.workflow-row')).toHaveCount(1)
  await expect(page.getByText('1 of 10 shown')).toBeVisible()
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page.getByRole('heading', { name: 'No matches on this page' })).toBeVisible()
  await page.getByLabel('Status', { exact: true }).selectOption('failed')
  await page.getByRole('button', { name: 'Refresh history' }).click()
  await page.locator('.workflow-row').click()
  await expect(page.getByRole('heading', { name: 'Saved workflow' })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('Execution timed out.')
  expect(offsets).toEqual([0, 10, 10])
  expect(posts).toEqual([])
})

test('historical partial results download all formats and surface download errors', async ({ page }) => {
  await page.route('**/api/workflows/analysis-1', (route) => route.fulfill({ json: analysis }))
  const bodies = { pdf: '%PDF-1.7', csv: 'source,page', json: '{"report_schema_version":1}' }
  let fail = false
  await page.route('**/api/workflows/analysis-1/export?*', (route) => {
    const format = new URL(route.request().url()).searchParams.get('format')
    if (fail) return route.fulfill({ status: 409, json: { detail: 'The workflow has no exportable result.' } })
    const type = { pdf: 'application/pdf', csv: 'text/csv', json: 'application/json' }[format]
    const filename = format === 'json' ? '../unsafe.json' : `policy-report.${format}`
    return route.fulfill({ contentType: type, body: bodies[format], headers: { 'Content-Disposition': `attachment; filename="${filename}"` } })
  })
  await page.goto('/workflows/analysis-1')
  await expect(page.getByRole('heading', { name: 'Unresolved reporting deadline' })).toBeVisible()
  for (const [format, content] of Object.entries(bodies)) {
    const pending = page.waitForEvent('download')
    await page.getByRole('button', { name: `Download ${format.toUpperCase()} report` }).click()
    const download = await pending
    expect(download.suggestedFilename()).toBe(format === 'json' ? 'documind-analysis-1.json' : `policy-report.${format}`)
    expect(await readFile(await download.path(), 'utf8')).toBe(content)
  }
  fail = true
  await page.getByRole('button', { name: 'Download PDF report' }).click()
  await expect(page.getByRole('alert')).toContainText('The workflow has no exportable result.')
})

test('navigation adapts to desktop, tablet and mobile and supports keyboard dismissal', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 850 })
  await page.goto('/')
  await expect(page.getByRole('navigation')).toBeVisible()
  await expect(page.getByRole('link', { name: 'AI Assistant', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Open navigation' })).toBeHidden()
  await expect(page.getByText('Indexed pages', { exact: true })).toBeVisible()
  for (const width of [820, 390]) {
    await page.setViewportSize({ width, height: 850 })
    const toggle = page.getByRole('button', { name: 'Open navigation' })
    await toggle.focus()
    await page.keyboard.press('Enter')
    const drawer = page.getByRole('dialog', { name: 'Workspace navigation' })
    await expect(drawer).toBeVisible()
    await expect(drawer.getByRole('link', { name: 'Document Comparison' })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(drawer).toBeHidden()
    await toggle.click()
    await drawer.getByRole('link', { name: 'Document Analysis' }).click()
    await expect(page.getByRole('heading', { name: 'Document Analysis' })).toBeVisible()
    await expect(drawer).toBeHidden()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  }
})
