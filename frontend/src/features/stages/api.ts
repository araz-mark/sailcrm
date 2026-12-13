import { env } from '@/config/env'
import {
  mockCreateLeadStage,
  mockDeleteLeadStage,
  mockListLeadStages,
  mockReorderLeadStages,
  mockUpdateLeadStage,
} from '@/features/stages/mock'
import type { CreateLeadStageInput, LeadStage, UpdateLeadStageInput } from '@/features/stages/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Transport for `backend/services/forms`' stage routes (`/lead-stages`).
 *
 * `env.useMockApi` keeps an in-memory pipeline available for UI work; with the
 * flag off every call reaches FastAPI, where writes require an admin token.
 */

/** `LeadStageResponse` on the wire; `http.ts` camelCases it into `LeadStage`. */
interface WireLeadStage {
  id: string
  slug: string
  name: string
  position: number
  isActive: boolean
  createdAt?: string | null
  updatedAt?: string | null
}

/** `ListLeadStagesResponse`: a bare list, in pipeline order. */
interface WireLeadStageList {
  items: WireLeadStage[]
}

function toLeadStage(wire: WireLeadStage): LeadStage {
  return {
    id: wire.id,
    slug: wire.slug,
    name: wire.name,
    position: wire.position,
    isActive: wire.isActive,
    createdAt: wire.createdAt ?? '',
    updatedAt: wire.updatedAt ?? '',
  }
}

export async function listLeadStages(): Promise<LeadStage[]> {
  if (env.useMockApi) {
    return mockListLeadStages()
  }

  const page = await http.get<WireLeadStageList>(endpoints.leadStages.list)
  return page.items.map(toLeadStage)
}

export async function createLeadStage(input: CreateLeadStageInput): Promise<LeadStage> {
  if (env.useMockApi) {
    return mockCreateLeadStage(input)
  }

  const created = await http.post<WireLeadStage>(endpoints.leadStages.create, {
    name: input.name.trim(),
  })
  return toLeadStage(created)
}

/** The slug is immutable; a rename only changes the label every picker shows. */
export async function updateLeadStage(id: string, input: UpdateLeadStageInput): Promise<LeadStage> {
  if (env.useMockApi) {
    return mockUpdateLeadStage(id, input)
  }

  const updated = await http.patch<WireLeadStage>(endpoints.leadStages.update(id), {
    name: input.name?.trim(),
    isActive: input.isActive,
  })
  return toLeadStage(updated)
}

/** Refused for built-in stages and for any stage a lead still sits in. */
export async function deleteLeadStage(id: string): Promise<void> {
  if (env.useMockApi) {
    await mockDeleteLeadStage(id)
    return
  }

  await http.delete<void>(endpoints.leadStages.remove(id))
}

/**
 * Reordering sends the whole pipeline: positions are rewritten in one request,
 * which is why the UI never has to shuffle two rows through a temporary slot.
 */
export async function reorderLeadStages(ids: string[]): Promise<LeadStage[]> {
  if (env.useMockApi) {
    return mockReorderLeadStages(ids)
  }

  const list = await http.put<WireLeadStageList>(endpoints.leadStages.reorder, { ids })
  return list.items.map(toLeadStage)
}
