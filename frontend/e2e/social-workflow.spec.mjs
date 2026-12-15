import { test, expect } from '@playwright/test'

import { ACCOUNT, DAY, JOB, mockSocial } from './social-mocks.mjs'

async function draft(page, state) {
  await expect(page.getByRole('heading', { name: 'Review and schedule posts' })).toBeVisible()
  try {
    await expect(page.locator('#social-authoring-day option')).toHaveCount(2, {timeout: 12000})
  } catch (error) {
    console.log('SOCIAL_MOCK_DIAGNOSTICS', JSON.stringify({
      reads: state.reads, unexpected: state.unexpected,
      messages: await page.getByRole('alert').allTextContents(),
      dayOptions: await page.locator('#social-authoring-day option').allTextContents(),
    }))
    throw error
  }
  await page.locator('#social-authoring-day').selectOption(DAY)
  await page.locator('#social-authoring-account').selectOption(ACCOUNT)
  await page.locator('#social-authoring-date').fill('2027-02-01')
  await page.getByRole('button', { name: 'Save publishing draft' }).click()
  await expect(page.getByRole('article').getByText('Review this offer before publication', { exact: true })).toBeVisible()
}

test('mock-only retailer creates, revises, explicitly re-reviews, approves; no provider call', async ({ page }) => {
  const state = await mockSocial(page)
  await page.goto('/social')
  await draft(page, state)
  await expect(page.getByRole('button', { name: 'Approve and reserve publishing quota' })).toBeDisabled()
  await page.getByRole('button', { name: 'Edit draft / reschedule' }).click()
  await page.locator('#social-revise-caption-' + JOB).fill('Revised and checked sale copy')
  await page.locator('#social-revise-date-' + JOB).fill('2027-02-02')
  await page.locator('#social-revise-time-' + JOB).fill('10:30')
  await page.getByRole('button', { name: 'Save revised draft' }).click()
  await expect(page.getByRole('article').getByText('Revised and checked sale copy', { exact: true })).toBeVisible()
  expect(state.jobs[0].revision).toBe(2)
  await page.getByRole('checkbox', { name: /reviewed this exact text/ }).check()
  await page.getByRole('button', { name: 'Approve and reserve publishing quota' }).click()
  await expect(page.getByText('linkedin · APPROVED')).toBeVisible()
  const edits = state.writes.filter(w => w.path.endsWith('/revise'))
  const approvals = state.writes.filter(w => w.path.endsWith('/approve'))
  expect(edits).toHaveLength(1)
  expect(edits[0].body.revision).toBe(1)
  expect(approvals).toHaveLength(1)
  expect(approvals[0].body.revision).toBe(2)
  expect(state.writes.every(w => w.authorization === 'Bearer offline-social-user-jwt')).toBe(true)
  expect(state.external).toEqual([])
})

test('quota denial remains visible and viewer never gets browser authoring controls', async ({ page }) => {
  const state = await mockSocial(page, { quotaDenied: true })
  await page.goto('/social')
  await draft(page, state)
  await page.getByRole('checkbox', { name: /reviewed this exact text/ }).check()
  await page.getByRole('button', { name: 'Approve and reserve publishing quota' }).click()
  await expect(page.getByRole('alert')).toContainText('publishing quota')
  expect(state.jobs[0].status).toBe('DRAFT')
  await page.getByRole('button', { name: 'Cancel unsent job' }).click()
  await expect(page.getByText('linkedin · DRAFT')).toHaveCount(0)
  expect(state.writes.filter(w => w.path.endsWith('/cancel'))).toHaveLength(1)

  // Fresh isolated browser context cannot inherit the owner's JWT.
  const viewer = await page.context().newPage()
  const viewerState = await mockSocial(viewer, { role: 'VIEWER' })
  await viewer.goto('/social')
  await expect(viewer.getByText('A business OWNER or EDITOR is required')).toBeVisible()
  await expect(viewer.getByRole('button', { name: 'Save publishing draft' })).toBeDisabled()
  expect(viewerState.writes).toHaveLength(0)
  await viewer.close()
})
