export type IntegrationChannel = 'whatsapp' | 'messenger'

export type IntegrationStatus = 'connected' | 'disconnected' | 'error'

export interface Integration {
  id: string
  channel: IntegrationChannel
  status: IntegrationStatus
  displayName?: string
  phoneNumber?: string
  connectedAt?: string
  lastSyncAt?: string
  errorMessage?: string
}

export interface SettingsOverview {
  integrations: Integration[]
}

export interface IntegrationInput {
  displayName: string
  phoneNumber: string
}
