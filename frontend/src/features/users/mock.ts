import type {
  CreateUserInput,
  UpdateUserInput,
  User,
  UserListParams,
  UserListResult,
  UserRole,
} from '@/features/users/types'

/**
 * In-memory staff roster that stands in for the retired CRM API.
 *
 * Shapes, roles, statuses and the "keep one active admin" rule follow
 * `backend/services/users` so swapping in the real endpoints later is a
 * change of transport only.
 */

const MIN_LATENCY_MS = 300
const MAX_LATENCY_MS = 600

const LAST_ADMIN_MESSAGE = 'The company must keep at least one active administrator'

const MIN_PASSWORD_LENGTH = 8

function delay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, MIN_LATENCY_MS + Math.random() * (MAX_LATENCY_MS - MIN_LATENCY_MS))
  })
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString()
}

function hoursAgo(hours: number): string {
  return new Date(Date.now() - hours * 60 * 60 * 1000).toISOString()
}

let users: User[] = [
  {
    id: 'user_1',
    email: 'sana.malik@sialaccountants.com',
    name: 'Sana Malik',
    role: 'admin',
    status: 'active',
    lastLoginAt: hoursAgo(2),
    createdAt: daysAgo(240),
    updatedAt: daysAgo(12),
  },
  {
    id: 'user_2',
    email: 'ahmed.farooq@sialaccountants.com',
    name: 'Ahmed Farooq',
    role: 'editor',
    status: 'active',
    lastLoginAt: hoursAgo(26),
    createdAt: daysAgo(196),
    updatedAt: daysAgo(30),
  },
  {
    id: 'user_3',
    email: 'ayesha.khan@sialaccountants.com',
    name: 'Ayesha Khan',
    role: 'viewer',
    status: 'active',
    lastLoginAt: hoursAgo(5),
    createdAt: daysAgo(174),
    updatedAt: daysAgo(174),
  },
  {
    id: 'user_4',
    email: 'bilal.ahmed@sialaccountants.com',
    name: 'Bilal Ahmed',
    role: 'viewer',
    status: 'active',
    lastLoginAt: daysAgo(3),
    createdAt: daysAgo(150),
    updatedAt: daysAgo(20),
  },
  {
    id: 'user_5',
    email: 'hassan.raza@sialaccountants.com',
    name: 'Hassan Raza',
    role: 'editor',
    status: 'inactive',
    lastLoginAt: daysAgo(64),
    createdAt: daysAgo(140),
    updatedAt: daysAgo(60),
  },
  {
    id: 'user_6',
    email: 'fatima.noor@sialaccountants.com',
    name: 'Fatima Noor',
    role: 'viewer',
    status: 'active',
    lastLoginAt: hoursAgo(9),
    createdAt: daysAgo(118),
    updatedAt: daysAgo(118),
  },
  {
    id: 'user_7',
    email: 'usman.ali@sialaccountants.com',
    name: 'Usman Ali',
    role: 'viewer',
    status: 'active',
    lastLoginAt: daysAgo(11),
    createdAt: daysAgo(96),
    updatedAt: daysAgo(96),
  },
  {
    id: 'user_8',
    email: 'zainab.iqbal@sialaccountants.com',
    name: 'Zainab Iqbal',
    role: 'admin',
    status: 'active',
    lastLoginAt: hoursAgo(31),
    createdAt: daysAgo(84),
    updatedAt: daysAgo(7),
  },
  {
    id: 'user_9',
    email: 'hamza.tariq@sialaccountants.com',
    name: 'Hamza Tariq',
    role: 'editor',
    status: 'active',
    lastLoginAt: daysAgo(2),
    createdAt: daysAgo(61),
    updatedAt: daysAgo(14),
  },
  {
    id: 'user_10',
    email: 'maria.shah@sialaccountants.com',
    name: 'Maria Shah',
    role: 'viewer',
    status: 'inactive',
    lastLoginAt: daysAgo(120),
    createdAt: daysAgo(45),
    updatedAt: daysAgo(40),
  },
  {
    id: 'user_11',
    email: 'omar.javed@sialaccountants.com',
    name: 'Omar Javed',
    role: 'viewer',
    status: 'active',
    lastLoginAt: daysAgo(6),
    createdAt: daysAgo(32),
    updatedAt: daysAgo(32),
  },
  {
    id: 'user_12',
    email: 'nadia.hussain@sialaccountants.com',
    name: 'Nadia Hussain',
    role: 'viewer',
    status: 'active',
    lastLoginAt: hoursAgo(14),
    createdAt: daysAgo(9),
    updatedAt: daysAgo(9),
  },
]

let nextIdValue = users.length

function nextId(): string {
  nextIdValue += 1
  return `user_${nextIdValue}`
}

function cloneUser(user: User): User {
  return { ...user }
}

