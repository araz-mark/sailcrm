import type { CreateLeadStageInput, LeadStage, UpdateLeadStageInput } from '@/features/stages/types'

/**
 * In-memory pipeline that stands in for `backend/services/forms` when
 * `env.useMockApi` is on. The rules mirror `StageService`: the slug is derived
 * once from the name, one stage must stay active, and positions are renumbered
 * 0..n-1 after every write.
 */

const MIN_LATENCY_MS = 250
const MAX_LATENCY_MS = 500

const BUILT_IN_SEED: { slug: string; name: string }[] = [
  { slug: 'new', name: 'New' },
  { slug: 'contacted', name: 'Contacted' },
  { slug: 'qualified', name: 'Qualified' },
  { slug: 'won', name: 'Won' },
  { slug: 'lost', name: 'Lost' },
  { slug: 'cold_lead', name: 'Cold lead' },
  { slug: 'spam', name: 'Spam' },
]

function delay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, MIN_LATENCY_MS + Math.random() * (MAX_LATENCY_MS - MIN_LATENCY_MS))
  })
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString()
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

function renumber(stages: LeadStage[]): LeadStage[] {
  return stages
    .slice()
    .sort((a, b) => a.position - b.position)
    .map((stage, index) => ({ ...stage, position: index }))
}

let stages: LeadStage[] = BUILT_IN_SEED.map((seed, index) => ({
  id: `stage_${index + 1}`,
  slug: seed.slug,
  name: seed.name,
  position: index,
  isActive: true,
  createdAt: daysAgo(300 - index),
  updatedAt: daysAgo(300 - index),
}))

export async function mockListLeadStages(): Promise<LeadStage[]> {
  await delay()
  return stages.map((stage) => ({ ...stage }))
}

export async function mockCreateLeadStage(input: CreateLeadStageInput): Promise<LeadStage> {
  await delay()

  const name = input.name.trim().replace(/\s+/g, ' ')
  if (!name) {
    throw new Error('Stage name must not be blank')
  }

  const slug = slugify(name)
  if (!slug) {
    throw new Error('Stage name must contain letters or digits')
  }
  if (
    stages.some((stage) => stage.slug === slug || stage.name.toLowerCase() === name.toLowerCase())
  ) {
    throw new Error('A stage with that name already exists')
  }

  const now = new Date().toISOString()
  const created: LeadStage = {
    id: `stage_${crypto.randomUUID()}`,
    slug,
    name,
    position: stages.length,
    isActive: true,
    createdAt: now,
    updatedAt: now,
  }
  stages = renumber([...stages, created])
  return { ...stages.find((stage) => stage.id === created.id)! }
}

export async function mockUpdateLeadStage(
  id: string,
  input: UpdateLeadStageInput,
): Promise<LeadStage> {
  await delay()

  const current = stages.find((stage) => stage.id === id)
  if (!current) {
    throw new Error('Stage not found')
  }
  // Any stage may be hidden, seeded ones included, as long as the pipeline
  // keeps one a new lead can be filed under.
  if (input.isActive === false && current.isActive) {
    const others = stages.filter((stage) => stage.isActive && stage.id !== id).length
    if (others === 0) {
      throw new Error('At least one active stage is required; activate another stage first')
    }
  }

  const name = input.name?.trim().replace(/\s+/g, ' ')
  if (name !== undefined) {
    if (!name) {
      throw new Error('Stage name must not be blank')
    }
    if (
      stages.some((stage) => stage.id !== id && stage.name.toLowerCase() === name.toLowerCase())
    ) {
      throw new Error('A stage with that name already exists')
    }
  }

  stages = stages.map((stage) =>
    stage.id === id
      ? {
          ...stage,
          name: name ?? stage.name,
          isActive: input.isActive ?? stage.isActive,
          updatedAt: new Date().toISOString(),
        }
      : stage,
  )

  return { ...stages.find((stage) => stage.id === id)! }
}

export async function mockDeleteLeadStage(id: string): Promise<void> {
  await delay()

  const current = stages.find((stage) => stage.id === id)
  if (!current) {
    throw new Error('Stage not found')
  }
  if (
    current.isActive &&
    stages.filter((stage) => stage.isActive && stage.id !== id).length === 0
  ) {
    throw new Error('At least one active stage is required; activate another stage first')
  }

  stages = renumber(stages.filter((stage) => stage.id !== id))
}

export async function mockReorderLeadStages(ids: string[]): Promise<LeadStage[]> {
  await delay()

  if (ids.length !== stages.length || new Set(ids).size !== stages.length) {
    throw new Error('Send every stage exactly once, in the order you want them')
  }

  stages = ids.map((id, index) => {
    const stage = stages.find((candidate) => candidate.id === id)
    if (!stage) {
      throw new Error('Send every stage exactly once, in the order you want them')
    }
    return { ...stage, position: index }
  })

  return stages.map((stage) => ({ ...stage }))
}
