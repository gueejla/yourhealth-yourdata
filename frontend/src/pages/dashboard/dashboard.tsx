import { useEffect, useState } from 'react'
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
import { getHealthMetrics, getUser } from '@/apis/users'
import type { HealthMetric, User } from '@/apis/types'
import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend)

export default function Dashboard() {
  const [searchParams, setSearchParams] = useSearchParams()
  const searchUsername = searchParams.get('username')?.trim() ?? ''
  const [username, setUsername] = useState(searchUsername)
  const [user, setUser] = useState<User | null>(null)
  const [metrics, setMetrics] = useState<HealthMetric[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setUsername(searchUsername)

    if (!searchUsername) {
      setUser(null)
      setMetrics([])
      setError(null)
      setLoading(false)
      return
    }

    let isCurrentSearch = true
    setLoading(true)
    setError(null)
    setUser(null)
    setMetrics([])

    const loadUser = async () => {
      try {
        const [foundUser, foundMetrics] = await Promise.all([
          getUser(searchUsername),
          getHealthMetrics(searchUsername),
        ])
        if (isCurrentSearch) {
          setUser(foundUser)
          setMetrics(foundMetrics)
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
