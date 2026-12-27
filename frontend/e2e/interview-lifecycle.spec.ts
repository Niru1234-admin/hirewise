import { expect, screenshot, test } from './interview-fixtures'

function utcInput(start: string, minutes: number) {
  return new Date(Date.parse(start) + minutes * 60_000).toISOString().slice(0, 19)
}

test('recruiter, candidate, and interviewer complete the Sprint 2 interview lifecycle', async ({ roleSession, seed, request }, info) => {
  const recruiter = await roleSession('recruiter')
  const candidate = await roleSession('candidate')
  const interviewer = await roleSession('interviewer')
  const otherInterviewer = await roleSession('other-interviewer')
  const application = '/candidate?view=applications&application=' + seed.applicationId
  const rolePath = '/staff/interviewer'
  const round = 'Round 1 · Technical conversation v1'

  await test.step('SCRUM-223-E2E schedule a shortlisted candidate from the vacancy plan', async () => {
    await recruiter.goto('/staff/recruiter')
    await recruiter.getByRole('button', { name: 'Applicants', exact: true }).click()
    await recruiter.getByRole('combobox', { name: 'Vacancy' }).selectOption(seed.vacancyId)
    await recruiter.getByRole('row', { name: /Candidate Example/ })
      .getByRole('button', { name: /View application/ }).click()
    await recruiter.getByRole('button', { name: 'Interviews', exact: true }).click()
    await recruiter.getByRole('button', { name: 'Schedule interview', exact: true }).click()
    const form = recruiter.getByRole('form', { name: 'Schedule interview' })
    await form.getByRole('combobox', { name: 'Round', exact: true }).selectOption('1')
    await form.getByRole('combobox', { name: 'Interviewer' }).selectOption(seed.users.interviewer)
    await form.getByLabel('Start (UTC)').fill(utcInput(seed.starts, 0))
    await form.getByLabel('End (UTC)').fill(utcInput(seed.starts, 30))
    await form.getByLabel('Meeting link').fill('https://meet.google.com/abc-defg-hij')
    await form.getByRole('button', { name: 'Schedule interview' }).click()
    await expect(recruiter.getByRole('heading', { name: round })).toBeVisible()
    await expect(recruiter.getByText('Scheduled', { exact: true })).toBeVisible()
    await screenshot(recruiter, info, 'SCRUM-223-E2E')
  })

  await test.step('SCRUM-257-E2E list only the signed-in interviewer assignments', async () => {
    await interviewer.goto(rolePath)
    await expect(interviewer.getByRole('heading', { name: round })).toBeVisible()
    await expect(interviewer.getByText('Candidate Example', { exact: true })).toBeVisible()
    await expect(interviewer.getByRole('link', { name: 'Join meeting' })).toBeVisible()
    await otherInterviewer.goto(rolePath)
    await expect(otherInterviewer.getByText('No interviews have been assigned to you.')).toBeVisible()
    await screenshot(interviewer, info, 'SCRUM-257-E2E')
  })

  await test.step('SCRUM-224-E2E publish the invitation and queue the candidate email', async () => {
    await candidate.goto(application)
    await expect(candidate.getByText('No interview invitations yet.')).toBeVisible()
    await recruiter.getByRole('button', { name: 'Send invitation' }).click()
    await recruiter.getByRole('form', { name: 'Send invitation' }).getByRole('button', { name: 'Send invitation' }).click()
    await expect(recruiter.getByText('Invitation queued.', { exact: true })).toBeVisible()
    await expect(recruiter.getByText('Email status: Queued for delivery')).toBeVisible()
    await screenshot(recruiter, info, 'SCRUM-224-E2E')
  })

  await test.step('SCRUM-222-E2E show the owner their invitation and meeting details', async () => {
    await candidate.reload()
    await expect(candidate.getByRole('heading', { name: 'Interview invitations' })).toBeVisible()
    await expect(candidate.getByRole('heading', { name: round })).toBeVisible()
    await expect(candidate.getByRole('link', { name: 'Join meeting' }))
      .toHaveAttribute('href', 'https://meet.google.com/abc-defg-hij')
    const other = await roleSession('other')
    await other.goto(application)
    await expect(other.getByText('This application is unavailable.')).toBeVisible()
    await screenshot(candidate, info, 'SCRUM-222-E2E')
  })

  await test.step('Show terminal email failure to the recruiter', async () => {
    const response = await request.post('http://127.0.0.1:8017/__playwright/fail-next-delivery')
    expect(await response.json()).toEqual({ processed: true })
    await recruiter.getByRole('button', { name: 'Reload interviews' }).click()
    await expect(recruiter.getByText('Email status: Delivery failed')).toBeVisible()
    await expect(recruiter.getByText('Failed email delivery: invitation')).toBeVisible()
    await screenshot(recruiter, info, 'terminal-email-failure')
  })

  await test.step('SCRUM-225-E2E reschedule and reassign the interview', async () => {
    await recruiter.getByRole('button', { name: 'Reschedule', exact: true }).click()
    const form = recruiter.getByRole('form', { name: 'Reschedule' })
    await form.getByRole('combobox', { name: 'Interviewer' }).selectOption(seed.users['other-interviewer'])
    await form.getByLabel('Start (UTC)').fill(utcInput(seed.starts, 60))
    await form.getByLabel('End (UTC)').fill(utcInput(seed.starts, 90))
    await form.getByRole('combobox', { name: 'Meeting type' }).selectOption('in-person')
    await form.getByLabel('Location').fill('Conference room A')
    await form.getByRole('button', { name: 'Reschedule' }).click()
    await expect(recruiter.getByText('Conference room A', { exact: true })).toBeVisible()
    await expect(recruiter.getByText('Failed email delivery: invitation')).toBeVisible()
    await candidate.reload()
    await expect(candidate.getByText('Conference room A', { exact: true })).toBeVisible()
    await interviewer.reload()
    await expect(interviewer.getByText('No interviews have been assigned to you.')).toBeVisible()
    await otherInterviewer.reload()
    await expect(otherInterviewer.getByRole('heading', { name: round })).toBeVisible()
    await screenshot(candidate, info, 'SCRUM-225-E2E')
  })

  await test.step('SCRUM-226-E2E cancel, remove join details, and show the reason', async () => {
    await recruiter.getByRole('button', { name: 'Cancel interview', exact: true }).click()
    const form = recruiter.getByRole('form', { name: 'Cancel interview' })
    await form.getByLabel('Cancellation reason').fill('The panel is unavailable.')
    await form.getByRole('button', { name: 'Confirm cancellation' }).click()
    await expect(recruiter.getByText('Cancelled', { exact: true })).toBeVisible()
    await expect(recruiter.getByText('Email status: Queued for delivery')).toBeVisible()
    await candidate.reload()
    await expect(candidate.getByText('Cancelled', { exact: true })).toBeVisible()
    await expect(candidate.getByText('The panel is unavailable.', { exact: true })).toBeVisible()
    await expect(candidate.getByRole('link', { name: 'Join meeting' })).toHaveCount(0)
    await expect(candidate.getByText('Conference room A', { exact: true })).toHaveCount(0)
    await screenshot(candidate, info, 'SCRUM-226-E2E')
  })

  await test.step('Keep the pinned round list and refresh the invitation on withdrawal', async () => {
    const updated = await recruiter.request.put(`/api/staff/recruiter/vacancies/${seed.vacancyId}/interview-rounds`, {
      headers: { Authorization: 'Bearer recruiter' },
      data: { expected_version: 1, rounds: [] },
    })
    expect(updated.ok()).toBeTruthy()
    await recruiter.getByRole('button', { name: 'Reload interviews' }).click()
    await recruiter.getByRole('button', { name: 'Schedule interview', exact: true }).click()
    const form = recruiter.getByRole('form', { name: 'Schedule interview' })
    await form.getByRole('combobox', { name: 'Round', exact: true }).selectOption({ label: '2. Practical task' })
    await form.getByRole('combobox', { name: 'Interviewer' }).selectOption(seed.users.interviewer)
    await form.getByLabel('Start (UTC)').fill(utcInput(seed.starts, 120))
    await form.getByLabel('End (UTC)').fill(utcInput(seed.starts, 150))
    await form.getByLabel('Meeting link').fill('https://meet.google.com/abc-defg-hij')
    await form.getByRole('button', { name: 'Schedule interview' }).click()
    await recruiter.getByRole('button', { name: 'Send invitation' }).click()
    await recruiter.getByRole('form', { name: 'Send invitation' }).getByRole('button', { name: 'Send invitation' }).click()
    await expect(recruiter.getByText('Invitation queued.', { exact: true })).toBeVisible()

    await candidate.reload()
    await expect(candidate.getByRole('link', { name: 'Join meeting' })).toBeVisible()
    await candidate.getByRole('button', { name: 'Withdraw application' }).click()
    await candidate.getByRole('button', { name: 'Withdraw', exact: true }).click()
    await expect(candidate.getByText('The application was withdrawn.', { exact: true })).toBeVisible()
    await expect(candidate.getByRole('link', { name: 'Join meeting' })).toHaveCount(0)
    await recruiter.getByRole('button', { name: 'Reload interviews' }).click()
    await expect(recruiter.getByText('The application was withdrawn.', { exact: true })).toBeVisible()
    await expect(recruiter.getByRole('button', { name: 'Schedule interview' })).toHaveCount(0)
    await screenshot(candidate, info, 'withdrawal-cancels-invitation')
  })
})
