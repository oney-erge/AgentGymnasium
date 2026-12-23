import type { ScoreCard } from '../../api/types'
import type { AgentInfo } from './AgentStatusPanel'

export interface AttemptScore {
  index: number
  // Historical attempts can have a trace without a saved score.
  scorecard: Pick<ScoreCard, 'score_total'> | null
}

/** A design that needs no model, scored on the same task. */
export interface Baseline {
  name: string
  score: number
  success: boolean
}

const AGENT_COLORS = ['var(--agent-a)', 'var(--agent-b)']

interface TelemetryPanelProps {
  agents: AgentInfo[]
  attemptsByAgent: Record<string, AttemptScore[]>
  latest: ScoreCard | null
  baselines: Baseline[]
  latestAgentName: string
  latestAttemptIndex: number | null
  running: boolean
}

function taskMetrics(card: ScoreCard): [string, string][] {
  const m = card.metrics
  const count = (x: number | undefined) => x == null ? '—' : String(Math.round(x))
  if (card.reward === 'bridge_transport') return [
    ['Crate progress', `${Math.round((m.goal_progress ?? 0) * 100)}%`],
    ['Falls', count(m.falls)],
    ['Built parts', count(m.parts_used)],
  ]
  if (card.reward === 'load_bridge') return [
    ['Carried across', `${Math.round((m.carried ?? 0) * 100)}%`],
    ['Cost (cheapest known)', `${count(m.cost)} (${count(m.best_cost)})`],
    ['Highest beam load', `${Math.round((m.peak_load ?? 0) * 100)}% of strength`],
  ]
  if (card.reward === 'sorting_accuracy') return [
    [m.bins_matchable ? 'Correctly sorted' : 'Contained', `${count(m.bins_matchable ? m.bins_correct : m.bins_in_target)} / ${count(m.sortable_items)}`],
    ['In any bin', count(m.bins_in_target)],
    ['Built parts', count(m.parts_used)],
  ]
  if (m.population != null) return [['Population', count(m.population)], ['Built parts', count(m.parts_used)]]
  return [
    ['Distance', m.distance_m == null ? '—' : `${m.distance_m.toFixed(2)} m`],
    ['Falls', count(m.falls)],
    ['Built parts', count(m.parts_used)],
  ]
}

export function TelemetryPanel({
  agents,
  attemptsByAgent,
  latest,
  baselines,
  latestAgentName,
  latestAttemptIndex,
  running,
}: TelemetryPanelProps) {
  return (
    <>
      <Card title="Score over Attempts">
        <div style={{ width: '100%', display: 'grid', gap: 6 }}>
        <Sparkline agents={agents} attemptsByAgent={attemptsByAgent} />
        {baselines.length > 0 && (
          <span title="The same task, scored for designs that no model made" style={{ fontSize: 11, color: 'var(--text-2)' }}>
            Without a model: {baselines.map((b) => `${b.name.toLowerCase()} ${b.score.toFixed(0)}`).join(' · ')}
          </span>
        )}
        </div>
      </Card>
      <Card title="Task metrics" borderLeft>
        <div style={{ display: 'grid', gap: 3, width: '100%' }}>
          {latest && taskMetrics(latest).map(([label, value]) => <MetricRow key={label} label={label} value={value} />)}
        </div>
      </Card>
      <Card
        title={latestAgentName ? `Latest Attempt · ${latestAgentName}` : 'Latest Attempt Summary'}
        borderLeft
      >
        <div style={{ display: 'grid', gap: 3, width: '100%' }}>
          <MetricRow
            label={latestAttemptIndex != null ? `Attempt ${latestAttemptIndex + 1}` : 'Status'}
            value={running ? 'Running' : latest ? (latest.success ? 'Success' : 'Missed goal') : '—'}
          />
          {latest?.summary && <span style={{ fontSize: 11 }}>{latest.summary}</span>}
          {latest?.improvement_hint && (
            <span
              style={{
                fontSize: 11,
                color: 'var(--text-2)',
                lineHeight: 1.3,
                marginTop: 2,
              }}
              title="Why it failed / how to improve"
            >
              {latest.improvement_hint}
            </span>
          )}
        </div>
      </Card>
    </>
  )
}

