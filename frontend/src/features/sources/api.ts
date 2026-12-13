import { env } from '@/config/env'
import {
  mockCreateLeadSource,
  mockDeleteLeadSource,
  mockListLeadSources,
  mockReorderLeadSources,
  mockUpdateLeadSource,
} from '@/features/sources/mock'
import type {
  CreateLeadSourceInput,
  LeadSource,
  UpdateLeadSourceInput,
} from '@/features/sources/types'
import { endpoints } from '@/lib/api/endpoints'
import { http } from '@/lib/api/http'

/**
 * Transport for `backend/services/forms`' source routes (`/lead-sources`).
 *
 * `env.useMockApi` keeps an in-memory catalogue available for UI work; with the
 * flag off every call reaches FastAPI, where writes require an admin token.
 */

/** `LeadSourceResponse` on the wire; `http.ts` camelCases it into `LeadSource`. */
interface WireLeadSource {
  id: string
  slug: string
  name: string
  position: number
  isActive: boolean
  createdAt?: string | null
  updatedAt?: string | null
}

/** `ListLeadSourcesResponse`: a bare list, in display order. */
interface WireLeadSourceList {
  items: WireLeadSource[]
}

function toLeadSource(wire: WireLeadSource): LeadSource {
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

export async function listLeadSources(): Promise<LeadSource[]> {
  if (env.useMockApi) {
    return mockListLeadSources()
  }

  const page = await http.get<WireLeadSourceList>(endpoints.leadSources.list)
  return page.items.map(toLeadSource)
}

export async function createLeadSource(input: CreateLeadSourceInput): Promise<LeadSource> {
  if (env.useMockApi) {
    return mockCreateLeadSource(input)
  }

  const created = await http.post<WireLeadSource>(endpoints.leadSources.create, {
    name: input.name.trim(),
  })
  return toLeadSource(created)
}

/** The slug is immutable; a rename only changes the label every picker shows. */
export async function updateLeadSource(
  id: string,
  input: UpdateLeadSourceInput,
): Promise<LeadSource> {
  if (env.useMockApi) {
    return mockUpdateLeadSource(id, input)
  }

  const updated = await http.patch<WireLeadSource>(endpoints.leadSources.update(id), {
    name: input.name?.trim(),
    isActive: input.isActive,
  })
  return toLeadSource(updated)
}

/** Refused for any source a lead still points at. */
export async function deleteLeadSource(id: string): Promise<void> {
  if (env.useMockApi) {
    await mockDeleteLeadSource(id)
    return
  }

  await http.delete<void>(endpoints.leadSources.remove(id))
}

/**
 * Reordering sends the whole catalogue: positions are rewritten in one request,
 * which is why the UI never has to shuffle two rows through a temporary slot.
 */
export async function reorderLeadSources(ids: string[]): Promise<LeadSource[]> {
  if (env.useMockApi) {
    return mockReorderLeadSources(ids)
  }

  const list = await http.put<WireLeadSourceList>(endpoints.leadSources.reorder, { ids })
  return list.items.map(toLeadSource)
}
