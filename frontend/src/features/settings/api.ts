import {
  mockConnectIntegration,
  mockDisconnectIntegration,
  mockFetchSettings,
} from '@/features/settings/mock'
import type {
  Integration,
  IntegrationInput,
  SettingsOverview,
} from '@/features/settings/types'

/**
 * Mock-only for now.
 *
 * These calls used to hit the older CRM's `/settings` routes, which the new
 * backend does not serve — the page was stuck on its skeleton. The channels
 * now resolve against `mock.ts` until the corresponding backend endpoints exist.
 */

export async function fetchSettings(): Promise<SettingsOverview> {
  return mockFetchSettings()
}

export async function connectIntegration(
  id: string,
  input: IntegrationInput,
): Promise<Integration> {
  return mockConnectIntegration(id, input)
}

export async function disconnectIntegration(id: string): Promise<Integration> {
  return mockDisconnectIntegration(id)
}
