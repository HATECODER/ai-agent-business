/** Workspaces, invitations and members: shared types and request checks (no server imports). */

export const ROLES = ["owner", "admin", "operations", "growth", "finance_viewer", "viewer"] as const;
export type Role = (typeof ROLES)[number];

export const ROLE_LABELS: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  operations: "Operations",
  growth: "Growth",
  finance_viewer: "Finance viewer",
  viewer: "Viewer",
};

export const INVITE_TOKEN_PATTERN = /^[A-Za-z0-9_-]{22}$/;
export const EMPLOYEE_KEY_PATTERN = /^[A-Za-z0-9_.-]{1,40}$/;
const EMAIL_PATTERN = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$/;

export interface WorkspaceChoice {
  workspace_id: string;
  workspace_name: string;
  role: Role;
}

export interface Member {
  membership_id: string;
  email: string | null;
  role: Role;
  status: string;
  is_you: boolean;
  employee_key: string | null;
  employee_name: string | null;
}

export interface Invitation {
  id: string;
  email: string;
  role: Role;
  created_at: string;
  expires_at: string;
}

export interface EmployeeChoice {
  employee_key: string;
  name: string;
  membership_id: string | null;
}

export interface MembersView {
  members: Member[];
  invitations: Invitation[];
  employees: EmployeeChoice[];
  can_invite: boolean;
  can_manage: boolean;
  can_assign_owner: boolean;
  can_link_employees: boolean;
}

export function isRole(value: unknown): value is Role {
  return typeof value === "string" && (ROLES as readonly string[]).includes(value);
}

/** A business name of 2-80 characters without markup or control characters, or null. */
export function parseWorkspaceName(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const name = value.replace(/\s+/gu, " ").trim();
  if (name.length < 2 || name.length > 80 || /[<>\p{Cc}]/u.test(name)) return null;
  return name;
}

export function parseInvite(value: unknown): { email: string; role: Role } | null {
  if (!value || typeof value !== "object") return null;
  const { email, role } = value as Record<string, unknown>;
  if (typeof email !== "string" || !isRole(role)) return null;
  const clean = email.trim().toLowerCase();
  if (clean.length > 254 || !EMAIL_PATTERN.test(clean)) return null;
  return { email: clean, role };
}

/** Roles a member may hand out: only owners may grant (or take away) the owner role. */
export function assignableRoles(canAssignOwner: boolean): Role[] {
  return ROLES.filter(role => canAssignOwner || role !== "owner");
}