function Sparkline({
  agents,
  attemptsByAgent,
}: {
  agents: AgentInfo[]
  attemptsByAgent: Record<string, AttemptScore[]>
}) {
  // One series per agent (in agent order). Single-agent runs render one line.
  const series = agents
    .map((a, i) => ({
      agent: a,
      color: AGENT_COLORS[i % AGENT_COLORS.length],
      attempts: attemptsByAgent[a.id] ?? [],
    }))
    .filter((s) => s.attempts.length > 0)

  if (series.length === 0) {
    return <span style={{ fontSize: 11, color: 'var(--text-2)' }}>No attempts yet</span>
  }

  // Shared scale across all agents so lines are comparable.
  const allScores = series.flatMap((s) => s.attempts.flatMap((a) => a.scorecard ? [a.scorecard.score_total] : []))
  if (allScores.length === 0) {
    return <span style={{ fontSize: 11, color: 'var(--text-2)' }}>Scores unavailable</span>
  }
  const max = Math.max(...allScores, 1)
  const min = Math.min(...allScores, 0)
  const range = max - min || 1
  const w = 120
  const h = 48

  const plot = (attempts: AttemptScore[]) => {
    const n = attempts.length
    return attempts.map((a, i) => {
      const x = n > 1 ? (i / (n - 1)) * w : w / 2
      if (!a.scorecard) return null
      const y = h - ((a.scorecard.score_total - min) / range) * h
      return { x, y, index: a.index }
    })
  }

  return (
    <div style={{ width: '100%', display: 'flex', flexDirection: 'column', gap: 4 }}>
      <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
        {series.map((s) => {
          const pts = plot(s.attempts)
          return (
            <g key={s.agent.id}>
              {pts.map((point, i) => {
                const previous = pts[i - 1]
                return point && previous ? (
                  <line key={`line-${i}`} x1={previous.x} y1={previous.y} x2={point.x} y2={point.y}
                    stroke={s.color} strokeWidth={2} vectorEffect="non-scaling-stroke" />
                ) : null
              })}
              {pts.map((point, i) => point ? (
                <circle key={`point-${i}`} cx={point.x} cy={point.y} r={2} fill={s.color} />
              ) : null)}
            </g>
          )
        })}
      </svg>
      <div style={{ fontSize: 10, color: 'var(--text-2)' }}>
        {series.length > 1 ? (
          series.map((s) => (
            <span key={s.agent.id} style={{ marginRight: 8, color: s.color, fontWeight: 600 }}>
              {s.agent.name}
            </span>
          ))
        ) : (
          series[0].attempts.map((a) => (
            <span key={a.index} style={{ marginRight: 8 }}>
              #{a.index + 1}:{a.scorecard ? a.scorecard.score_total.toFixed(1) : 'unavailable'}
            </span>
          ))
        )}
      </div>
    </div>
  )
}

function MetricRow({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
      <span style={{ fontSize: 11, color: 'var(--text-2)' }}>{label}</span>
      <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-1)' }}>{value}</span>
    </div>
  )
}

function Card({
  title,
  borderLeft,
  children,
}: {
  title: string
  borderLeft?: boolean
  children: React.ReactNode
}) {
  return (
    <div
      style={{
        padding: 10,
        borderLeft: borderLeft ? '1px solid var(--border)' : undefined,
        display: 'flex',
        flexDirection: 'column',
        gap: 6,
        overflow: 'hidden',
      }}
    >
      <span
        style={{
          fontSize: 10,
          fontWeight: 600,
          color: 'var(--text-2)',
          textTransform: 'uppercase',
          letterSpacing: '0.5px',
        }}
      >
        {title}
      </span>
      <div
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: 0,
        }}
      >
        {children}
      </div>
    </div>
  )
}
