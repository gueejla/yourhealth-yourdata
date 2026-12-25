import { api } from './client'
import type {
  HealthDataStatus,
  HealthMetricPage,
  User,
} from './types'

export const getUser = (username: string) =>
  api.get<User>(`/users/${encodeURIComponent(username)}`)

export const getHealthDataStatus = (username: string) =>
  api.get<HealthDataStatus | null>(
    `/users/${encodeURIComponent(username)}/health-data`,
  )

export const getHealthMetrics = (
  username: string,
  offset = 0,
  limit = 100,
) => {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  })
  return api.get<HealthMetricPage>(
    `/users/${encodeURIComponent(username)}/health-data/metrics?${params}`,
  )
}

export const createUser = (body: { username: string; password?: string }) =>
  api.post<User>('/users', body)

export const registerUserWithCsv = (username: string, file: File) => {
  const body = new FormData()
  body.append('username', username)
  body.append('file', file)
  return api.post<User>('/users', body)
}