function findUser(id: string): User {
  const user = users.find((item) => item.id === id)
  if (!user) {
    throw new Error('That user no longer exists.')
  }
  return user
}

function countActiveAdmins(excludeId?: string): number {
  return users.filter(
    (user) => user.role === 'admin' && user.status === 'active' && user.id !== excludeId,
  ).length
}

/** The backend refuses writes that would leave the company without an admin. */
function assertKeepsAnActiveAdmin(excludeId: string): void {
  if (countActiveAdmins(excludeId) === 0) {
    throw new Error(LAST_ADMIN_MESSAGE)
  }
}

function assertEmailIsFree(email: string, excludeId?: string): void {
  const taken = users.some((user) => user.email === email && user.id !== excludeId)
  if (taken) {
    throw new Error('An account with that email already exists')
  }
}

function normalizeEmail(email: string): string {
  return email.trim().toLowerCase()
}

function matchesSearch(user: User, search: string): boolean {
  if (!search) {
    return true
  }

  const term = search.trim().toLowerCase()
  return user.email.toLowerCase().includes(term) || (user.name ?? '').toLowerCase().includes(term)
}

function compare(a: User, b: User, field: string): number {
  switch (field) {
    case 'name':
      return (a.name ?? a.email).localeCompare(b.name ?? b.email)
    case 'email':
      return a.email.localeCompare(b.email)
    case 'lastLoginAt':
      return (
        (a.lastLoginAt ? new Date(a.lastLoginAt).getTime() : 0) -
        (b.lastLoginAt ? new Date(b.lastLoginAt).getTime() : 0)
      )
    default:
      return new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime()
  }
}

export async function mockListUsers(params: UserListParams): Promise<UserListResult> {
  await delay()

  const page = params.page ?? 1
  const pageSize = params.pageSize ?? 10
  const role = (params.role ?? 'all') as UserRole | 'all'
  const status = (params.status ?? 'all') as User['status'] | 'all'
  const search = params.search ?? ''
  const order = params.order ?? 'desc'

  let rows = users.filter((user) => matchesSearch(user, search))

  if (role !== 'all') {
    rows = rows.filter((user) => user.role === role)
  }

  if (status !== 'all') {
    rows = rows.filter((user) => user.status === status)
  }

  rows = [...rows].sort((a, b) => {
    const result = compare(a, b, params.sort ?? 'createdAt')
    return order === 'asc' ? result : -result
  })

  const total = rows.length
  const start = (page - 1) * pageSize

  return {
    items: rows.slice(start, start + pageSize).map(cloneUser),
    total,
    page,
    pageSize,
  }
}

export async function mockCreateUser(input: CreateUserInput): Promise<User> {
  await delay()

  const email = normalizeEmail(input.email)
  assertEmailIsFree(email)

  if (input.password.length < MIN_PASSWORD_LENGTH) {
    throw new Error(`Passwords must be at least ${MIN_PASSWORD_LENGTH} characters.`)
  }

  const now = new Date().toISOString()
  const created: User = {
    id: nextId(),
    email,
    name: input.name?.trim() || undefined,
    role: input.role,
    status: 'active',
    lastLoginAt: undefined,
    createdAt: now,
    updatedAt: now,
  }

  users = [created, ...users]
  return cloneUser(created)
}

export async function mockUpdateUser(id: string, input: UpdateUserInput): Promise<User> {
  await delay()

  const existing = findUser(id)
  const email = normalizeEmail(input.email)
  assertEmailIsFree(email, id)

  const demoting = existing.role === 'admin' && input.role !== 'admin'
  const deactivating = existing.status === 'active' && input.status !== 'active'
  if (demoting || deactivating) {
    assertKeepsAnActiveAdmin(id)
  }

  const updated: User = {
    ...existing,
    email,
    name: input.name?.trim() || undefined,
    role: input.role,
    status: input.status,
    updatedAt: new Date().toISOString(),
  }

  users = users.map((user) => (user.id === id ? updated : user))
  return cloneUser(updated)
}

export async function mockDeactivateUser(id: string): Promise<User> {
  await delay()

  const existing = findUser(id)
  if (existing.status === 'inactive') {
    return cloneUser(existing)
  }

  assertKeepsAnActiveAdmin(id)

  const updated: User = {
    ...existing,
    status: 'inactive',
    updatedAt: new Date().toISOString(),
  }

  users = users.map((user) => (user.id === id ? updated : user))
  return cloneUser(updated)
}

export async function mockSetUserPassword(id: string, password: string): Promise<void> {
  await delay()

  findUser(id)

  if (password.length < MIN_PASSWORD_LENGTH) {
    throw new Error(`Passwords must be at least ${MIN_PASSWORD_LENGTH} characters.`)
  }

  users = users.map((user) =>
    user.id === id ? { ...user, updatedAt: new Date().toISOString() } : user,
  )
}
