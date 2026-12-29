import { randomUUID } from 'node:crypto'
import type { Page } from '@playwright/test'
import type {
  InterviewEvaluationWorkspace, SaveInterviewEvaluation,
} from '../src/components/interviewEvaluationContract'
import { expect, screenshot, test } from './interview-fixtures'

const recruiterAuth = { Authorization: 'Bearer recruiter' }
const interviewerAuth = { Authorization: 'Bearer interviewer' }
const traceQuestion = 'Which observation helped you isolate the fault?'
const traceNotes = 'The candidate did not name a diagnostic step.'

async function openEvaluation(page: Page) {
  await page.getByText('Interview evaluation', { exact: true }).click()
}

test('SCRUM-229/230 interviewer scoring preserves pinned materials, zero, and assignment scope', async ({
  roleSession, seed,
}, info) => {
  const recruiter = await roleSession('recruiter')
  const interviewer = await roleSession('interviewer')
  const other = await roleSession('other-interviewer')
  const vacancy = '/api/staff/recruiter/vacancies/' + seed.preparationVacancyId
  const materials = vacancy + '/interview-plans/1/rounds/2/materials'
  const bookings = vacancy + '/applicants/' + seed.evaluationApplicationId + '/interviews'
  function appointments(minutes: number, interviewerId = seed.users.interviewer) {
    const start = Date.parse(seed.starts) + minutes * 60_000
    return {
      interviewer_id: interviewerId, starts_at: new Date(start).toISOString(),
      ends_at: new Date(start + 30 * 60_000).toISOString(), location: 'Synthetic assessment room',
    }
  }
  const created = await recruiter.request.post(bookings, {
    headers: recruiterAuth, data: { ...appointments(720), plan_version: 1, round_number: 2 },
  })
  expect(created.status(), await created.text()).toBe(201)
  const booking = await created.json()
  const bookingPath = bookings + '/' + booking.id
  const path = '/api/staff/interviewer/interviews/' + booking.id + '/evaluation'
  const invite = await recruiter.request.post(bookingPath + '/invite', {
    headers: recruiterAuth, data: { expected_version: booking.version },
  })
  expect(invite.ok(), await invite.text()).toBeTruthy()
  const invited = await invite.json()

  await interviewer.goto('/staff/interviewer')
  await openEvaluation(interviewer)
  await expect(interviewer.getByText('Materials pending', { exact: true })).toBeVisible()
  const inaccessible = await other.request.get(path, { headers: { Authorization: 'Bearer other-interviewer' } })
  expect(inaccessible.status()).toBe(404)

  const criteria = ['Fault diagnosis', 'Explaining choices'].map(label => ({
    id: randomUUID(), label, description: 'Explain what the observations support.',
    anchors: Array.from({ length: 6 }, (_, value) => ({ value, descriptor: label + ' evidence at level ' + value })),
  }))
  const shared = { criteria, questions: [{ id: randomUUID(), text: traceQuestion,
    criterion_ids: criteria.map(criterion => criterion.id) }] }
  const createdDraft = await recruiter.request.put(materials + '/draft', {
    headers: recruiterAuth, data: { ...shared, expected_revision: 0 },
  })
  expect(createdDraft.ok(), await createdDraft.text()).toBeTruthy()
  const approvedDraft = await recruiter.request.post(materials + '/approve', {
    headers: recruiterAuth, data: { expected_revision: 1 },
  })
  expect(approvedDraft.ok(), await approvedDraft.text()).toBeTruthy()
  const approved = await approvedDraft.json()
  const released = await recruiter.request.post(bookingPath + '/materials/release', {
    headers: recruiterAuth,
    data: { expected_interview_version: invited.version, expected_preparation_revision: 0, materials_version_id: approved.id },
  })
  expect(released.ok(), await released.text()).toBeTruthy()
  const privateEdit = await recruiter.request.put(materials + '/draft', {
    headers: recruiterAuth, data: { ...shared, expected_revision: 1, questions: [
      { ...shared.questions[0], text: 'Private recruiter draft question.' },
    ] },
  })
  expect(privateEdit.ok(), await privateEdit.text()).toBeTruthy()

  await interviewer.getByRole('button', { name: 'Reload evaluation' }).click()
  await expect(interviewer.getByText(traceQuestion)).toBeVisible()
  await expect(interviewer.getByText('Private recruiter draft question.')).toHaveCount(0)
  const score = interviewer.getByLabel('Score for Fault diagnosis')
  const notes = interviewer.getByLabel('Notes for Fault diagnosis')
  const secondScore = interviewer.getByLabel('Score for Explaining choices')
  await expect(score.getByRole('option')).toHaveCount(7)
  await expect(secondScore.locator('option[value="0"]')).toHaveText('0 · Explaining choices evidence at level 0')
  await score.focus()
  await score.press('Home')
  await score.press('ArrowDown')
  await expect(score).toHaveValue('0')
  await interviewer.getByRole('button', { name: 'Save evaluation draft' }).click()
  await expect(interviewer.getByRole('alert')).toHaveText('Add supporting notes for every scored criterion.')
  await expect(notes).toHaveAttribute('aria-invalid', 'true')
  await notes.fill(traceNotes)
  await expect(interviewer.getByText('Unsaved changes', { exact: true })).toBeVisible()
  await interviewer.getByRole('button', { name: 'Save evaluation draft' }).click()
  await expect(interviewer.getByText('Evaluation draft saved.', { exact: true })).toBeVisible()
  await interviewer.reload()
  await openEvaluation(interviewer)
  await expect(score).toHaveValue('0')
  await expect(secondScore).toHaveValue('')
  await expect(notes).toHaveValue(traceNotes)
  await screenshot(interviewer, info, 'partial-draft-after-reload')

  const read = await interviewer.request.get(path, { headers: interviewerAuth })
  expect(read.ok()).toBeTruthy()
  const saved: InterviewEvaluationWorkspace = await read.json()
  expect(saved.evaluation?.entries.map(entry => entry.score)).toEqual([0, null])
  const staleNote = 'A second observation is still missing.'
  await notes.fill(staleNote)
  const later: SaveInterviewEvaluation = {
    expected_interview_version: saved.interview_version, expected_assignment_revision: saved.assignment_revision,
    expected_preparation_revision: saved.preparation_revision, expected_evaluation_revision: 1,
    materials_version_id: approved.id, entries: [
      saved.evaluation!.entries[0], { criterion_id: criteria[1].id, score: 2, notes: 'Explained one trade-off.' },
    ],
  }
  const revision = await interviewer.request.put(path, { headers: interviewerAuth, data: later })
  expect(revision.ok(), await revision.text()).toBeTruthy()
  await interviewer.getByRole('button', { name: 'Save evaluation draft' }).click()
  await expect(interviewer.getByRole('alert')).toContainText('Your edits are still here.')
  await expect(notes).toHaveValue(staleNote)
  await expect(secondScore).toHaveValue('2')
  await screenshot(interviewer, info, 'stale-save-edits-preserved')

  const reassign = await recruiter.request.post(bookingPath + '/reschedule', {
    headers: recruiterAuth,
    data: { expected_version: invited.version, ...appointments(810, seed.users['other-interviewer']) },
  })
  expect(reassign.ok(), await reassign.text()).toBeTruthy()
  const reassigned = await reassign.json()
  await interviewer.getByRole('button', { name: 'Save evaluation draft' }).click()
  await expect(interviewer.getByRole('alert')).toHaveText('An interview is no longer available to you.')
  await expect(notes).toHaveCount(0)
  await expect(interviewer.getByText(traceQuestion)).toHaveCount(0)
  await other.goto('/staff/interviewer')
  await openEvaluation(other)
  await expect(other.getByText(traceQuestion)).toBeVisible()
  await expect(other.getByLabel('Notes for Fault diagnosis')).toHaveValue('')

  const returnAssignment = await recruiter.request.post(bookingPath + '/reschedule', {
    headers: recruiterAuth, data: { expected_version: reassigned.version, ...appointments(900) },
  })
  expect(returnAssignment.ok(), await returnAssignment.text()).toBeTruthy()
  await interviewer.getByRole('button', { name: 'Reload assigned interviews' }).click()
  await openEvaluation(interviewer)
  await expect(interviewer.getByText(traceQuestion)).toBeVisible()
  await expect(notes).toHaveValue('')
  await expect(score).toHaveValue('')
})
