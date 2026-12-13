import type {
  CreateLeadSourceInput,
  LeadSource,
  UpdateLeadSourceInput,
} from '@/features/sources/types'

/**
 * In-memory catalogue that stands in for `backend/services/forms` when
 * `env.useMockApi` is on. The rules mirror `SourceService`: the slug is derived
 * once from the name, nothing is seeded, and positions are renumbered 0..n-1
 * after every write.
 */

const MIN_LATENCY_MS = 250
const MAX_LATENCY_MS = 500

function delay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, MIN_LATENCY_MS + Math.random() * (MAX_LATENCY_MS - MIN_LATENCY_MS))
  })
}

function slugify(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 60)
    .replace(/^_+|_+$/g, '')
}

function renumber(sources: LeadSource[]): LeadSource[] {
  return sources
    .slice()
    .sort((a, b) => a.position - b.position)
    .map((source, index) => ({ ...source, position: index }))
}

// Deliberately empty: the real table is created without rows, so a mock that
// arrived pre-filled would hide the empty state the Sources tab has to handle.
let sources: LeadSource[] = []

export async function mockListLeadSources(): Promise<LeadSource[]> {
  await delay()
  return sources.map((source) => ({ ...source }))
}

export async function mockCreateLeadSource(input: CreateLeadSourceInput): Promise<LeadSource> {
  await delay()

  const name = input.name.trim().replace(/\s+/g, ' ')
  if (!name) {
    throw new Error('Source name must not be blank')
  }

  const slug = slugify(name)
  if (!slug) {
    throw new Error('Source name must contain letters or digits')
  }
  if (
    sources.some(
      (source) => source.slug === slug || source.name.toLowerCase() === name.toLowerCase(),
    )
  ) {
    throw new Error('A source with that name already exists')
  }

  const now = new Date().toISOString()
  const created: LeadSource = {
    id: `source_${crypto.randomUUID()}`,
    slug,
    name,
    position: sources.length,
    isActive: true,
    createdAt: now,
    updatedAt: now,
  }
  sources = renumber([...sources, created])
  return { ...sources.find((source) => source.id === created.id)! }
}

export async function mockUpdateLeadSource(
  id: string,
  input: UpdateLeadSourceInput,
): Promise<LeadSource> {
  await delay()

  const current = sources.find((source) => source.id === id)
  if (!current) {
    throw new Error('Source not found')
  }

  const name = input.name?.trim().replace(/\s+/g, ' ')
  if (name !== undefined) {
    if (!name) {
      throw new Error('Source name must not be blank')
    }
    if (
      sources.some((source) => source.id !== id && source.name.toLowerCase() === name.toLowerCase())
    ) {
      throw new Error('A source with that name already exists')
    }
  }

  sources = sources.map((source) =>
    source.id === id
      ? {
          ...source,
          name: name ?? source.name,
          isActive: input.isActive ?? source.isActive,
          updatedAt: new Date().toISOString(),
        }
      : source,
  )

  return { ...sources.find((source) => source.id === id)! }
}

export async function mockDeleteLeadSource(id: string): Promise<void> {
  await delay()

  if (!sources.some((source) => source.id === id)) {
    throw new Error('Source not found')
  }

  sources = renumber(sources.filter((source) => source.id !== id))
}

export async function mockReorderLeadSources(ids: string[]): Promise<LeadSource[]> {
  await delay()

  if (ids.length !== sources.length || new Set(ids).size !== sources.length) {
    throw new Error('Send every source exactly once, in the order you want them')
  }

  sources = ids.map((id, index) => {
    const source = sources.find((candidate) => candidate.id === id)
    if (!source) {
      throw new Error('Send every source exactly once, in the order you want them')
    }
    return { ...source, position: index }
  })

  return sources.map((source) => ({ ...source }))
}
