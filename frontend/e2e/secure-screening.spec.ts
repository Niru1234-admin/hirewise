import { readFile } from 'node:fs/promises'
import { expect, screenshot, test } from './interview-fixtures'

test('explicit consent, verified replacement, manual review and vacancy weights', async ({ roleSession, seed, request }, info) => {
  const candidate = await roleSession('screening-decline')
  const acceptingCandidate = await roleSession('screening-accept')
  const recruiter = await roleSession('recruiter')
  const apply = '/careers/vacancies/' + seed.vacancyId + '?apply=1'
  const source = await readFile('../backend/test_fixtures/synthetic_scanned_cv.pdf')
  const pdf = (name: string, buffer = source) => ({ name, mimeType: 'application/pdf', buffer })

  await test.step('SCRUM-258-E2E consent choice starts blank and both choices submit', async () => {
    for (const page of [candidate, acceptingCandidate]) {
      await page.goto(apply)
      await expect(page.getByRole('radio', { name: 'Allow AI processing' })).not.toBeChecked()
      await expect(page.getByRole('radio', { name: 'Decline AI processing' })).not.toBeChecked()
    }
    await candidate.getByLabel('First name').fill('Synthetic')
    await candidate.getByLabel('Last name').fill('Manual')
    await candidate.getByLabel('Email').fill('screening-decline@example.com')
    await candidate.locator('#candidate-cv').setInputFiles(pdf('original.pdf'))
    await candidate.getByRole('button', { name: 'Submit Application' }).click()
    await expect(candidate.getByRole('heading', { name: 'Apply for this job' })).toBeVisible()
    await screenshot(candidate, info, 'SCRUM-258-E2E')

    await acceptingCandidate.getByLabel('First name').fill('Synthetic')
    await acceptingCandidate.getByLabel('Last name').fill('Opt In')
    await acceptingCandidate.getByLabel('Email').fill('screening-accept@example.com')
    await acceptingCandidate.locator('#candidate-cv').setInputFiles(pdf('opt-in.pdf'))
    await acceptingCandidate.getByRole('radio', { name: 'Allow AI processing' }).check()
    await acceptingCandidate.getByRole('button', { name: 'Submit Application' }).click()
    await expect(acceptingCandidate.getByRole('heading', { name: 'Application submitted' })).toBeVisible()
  })

  await test.step('SCRUM-262-E2E malformed replacement is refused before preview', async () => {
    await candidate.locator('#candidate-cv').setInputFiles(pdf('unsafe.pdf', Buffer.from('%PDF-1.7\ninvalid\n%%EOF\n')))
    await candidate.getByRole('button', { name: 'Preview selected CV' }).click()
    await expect(candidate.getByRole('alert')).toContainText('Choose a readable')
    await screenshot(candidate, info, 'SCRUM-262-E2E')
  })

  await test.step('SCRUM-256-E2E preview a private image and submit only the replacement', async () => {
    await candidate.locator('#candidate-cv').setInputFiles(pdf('original.pdf'))
    await candidate.getByRole('button', { name: 'Preview selected CV' }).click()
    await expect(candidate.getByRole('img', { name: 'Selected CV page 1' })).toBeVisible()
    await candidate.locator('#candidate-cv').setInputFiles(pdf('replacement.pdf', Buffer.concat([source, Buffer.from('\n')])))
    await expect(candidate.getByRole('img', { name: 'Selected CV page 1' })).toHaveCount(0)
    await candidate.getByRole('button', { name: 'Preview selected CV' }).click()
    await expect(candidate.getByRole('img', { name: 'Selected CV page 1' })).toBeVisible()
    await screenshot(candidate, info, 'SCRUM-256-E2E')
    await candidate.getByRole('radio', { name: 'Decline AI processing' }).check()
    await candidate.getByRole('button', { name: 'Submit Application' }).click()
    await expect(candidate.getByRole('heading', { name: 'Application submitted' })).toBeVisible()
  })

  await test.step('SCRUM-260-E2E recruiter changes and approves weights', async () => {
    await recruiter.goto('/staff/recruiter')
    await recruiter.getByRole('row', { name: /Engineering/ }).getByRole('button', { name: 'View vacancy' }).click()
    await recruiter.getByRole('button', { name: 'View criteria' }).click()
    await recruiter.getByRole('button', { name: 'Edit draft' }).click()
    await recruiter.getByLabel('Weight (%) for skill 1', { exact: true }).fill('80.25')
    await recruiter.getByRole('button', { name: 'Save draft' }).click()
    await expect(recruiter.getByRole('alert')).toContainText('totaling 100.00%')
    await recruiter.getByLabel('Weight (%) for skill 2', { exact: true }).fill('19.75')
    await recruiter.getByRole('button', { name: 'Save draft' }).click()
    await recruiter.getByRole('button', { name: 'Approve criteria' }).click()
    await expect(recruiter.getByText(/Approved version 1 on/)).toBeVisible()
    await screenshot(recruiter, info, 'SCRUM-260-E2E')
  })

  await test.step('SCRUM-259-E2E a manual assessment supports human shortlisting', async () => {
    await recruiter.getByRole('navigation', { name: 'Vacancy detail' }).getByRole('button', { name: 'Applicants' }).click()
    const row = recruiter.getByRole('row', { name: /Synthetic Manual/ })
    await expect(row).toContainText('Manual screening')
    await row.getByRole('button', { name: /Review CV/ }).click()
    await expect(recruiter.getByRole('heading', { name: 'Manual screening' })).toBeVisible()
    await recruiter.getByRole('group', { name: /Python/ }).getByLabel('Finding').selectOption('supported')
    await recruiter.getByLabel('Evidence for Python').fill('Synthetic CV page 1')
    await recruiter.getByRole('group', { name: /SQL/ }).getByLabel('Finding').selectOption('not_established')
    await recruiter.getByLabel('Evidence for SQL').fill('Need more evidence')
    await recruiter.getByLabel('Review notes').fill('Manual assessment recorded.')
    await recruiter.getByRole('button', { name: 'Save manual review' }).click()
    await expect(recruiter.getByText('Manual review saved.')).toBeVisible()
    await screenshot(recruiter, info, 'SCRUM-259-E2E')
    await recruiter.getByRole('button', { name: 'Application progress' }).click()
    await recruiter.getByLabel('Decision reason').fill('Begin human screening.')
    await recruiter.getByRole('button', { name: 'Start screening' }).click()
    await expect(recruiter.getByText('Application stage updated.')).toBeVisible()
    await recruiter.getByLabel('Decision reason').fill('Shortlisted after reviewing the evidence.')
    await recruiter.getByRole('button', { name: 'Shortlist applicant' }).click()
    await expect(recruiter.getByRole('button', { name: 'Shortlist applicant' })).toHaveCount(0)

    const list = await request.get('/api/staff/recruiter/vacancies/' + seed.vacancyId + '/ranked-applicants', {
      headers: { Authorization: 'Bearer recruiter' },
    })
    expect(list.status()).toBe(200)
    expect(await list.json()).toEqual(expect.arrayContaining([
      expect.objectContaining({ candidate_name: 'Synthetic Manual', match_score: null, match_rank: null, status: 'shortlisted' }),
    ]))
  })
})
