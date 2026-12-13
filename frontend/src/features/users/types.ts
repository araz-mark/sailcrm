import type { ListParams, Paginated } from '@/types/api'

/** Mirrors `UserRole` in `backend/libs/contracts/models/user.py`. */
export type UserRole = 'admin' | 'editor' | 'viewer'

/** Mirrors `UserStatus`; deactivation replaces deletion so audit rows survive. */
export type UserStatus = 'active' | 'inactive'

/**
 * A staff account as the roster shows it. `password_hash` never leaves the
 * backend, so it has no place here.
 */
export interface User {
  id: string
  email: string
  name?: string
  role: UserRole
  status: UserStatus
  lastLoginAt?: string
  createdAt: string
  updatedAt: string
}

/** Accounts are created by an administrator, who sets the initial password. */
export interface CreateUserInput {
  email: string
  name?: string
  role: UserRole
  password: string
}

export interface UpdateUserInput {
  email: string
  name?: string
  role: UserRole
  status: UserStatus
}

export interface UserListParams extends ListParams {
  role?: UserRole | 'all'
  status?: UserStatus | 'all'
}

export type UserListResult = Paginated<User>
