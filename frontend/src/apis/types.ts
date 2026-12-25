export interface User {
  id?: number
  username: string
  createdAt?: string // ISO timestamp string from the backend
}

export interface HealthDataStatus {
  id: number
  status: 'PENDING' | 'PROCESSING' | 'COMPLETED' | 'FAILED'
  uploadedAt: string
  processingCompletedAt: string | null
  errorMessage: string | null
  attemptCount: number
  rowsProcessed: number
  totalRows: number | null
}

export interface HealthMetricPage {
  items: HealthMetric[]
  limit: number
  offset: number
  hasMore: boolean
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
