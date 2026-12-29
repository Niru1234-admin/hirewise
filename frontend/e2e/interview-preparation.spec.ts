import { expect, test } from './interview-fixtures'

test('a recruiter prepares and releases approved manual materials for an existing booking', async ({ roleSession, seed }) => {
  const recruiter = await roleSession('recruiter')
  const candidate = await roleSession('candidate')
  const candidateApplication = '/candidate?view=applications&application=' + seed.preparationApplicationId
  const bookingPath = '/api/staff/recruiter/vacancies/' + seed.preparationVacancyId +
    '/applicants/' + seed.preparationApplicationId + '/interviews'
  const start = Date.parse(seed.starts) + 240 * 60_000
  const booked = await recruiter.request.post(bookingPath, {
    headers: { Authorization: 'Bearer recruiter' },
    data: {
      plan_version: 1, round_number: 1, interviewer_id: seed.users.interviewer,
      starts_at: new Date(start).toISOString(), ends_at: new Date(start + 30 * 60_000).toISOString(),
      location: 'Interview room',
    },
  })
  expect(booked.status()).toBe(201)

  await candidate.goto(candidateApplication)
  await candidate.getByRole('button', { name: 'Allow interview AI' }).click()
  await expect(candidate.getByText('Current choice: Allowed.')).toBeVisible()
  await candidate.getByRole('button', { name: 'Withdraw interview AI consent' }).click()
  await expect(candidate.getByText('Current choice: Declined.')).toBeVisible()

  await recruiter.goto('/staff/recruiter')
  await recruiter.getByRole('button', { name: 'Applicants', exact: true }).click()
  await recruiter.getByRole('combobox', { name: 'Vacancy' }).selectOption(seed.preparationVacancyId)
  await recruiter.getByRole('row', { name: /Candidate Example/ })
    .getByRole('button', { name: /View application/ }).click()
  await recruiter.getByRole('button', { name: 'Interviews', exact: true }).click()
  await recruiter.getByText('Interview preparation', { exact: true }).click()
  await expect(recruiter.getByText('Materials pending release.')).toBeVisible()
  await recruiter.getByRole('button', { name: 'Shared materials for this round' }).click()
  await recruiter.getByRole('button', { name: 'Start manual draft' }).click()
  await recruiter.getByLabel('Criterion 1 name').fill('Explains design decisions')
  await recruiter.getByLabel('Criterion 1 description').fill('Connects the decision to evidence.')
  await recruiter.getByText('Score descriptors', { exact: true }).click()
  for (const [value, label] of [
    'No demonstrated evidence', 'Limited', 'Developing', 'Meets expectations', 'Exceeds expectations', 'Exceptional',
  ].entries()) {
    await recruiter.getByLabel(value + ' · ' + label).fill('Observable evidence at level ' + value)
  }
  await recruiter.getByLabel('Question 1 text').fill('What evidence informed your design decision?')
  await recruiter.getByRole('button', { name: 'Save materials draft' }).click()
  await expect(recruiter.getByText('Draft saved.', { exact: true })).toBeVisible()
  await recruiter.getByRole('button', { name: 'Approve materials', exact: true }).click()
  await expect(recruiter.getByText('Materials approved.', { exact: true })).toBeVisible()
  await recruiter.getByLabel('Question 1 text').fill('How did you verify the design evidence?')
  await recruiter.getByRole('button', { name: 'Save materials draft' }).click()
  await expect(recruiter.getByText('Changes need approval', { exact: true })).toBeVisible()
  await recruiter.getByRole('button', { name: 'Approve materials', exact: true }).click()
  await expect(recruiter.getByText('Latest approved materials · v2')).toBeVisible()

  await recruiter.getByRole('button', { name: 'Reload preparation' }).click()
  await recruiter.getByRole('button', { name: 'Start manual follow-ups' }).click()
  await expect(recruiter.getByRole('button', { name: 'Generate follow-ups' })).toHaveCount(0)
  await recruiter.getByLabel('Follow-up 1 text').fill('What trade-offs emerged?')
  await recruiter.getByRole('button', { name: 'Save follow-up draft' }).click()
  await expect(recruiter.getByText('Follow-up draft saved.', { exact: true })).toBeVisible()
  await recruiter.getByRole('button', { name: 'Approve follow-ups', exact: true }).click()
  await expect(recruiter.getByText('Follow-ups approved.', { exact: true })).toBeVisible()
  await recruiter.getByRole('button', { name: 'Release approved materials' }).click()
  await expect(recruiter.getByText('Released materials v2 · Preparation revision 1')).toBeVisible()
  await expect(recruiter.getByRole('button', { name: 'Send invitation' })).toBeVisible()
})
