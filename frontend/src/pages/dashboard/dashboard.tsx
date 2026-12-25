import { useEffect, useRef, useState } from 'react'
import { Bar } from 'react-chartjs-2'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  Title,
  Tooltip,
  Legend,
} from 'chart.js'
import {
  getHealthDataStatus,
  getHealthMetrics,
  getUser,
} from '@/apis/users'
import type { HealthDataStatus, HealthMetric, User } from '@/apis/types'
import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend)

const HEALTH_METRICS_PAGE_SIZE = 100
const HEALTH_DATA_STATUS_POLL_MS = 2000

export default function Dashboard() {
  const [searchParams, setSearchParams] = useSearchParams()
  const searchUsername = searchParams.get('username')?.trim() ?? ''
  const searchUsernameRef = useRef(searchUsername)
  searchUsernameRef.current = searchUsername
  const [username, setUsername] = useState(searchUsername)
  const [user, setUser] = useState<User | null>(null)
  const [healthData, setHealthData] = useState<HealthDataStatus | null>(null)
  const [metrics, setMetrics] = useState<HealthMetric[]>([])
  const [hasMoreMetrics, setHasMoreMetrics] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setUsername(searchUsername)
    setHealthData(null)
    setMetrics([])
    setHasMoreMetrics(false)
    setLoadingMore(false)

    if (!searchUsername) {
      setUser(null)
      setError(null)
      setLoading(false)
      return
    }

    let isCurrentSearch = true
    setLoading(true)
    setError(null)
    setUser(null)

    const loadUser = async () => {
      try {
        const [foundUser, status] = await Promise.all([
          getUser(searchUsername),
          getHealthDataStatus(searchUsername),
        ])
        const firstPage =
          status?.status === 'COMPLETED'
            ? await getHealthMetrics(
                searchUsername,
                0,
                HEALTH_METRICS_PAGE_SIZE,
              )
            : null
        if (isCurrentSearch) {
          setUser(foundUser)
          setHealthData(status)
          setMetrics(firstPage?.items ?? [])
          setHasMoreMetrics(firstPage?.hasMore ?? false)
        }
      } catch (err) {
        if (isCurrentSearch) {
          setError(err instanceof Error ? err.message : 'Unable to load user.')
        }
      } finally {
        if (isCurrentSearch) setLoading(false)
      }
    }

    void loadUser()
    return () => {
      isCurrentSearch = false
    }
  }, [searchUsername])

  useEffect(() => {
    if (
      !searchUsername ||
      !healthData ||
      !['PENDING', 'PROCESSING'].includes(healthData.status)
    ) {
      return
    }

    let isCurrentSearch = true
    let timeout: number

    const pollStatus = async () => {
      try {
        const status = await getHealthDataStatus(searchUsername)
        if (!isCurrentSearch) return

        if (status?.status === 'COMPLETED') {
          const firstPage = await getHealthMetrics(
            searchUsername,
            0,
            HEALTH_METRICS_PAGE_SIZE,
          )
          if (!isCurrentSearch) return
          setHealthData(status)
          setMetrics(firstPage.items)
          setHasMoreMetrics(firstPage.hasMore)
          setError(null)
          return
        }

        setHealthData(status)
        setError(null)
      } catch (err) {
        if (!isCurrentSearch) return
        setError(err instanceof Error ? err.message : 'Unable to load status.')
        timeout = window.setTimeout(pollStatus, HEALTH_DATA_STATUS_POLL_MS * 2)
      }
    }

    timeout = window.setTimeout(pollStatus, HEALTH_DATA_STATUS_POLL_MS)
    return () => {
      isCurrentSearch = false
      window.clearTimeout(timeout)
    }
  }, [healthData, searchUsername])

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault()
    const searchedUsername = username.trim()
    if (!searchedUsername) return

    setSearchParams((currentParams) => {
      const nextParams = new URLSearchParams(currentParams)
      nextParams.set('username', searchedUsername)
      return nextParams
    })
  }

  const handleLoadMore = async () => {
    if (!searchUsername || !hasMoreMetrics || loadingMore) return

    const requestedUsername = searchUsername
    setLoadingMore(true)
    setError(null)
    try {
      const nextPage = await getHealthMetrics(
        requestedUsername,
        metrics.length,
        HEALTH_METRICS_PAGE_SIZE,
      )
      if (searchUsernameRef.current === requestedUsername) {
        setMetrics((currentMetrics) => [...currentMetrics, ...nextPage.items])
        setHasMoreMetrics(nextPage.hasMore)
      }
    } catch (err) {
      if (searchUsernameRef.current === requestedUsername) {
        setError(err instanceof Error ? err.message : 'Unable to load more metrics.')
      }
    } finally {
      if (searchUsernameRef.current === requestedUsername) {
        setLoadingMore(false)
      }
    }
  }

  // Prepare data for the chart
  const chartData = {
    labels: metrics.map((m) =>
      new Date(m.measuredAt).toLocaleDateString() +
      ' - ' +
      (m.metricType || 'Metric')
    ),
    datasets: [
      {
        label: 'Value',
        data: metrics.map((m) => Number(m.value) || 0),
        backgroundColor: 'rgba(37, 99, 235, 0.7)', // Tailwind blue-600
        borderRadius: 6,
      },
    ],
  }

  const chartOptions = {
    responsive: true,
    plugins: {
      legend: { display: false },
      title: { display: true, text: 'Health Metrics Overview' },
    },
    scales: {
      x: { title: { display: true, text: 'Date & Type' } },
      y: { title: { display: true, text: 'Value' }, beginAtZero: true },
    },
  }

  return (
    <div className="min-h-screen bg-gray-100 flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-3xl">
        <section className="text-center mb-6">
          <p className="text-sm font-semibold uppercase tracking-wide text-teal-600">
            Your data, your insights
          </p>
          <h1 className="text-2xl font-bold text-gray-800 mt-2">
            Your Health Dashboard
          </h1>
          <p className="text-sm text-gray-600 mt-2 leading-relaxed">
            View and visualize your securely stored health metrics. Only your username is needed to access your personalized dashboard.
          </p>
        </section>

        <div className="bg-white p-8 rounded-lg shadow-md">
          <form onSubmit={handleSubmit} className="flex gap-2 mb-6 max-w-xl mx-auto">
            <input
              required
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Enter your username"
              className="flex-1 rounded-md border border-gray-300 px-3 py-2 shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <button
              type="submit"
              disabled={loading}
              className="rounded-md bg-blue-600 px-6 py-2 text-white font-semibold shadow hover:bg-blue-700 transition disabled:opacity-50"
            >
              {loading ? 'Loading…' : 'Find'}
            </button>
          </form>

          {error && (
            <div className="p-4 bg-red-50 text-red-700 rounded border border-red-200 mb-4">
              Error loading health data: {error}
            </div>
          )}

          {healthData && healthData.status !== 'COMPLETED' && (
            <div
              role="status"
              className="mb-6 rounded-md border border-blue-100 bg-blue-50 p-4 text-sm text-blue-800"
            >
              {healthData.status === 'PENDING' && (
                <p>
                  Upload queued for processing
                  {healthData.attemptCount > 0 &&
                    ` (retry ${healthData.attemptCount})`}
                  .
                </p>
              )}
              {healthData.status === 'PROCESSING' && (
                <>
                  <p>Processing upload (attempt {healthData.attemptCount}).</p>
                  {healthData.totalRows !== null && (
                    <p className="mt-1">
                      Processed {healthData.rowsProcessed} of{' '}
                      {healthData.totalRows} rows
                      {healthData.totalRows > 0 &&
                        ` (${Math.floor((healthData.rowsProcessed / healthData.totalRows) * 100)}%)`}
                      .
                    </p>
                  )}
                </>
              )}
              {healthData.status === 'FAILED' && (
                <p>
                  Processing failed: {healthData.errorMessage ?? 'Please try again later.'}
                </p>
              )}
            </div>
          )}

          {user && (
            <>
              <section className="w-full bg-gray-50 rounded-md p-6 mb-8 border border-gray-100">
                <h2 className="font-semibold text-gray-800 text-lg">Account</h2>
                <p className="mt-2 text-gray-700 text-xl">{user.username}</p>
                <p className="text-sm text-gray-500">
                  Joined:{' '}
                  {user.createdAt
                    ? new Date(user.createdAt).toLocaleDateString()
                    : '—'}
                </p>
              </section>

              <section className="w-full mb-8">
                <h2 className="font-semibold text-gray-800 text-lg mb-4">Health Metrics</h2>
                {metrics.length === 0 ? (
                  <p className="mt-2 text-sm text-gray-500">
                    No parsed health metrics are available for this user yet.
                  </p>
                ) : (
                  <>
                    <div className="mb-8 bg-white rounded-lg p-4 shadow">
                      <Bar data={chartData} options={chartOptions} height={120} />
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left border border-gray-200 rounded-lg overflow-hidden">
                        <thead className="bg-gray-100">
                          <tr>
                            <th className="p-3 font-semibold">Type</th>
                            <th className="p-3 font-semibold">Source</th>
                            <th className="p-3 font-semibold">Measured</th>
                            <th className="p-3 font-semibold">Value</th>
                            <th className="p-3 font-semibold">Max</th>
                            <th className="p-3 font-semibold">Min</th>
                            <th className="p-3 font-semibold">Attributes</th>
                          </tr>
                        </thead>
                        <tbody>
                          {metrics.map((metric) => (
                            <tr key={metric.id} className="border-t border-gray-100 hover:bg-blue-50 transition">
                              <td className="p-3">{metric.metricType}</td>
                              <td className="p-3 text-gray-500">
                                {metric.source || '—'}
                              </td>
                              <td className="p-3 text-gray-500">
                                {new Date(metric.measuredAt).toLocaleString()}
                              </td>
                              <td className="p-3">{metric.value ?? '—'}</td>
                              <td className="p-3">{metric.value_max ?? '—'}</td>
                              <td className="p-3">{metric.value_min ?? '—'}</td>
                              <td className="p-3 text-sm text-gray-500">
                                {metric.attributes
                                  ? JSON.stringify(metric.attributes)
                                  : '—'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {hasMoreMetrics && (
                      <div className="mt-4 text-center">
                        <button
                          type="button"
                          onClick={handleLoadMore}
                          disabled={loadingMore}
                          className="rounded-md bg-blue-600 px-5 py-2 text-sm font-semibold text-white shadow hover:bg-blue-700 disabled:opacity-50"
                        >
                          {loadingMore ? 'Loading…' : 'Load more metrics'}
                        </button>
                      </div>
                    )}
                  </>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
