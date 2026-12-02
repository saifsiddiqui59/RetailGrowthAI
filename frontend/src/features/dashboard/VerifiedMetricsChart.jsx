import { useSyncExternalStore } from 'react'
import { Bar } from 'react-chartjs-2'
import { verifiedCounts } from './chart-model.mjs'
import { BarElement, CategoryScale, Chart as ChartJS, Legend, LinearScale, Tooltip } from 'chart.js'

ChartJS.register(BarElement, CategoryScale, LinearScale, Tooltip, Legend)

// Subscribe only to the existing presentation preference; no data refetch.
function subscribeTheme(notify) {
  if (typeof document === 'undefined') return () => {}
  const observer = new MutationObserver(notify)
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-rg-theme'] })
  return () => observer.disconnect()
}
const readTheme = () => typeof document !== 'undefined' && document.documentElement.dataset.rgTheme === 'dark'

export default function VerifiedMetricsChart({ values, labels, title }) {
  const dark = useSyncExternalStore(subscribeTheme, readTheme, () => false)
  const axisText = dark ? '#bcbcbc' : '#4b5865'
  const axisGrid = dark ? '#484848' : '#cbd1d8'
  const data = verifiedCounts(values, labels)
  if (!data) return <p role="status">Analytics unavailable until all counts are verified by the server.</p>
  return <div className="rg-chart">
    <div className="rg-chart-canvas" role="img" aria-label={title + ': ' + labels.map((label, i) => label + ' ' + values[i]).join(', ')}>
      <Bar data={data} options={{ responsive: true, maintainAspectRatio: false,
        animation: false, plugins: { legend: { display: false }, tooltip: { enabled: true } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0, color: axisText }, grid: { color: axisGrid } }, x: { ticks: { color: axisText }, grid: { display: false } } } }} />
    </div>
    <p className="rg-chart-source">Counts are scoped to the current authorized report. No inferred trend, revenue or engagement.</p>
  </div>
}
