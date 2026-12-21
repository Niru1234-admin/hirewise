import StaffRoleAccess from './StaffRoleAccess'
import { recruiterRoute } from './staffRoleRoutes'

export default function StaffAccess({ workspace }: { workspace: boolean }) {
  return <StaffRoleAccess config={recruiterRoute} workspace={workspace} />
}
