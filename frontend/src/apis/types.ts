export interface User {
  id?: number
  username: string
  createdAt?: string // ISO timestamp string from the backend
}

export interface HealthMetric {
  id: number
  metricType: string
  source?: string
  measuredAt: string
  value?: number
  value_max?: number | null
  value_min?: number | null
  attributes?: Record<string, unknown>
  createdAt: string
}
