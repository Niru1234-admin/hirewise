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


test('SCRUM-231 confirms, retries and reviews a read-only completed evaluation', async ({ roleSession, seed }, info) => {
  const recruiter = await roleSession('recruiter')
  const interviewer = await roleSession('interviewer')
  const vacancy = '/api/staff/recruiter/vacancies/' + seed.preparationVacancyId
  const bookings = vacancy + '/applicants/' + seed.evaluationApplicationId + '/interviews'
  const materials = vacancy + '/interview-plans/1/rounds/2/materials'
  const start = Date.parse(seed.starts) + 7_200_000
  const booking = await recruiter.request.post(bookings, {
    headers: recruiterAuth,
    data: { plan_version: 1, round_number: 2, interviewer_id: seed.users.interviewer,
      starts_at: new Date(start).toISOString(), ends_at: new Date(start + 1_800_000).toISOString(),
      location: 'Synthetic assessment room' },
  })
  expect(booking.status(), await booking.text()).toBe(201)
  const { id, version } = await booking.json()
  const bookingPath = bookings + '/' + id
  const invitation = await recruiter.request.post(bookingPath + '/invite', {
    headers: recruiterAuth, data: { expected_version: version },
  })
  expect(invitation.ok(), await invitation.text()).toBeTruthy()

  const criteria = ['Fault diagnosis', 'Explaining choices'].map(label => ({
    id: randomUUID(), label, description: 'Explain what the observations support.',
    anchors: Array.from({ length: 6 }, (_, value) => ({ value, descriptor: label + ' evidence at level ' + value })),
  }))
  const draft = await recruiter.request.put(materials + '/draft', {
    headers: recruiterAuth, data: { expected_revision: 0, criteria,
      questions: [{ id: randomUUID(), text: traceQuestion, criterion_ids: criteria.map(criterion => criterion.id) }] },
  })
  expect(draft.ok(), await draft.text()).toBeTruthy()
  const approval = await recruiter.request.post(materials + '/approve', {
    headers: recruiterAuth, data: { expected_revision: 1 },
  })
  expect(approval.ok(), await approval.text()).toBeTruthy()
  const released = await recruiter.request.post(bookingPath + '/materials/release', {
    headers: recruiterAuth,
    data: { expected_interview_version: (await invitation.json()).version, expected_preparation_revision: 0,
      materials_version_id: (await approval.json()).id },
  })
  expect(released.ok(), await released.text()).toBeTruthy()

  await recruiter.goto('/staff/recruiter')
  await recruiter.getByRole('button', { name: 'Applicants', exact: true }).click()
  await recruiter.getByRole('combobox', { name: 'Vacancy' }).selectOption(seed.preparationVacancyId)
  await recruiter.getByRole('row', { name: /Other Example/ }).getByRole('button', { name: /View application/ }).click()
  await recruiter.getByRole('button', { name: 'Interviews', exact: true }).click()
  const review = recruiter.getByText('Completed evaluation', { exact: true })
  await review.click()
  await expect(recruiter.getByText('No evaluation has been submitted.')).toBeVisible()
  await review.click()

  await interviewer.goto('/staff/interviewer')
  await openEvaluation(interviewer)
  const confirm = interviewer.getByRole('checkbox', { name: 'I confirm that the assessment took place.' })
  const submit = interviewer.getByRole('button', { name: 'Submit evaluation', exact: true })
  const save = interviewer.getByRole('button', { name: 'Save evaluation draft' })
  await expect(confirm).toBeDisabled()
  const startRecorded = await interviewer.request.post('http://127.0.0.1:8017/__playwright/interviews/' + id + '/record-start')
  expect(await startRecorded.json()).toEqual({ updated: true })
  await interviewer.getByRole('button', { name: 'Reload evaluation' }).click()
  await interviewer.getByLabel('Score for Fault diagnosis').selectOption('0')
  await interviewer.getByLabel('Notes for Fault diagnosis').fill(traceNotes)
  await save.click()
  await expect(interviewer.getByText('Evaluation draft saved.', { exact: true })).toBeVisible()
  await expect(confirm).toBeDisabled()
  await expect(interviewer.getByLabel('Score for Explaining choices')).toHaveValue('')

  await interviewer.getByLabel('Score for Explaining choices').selectOption('5')
  await interviewer.getByLabel('Notes for Explaining choices').fill('Explained the trade-off and verified the outcome.')
  await expect(confirm).toBeDisabled()
  await save.click()
  await expect(confirm).toBeEnabled()
  await expect(submit).toBeDisabled()
  await confirm.focus()
  await confirm.press('Space')
  await expect(confirm).toBeChecked()
  await expect(submit).toBeEnabled()

  await interviewer.route('**/evaluation/submit', async route => {
    const first = await route.fetch()
    expect(first.status()).toBe(200)
    await route.abort()
  }, { times: 1 })
  await submit.click()
  await expect(interviewer.getByRole('alert')).toContainText('Try submitting again')
  await submit.click()
  await expect(interviewer.getByRole('region', { name: 'Submitted evaluation' })).toBeVisible()
  await expect(interviewer.getByText('0 / 5', { exact: false })).toBeVisible()
  await expect(interviewer.getByRole('button', { name: 'Save evaluation draft' })).toHaveCount(0)
  await expect(confirm).toHaveCount(0)
  await interviewer.reload()
  await openEvaluation(interviewer)
  await expect(interviewer.getByText(traceNotes)).toBeVisible()
  await expect(interviewer.getByRole('region', { name: 'Submitted evaluation' })).toContainText('Assessment confirmed')
  await screenshot(interviewer, info, 'submitted-interview-evaluation')

  await review.click()
  const completed = recruiter.getByRole('region', { name: 'Submitted evaluation' })
  await expect(completed).toContainText(traceNotes)
  await expect(completed).toContainText('5 / 5')
  await expect(recruiter.getByText(traceQuestion)).toBeVisible()
  await expect(completed.getByRole('textbox')).toHaveCount(0)
  await screenshot(recruiter, info, 'recruiter-completed-evaluation')
})
