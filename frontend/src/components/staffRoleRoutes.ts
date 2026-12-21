export const recruiterRoute = {
  role: 'recruiter',
  title: 'Recruiter / HR',
  signInPath: '/staff/sign-in',
  workspacePath: '/staff/recruiter',
} as const

export const staffRoleRoutes = [
  {
    role: 'interviewer',
    title: 'Interviewer',
    signInPath: '/staff/interviewer/sign-in',
    workspacePath: '/staff/interviewer',
  },
  {
    role: 'hiring_manager',
    title: 'Hiring manager',
    signInPath: '/staff/hiring-manager/sign-in',
    workspacePath: '/staff/hiring-manager',
  },
  {
    role: 'management',
    title: 'Management',
    signInPath: '/staff/management/sign-in',
    workspacePath: '/staff/management',
  },
  {
    role: 'admin',
    title: 'Administrator',
    signInPath: '/staff/admin/sign-in',
    workspacePath: '/staff/admin',
  },
] as const

export type StaffRoleRoute = (typeof staffRoleRoutes)[number] | typeof recruiterRoute

export function resolveStaffRoleRoute(pathname: string) {
  const path = pathname.replace(/\/$/, '')
  const config = staffRoleRoutes.find(
    route => path === route.signInPath || path === route.workspacePath,
  )
  if (!config) return null

  return { config, workspace: path === config.workspacePath }
}
