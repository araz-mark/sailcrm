import { env } from '@/config/env'
import {
  mockCreateUser,
  mockDeactivateUser,
  mockListUsers,
  mockSetUserPassword,
  mockUpdateUser,
} from '@/features/users/mock'
import type {
  CreateUserInput,
  UpdateUserInput,
  User,
  UserListParams,
  UserListResult,
  UserRole,
  UserStatus,
} from '@/features/users/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Real transport for `backend/services/users` (mounted at `/api/v1/users`).
 *
 * `env.useMockApi` keeps the in-memory roster available for UI work; with the
 * flag off (see `.env.local`) every call goes to the FastAPI routes, which
 * require an admin token for writes.
 */

/**
 * A `users` row as `UserResponse` (`backend/services/users/src/api/schemas.py`)
 * sends it. `http.ts` camelCases the keys, so `last_login` arrives as
 * `lastLogin` — not the `lastLoginAt` the UI uses. Every response is therefore
 * routed through `toUser`.
 */
interface WireUser {
  id: string
  email: string
  name?: string | null
  role: UserRole
  status: UserStatus
  lastLogin?: string | null
  createdAt?: string | null
  updatedAt?: string | null
}

/** `ListUsersResponse`: the roster page plus its `meta` block. */
interface WireUserPage {
  items: WireUser[]
  meta: {
    page: number
    pageSize: number
    totalItems: number
  }
}

function toUser(wire: WireUser): User {
  return {
    id: wire.id,
    email: wire.email,
    // `name` is nullable in the schema; the roster renders the email instead.
    name: wire.name?.trim() || undefined,
    role: wire.role,
    status: wire.status,
    lastLoginAt: wire.lastLogin ?? undefined,
    createdAt: wire.createdAt ?? '',
    updatedAt: wire.updatedAt ?? '',
  }
}

function timestamp(value: string | undefined): number {
  return value ? new Date(value).getTime() : 0
}

function compareUsers(a: User, b: User, field: string): number {
  switch (field) {
    case 'name':
      return (a.name ?? a.email).localeCompare(b.name ?? b.email)
    case 'lastLoginAt':
      return timestamp(a.lastLoginAt) - timestamp(b.lastLoginAt)
    default:
      return timestamp(a.createdAt) - timestamp(b.createdAt)
  }
}

/**
 * The roster endpoint has no `sort` parameter — it always pages by
 * `created_at DESC, id DESC` (see `UserService.list_users`). Sorting the
 * returned page keeps the table's column sorters meaningful for what is on
 * screen without inventing a second request shape.
 */
function sortPage(items: User[], field: string, order: 'asc' | 'desc'): User[] {
  const direction = order === 'asc' ? 1 : -1
  return [...items].sort((a, b) => direction * compareUsers(a, b, field))
}

export async function listUsers(params: UserListParams): Promise<UserListResult> {
  if (env.useMockApi) {
    return mockListUsers(params)
  }

  const page = await http.get<WireUserPage>(endpoints.users.list, {
    params: {
      page: params.page ?? 1,
      pageSize: params.pageSize ?? 10,
      search: params.search,
      // 'all' is a UI-only value; the backend filter is omitted instead.
      role: params.role === 'all' ? undefined : params.role,
      status: params.status === 'all' ? undefined : params.status,
    },
  })

  return {
    items: sortPage(page.items.map(toUser), params.sort ?? 'createdAt', params.order ?? 'desc'),
    total: page.meta.totalItems,
    page: page.meta.page,
    pageSize: page.meta.pageSize,
  }
}

/** `POST /users`: an administrator-chosen initial password, status `active`. */
export async function createUser(input: CreateUserInput): Promise<User> {
  if (env.useMockApi) {
    return mockCreateUser(input)
  }

  const created = await http.post<WireUser>(endpoints.users.create, {
    email: input.email.trim().toLowerCase(),
    password: input.password,
    name: input.name?.trim() || undefined,
    role: input.role,
  })

  return toUser(created)
}

export async function updateUser(id: string, input: UpdateUserInput): Promise<User> {
  if (env.useMockApi) {
    return mockUpdateUser(id, input)
  }

  const updated = await http.patch<WireUser>(endpoints.users.update(id), {
    email: input.email.trim().toLowerCase(),
    // Omitted fields are left untouched by the backend, so an empty name is
    // dropped rather than sent as `""` (the schema requires min length 1).
    name: input.name?.trim() || undefined,
    role: input.role,
    status: input.status,
  })

  return toUser(updated)
}

/** `DELETE /users/{id}` deactivates; audit rows keep their author. */
export async function deactivateUser(id: string): Promise<void> {
  if (env.useMockApi) {
    await mockDeactivateUser(id)
    return
  }

  await http.delete<void>(endpoints.users.deactivate(id))
}

/** `POST /users/{id}/password`, the no-email recovery path. */
export async function setUserPassword(id: string, password: string): Promise<void> {
  if (env.useMockApi) {
    return mockSetUserPassword(id, password)
  }

  // The schema names the field `new_password`; the camelCase source key is
  // converted by `http.ts` before the request leaves the client.
  await http.post<void>(endpoints.users.setPassword(id), { newPassword: password })
}
