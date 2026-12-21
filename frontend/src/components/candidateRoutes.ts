export const candidatePages = {
  dashboard: '/candidate',
  jobs: '/candidate?view=jobs',
  applications: '/candidate?view=applications',
  settings: '/candidate?view=settings',
  help: '/candidate?view=help',
} as const

export type CandidatePage = keyof typeof candidatePages

export const candidateThemeKey = 'hirewise-candidate-theme'

export function readCandidateTheme() {
  try {
    return window.localStorage.getItem(candidateThemeKey) === 'dark' ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

export function vacancyPath(id: string) {
  return `/careers/vacancies/${encodeURIComponent(id)}`
}

export function applicationPath(id: string) {
  return `${candidatePages.applications}&application=${encodeURIComponent(id)}`
}
