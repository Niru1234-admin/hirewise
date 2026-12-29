import { test as base, expect, type BrowserContext, type Page, type TestInfo } from '@playwright/test'

type Role = 'recruiter' | 'candidate' | 'interviewer' | 'other-interviewer' | 'other' | 'screening-accept' | 'screening-decline'
type Seed = {
  users: Record<Role, string>
  applicationId: string
  vacancyId: string
  preparationApplicationId: string
  preparationVacancyId: string
  evaluationApplicationId: string
  starts: string
}
type RoleSession = (role: Role) => Promise<Page>

export const test = base.extend<{ seed: Seed; roleSession: RoleSession }>({
  seed: async ({ request }, provide) => {
    const response = await request.post('http://127.0.0.1:8017/__playwright/reset')
    expect(response.ok()).toBeTruthy()
    await provide(await response.json())
  },
  roleSession: async ({ browser, baseURL, seed }, provide) => {
    const contexts: BrowserContext[] = []
    if (!baseURL) throw new Error('A local Playwright base URL is required.')
    try {
      await provide(async role => {
        const email = role + '@example.test'
        const user = { id: seed.users[role], email, aud: 'authenticated', role: 'authenticated',
          app_metadata: {}, user_metadata: {}, created_at: '2025-01-01T00:00:00Z' }
        const session = { user, access_token: role, refresh_token: 'synthetic-refresh',
          token_type: 'bearer', expires_in: 3600, expires_at: Math.floor(Date.now() / 1000) + 3600 }
        const context = await browser.newContext({
          baseURL,
          storageState: {
            cookies: [],
            origins: [{
              origin: baseURL,
              localStorage: [{ name: 'sb-127-auth-token', value: JSON.stringify(session) }],
            }],
          },
        })
        context.setDefaultTimeout(10_000)
        contexts.push(context)
        await context.route('http://127.0.0.1:54321/auth/v1/**', route => route.fulfill({
          json: route.request().url().endsWith('/user') ? user : {},
        }))
        return context.newPage()
      })
    } finally {
      await Promise.all(contexts.map(context => context.close()))
    }
  },
})

export async function screenshot(page: Page, info: TestInfo, id: string) {
  const path = info.outputPath(id + '.png')
  await page.screenshot({ path, fullPage: true, animations: 'disabled' })
  await info.attach(id, { path, contentType: 'image/png' })
}

export { expect }
