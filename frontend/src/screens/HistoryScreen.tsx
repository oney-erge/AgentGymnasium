import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { RunSummary } from '../api/types'
import { RunRelaunchActions } from '../components/shared/RunRelaunchActions'
import { useMediaQuery } from '../hooks/useMediaQuery'
import { TopBar } from '../components/shared/TopBar'

export function HistoryScreen() {
  const narrow = useMediaQuery('(max-width: 720px)')
  const [showBoard, setShowBoard] = useState(false)
  const navigate = useNavigate()
  const [history, setHistory] = useState<RunSummary[]>([])
  const [board, setBoard] = useState<RunSummary[]>([])
  const [challenge, setChallenge] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [reachable, setReachable] = useState<boolean | null>(null)
  const [selectedRuns, setSelectedRuns] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    let cancelled = false
    const q = challenge ? `?challenge=${encodeURIComponent(challenge)}` : ''
    Promise.all([
      api.get<RunSummary[]>('/runs/history?limit=100'),
      api.get<RunSummary[]>(`/runs/leaderboard${q}`),
    ])
      .then(([h, b]) => {
        if (cancelled) return
        setHistory(h)
        setBoard(b)
        setReachable(true)
      })
      .catch(() => !cancelled && setReachable(false))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [challenge])

  // Distinct challenges seen, for the leaderboard filter.
  const challenges = Array.from(
    new Set(history.map((r) => r.challenge).filter((c): c is string => !!c)),
  ).sort()

  function pick(id: string, checked: boolean) {
    setSelectedRuns(current => {
      const next = new Set(current)
      if (checked && next.size < 4) next.add(id)
      if (!checked) next.delete(id)
      return next
    })
  }

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <TopBar
        projectName="Run History"
        status={reachable === null ? 'connecting' : reachable ? 'online' : 'offline'}
      />

      <div
        style={{
          padding: narrow ? 12 : '16px 24px',
          flexWrap: 'wrap',
          gap: 8,
          borderBottom: '1px solid var(--border)',
          background: 'var(--surface-1)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div>
          <h1 style={{ fontSize: 20, fontWeight: 600, color: 'var(--text-1)' }}>Run History</h1>
          <p style={{ fontSize: 12, color: 'var(--text-2)' }}>
            One row per launch (best attempt shown) — click to replay and browse its attempts.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            disabled={selectedRuns.size < 2}
            onClick={() => navigate(`/compare?runs=${[...selectedRuns].join(',')}`)}
            style={{ ...primaryBtn(), opacity: selectedRuns.size < 2 ? 0.5 : 1 }}
          >
            Compare selected ({selectedRuns.size})
          </button>
          {narrow && <button onClick={() => setShowBoard(!showBoard)} style={secondaryBtn()}>{showBoard ? 'Recent runs' : 'Leaderboard'}</button>}
          <button onClick={() => navigate('/experiments')} style={secondaryBtn()}>
            Experiments
          </button>
          <button onClick={() => navigate('/setup')} style={primaryBtn()}>
            + New Run
          </button>
        </div>
      </div>

      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        {/* Leaderboard */}
        {(!narrow || showBoard) && <div
          style={{
            width: narrow ? '100%' : 320,
            flexShrink: 0,
            borderRight: '1px solid var(--border)',
            padding: 16,
            overflowY: 'auto',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
            <SectionLabel>Leaderboard</SectionLabel>
            <select
              value={challenge}
              onChange={(e) => setChallenge(e.target.value)}
              style={selectStyle()}
            >
              <option value="">All challenges</option>
              {challenges.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          {board.length === 0 ? (
            <Empty text={loading ? 'Loading…' : 'No scored runs yet.'} />
          ) : (
            board.map((r, i) => <div key={r.run_id}>
              {(!i || board[i - 1].challenge !== r.challenge || board[i - 1].benchmark_hash !== r.benchmark_hash) &&
                <h3 style={{ fontSize: 12 }}>{r.challenge} · {r.benchmark_hash ? `Case ${r.benchmark_hash}` : 'Legacy runs · case unverified'}</h3>}
              <div
                onClick={() => navigate(`/studio/${r.run_id}`)}
                style={rowBtn()}
              >
                <span style={{ width: 22, color: 'var(--text-2)', fontVariantNumeric: 'tabular-nums' }}>
                  {r.benchmark_hash ? `#${r.case_rank}` : '—'}
                </span>
                <span style={{ flex: 1, textAlign: 'left', color: 'var(--text-1)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {r.model ?? r.project_name ?? r.challenge ?? '—'}
                </span>
                <span style={{ color: 'var(--accent)', fontWeight: 700, fontVariantNumeric: 'tabular-nums' }}>
                  {r.score_total?.toFixed(1) ?? '—'}
                </span>
                <RunRelaunchActions
                  runId={r.run_id}
                  compact
                  align="left"
                  disabled={!r.config_available}
                />
              </div>
            </div>)
          )}
        </div>}

        {/* History table */}
        {(!narrow || !showBoard) && <div style={{ flex: 1, padding: 16, overflowY: 'auto' }}>
          <SectionLabel>Recent Runs</SectionLabel>
          {reachable === false ? (
            <Empty text="Couldn't reach the server. Is it running?" tone="var(--danger)" />
          ) : history.length === 0 ? (
            <Empty text={loading ? 'Loading…' : 'No runs yet — launch one from Setup.'} />
          ) : (
            narrow ? <div style={{ display: 'grid', gap: 8, marginTop: 8 }}>
              {history.map(run => (
                <article key={run.run_id} style={{ border: '1px solid var(--border)', padding: 10, display: 'grid', gap: 6 }}>
                  <label>
                    <input type="checkbox" checked={selectedRuns.has(run.run_id)}
                      disabled={selectedRuns.size >= 4 && !selectedRuns.has(run.run_id)}
                      onChange={event => pick(run.run_id, event.target.checked)} />
                    {' '}Compare {run.project_name || run.challenge || run.run_id}
                  </label>
                  <span>{run.success == null ? 'Pending' : run.success ? 'Success' : 'Missed goal'} · {run.score_total?.toFixed(2) ?? '—'} · {fmtTime(run.created_at)}</span>
                  <button onClick={() => navigate(`/studio/${run.run_id}`)} style={secondaryBtn()}>Open replay</button>
                </article>
              ))}
            </div> : <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ color: 'var(--text-2)', textAlign: 'left' }}>
                  <Th>Pick</Th>
                  <Th>Challenge</Th>
                  <Th>Mode</Th>
                  <Th>Model</Th>
                  <Th>Seed</Th>
                  <Th>Reward</Th>
                  <Th>Best Score</Th>
                  <Th>Attempts</Th>
                  <Th>Result</Th>
                  <Th>When</Th>
                  <Th>Actions</Th>
                </tr>
              </thead>
              <tbody>
                {history.map((r) => (
                  <tr
                    key={r.run_id}
                    onClick={() => navigate(`/studio/${r.run_id}`)}
                    style={{ cursor: 'pointer', borderTop: '1px solid var(--border)' }}
                  >
                    <td style={{ padding: '6px 8px' }}>
                      <input
                        type="checkbox"
                        checked={selectedRuns.has(r.run_id)}
                        onClick={(event) => event.stopPropagation()}
                        disabled={selectedRuns.size >= 4 && !selectedRuns.has(r.run_id)}
                        onChange={(event) => pick(r.run_id, event.target.checked)}
                        aria-label={`Select ${r.run_id} for comparison`}
                      />
                    </td>
                    <Td color="var(--text-1)">{r.challenge ?? '—'}</Td>
                    <Td>{r.mode ?? '—'}</Td>
                    <Td>{r.model ?? '—'}</Td>
                    <Td>{r.seed ?? '—'}</Td>
                    <Td>{r.reward ?? '—'}</Td>
                    <Td color="var(--accent)">{r.score_total?.toFixed(1) ?? '—'}</Td>
                    <Td>{r.attempt_count ?? 1}</Td>
                    <Td color={r.success ? 'var(--ok)' : 'var(--text-2)'}>
                      {r.success == null ? '—' : r.success ? '✓ success' : 'no'}
                    </Td>
                    <Td>{fmtTime(r.created_at)}</Td>
                    <td style={{ padding: '6px 8px' }}>
                      <RunRelaunchActions
                        runId={r.run_id}
                        compact
                        disabled={!r.config_available}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>}
      </div>
    </div>
  )
}

function fmtTime(epoch?: number | null): string {
  if (!epoch) return '—'
  const d = new Date(epoch * 1000)
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function Th({ children }: { children: React.ReactNode }) {
  return <th style={{ padding: '6px 8px', fontWeight: 600 }}>{children}</th>
}
function Td({ children, color }: { children: React.ReactNode; color?: string }) {
  return <td style={{ padding: '6px 8px', color: color ?? 'var(--text-2)', fontVariantNumeric: 'tabular-nums' }}>{children}</td>
}
function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ fontSize: 10, fontWeight: 700, color: 'var(--text-2)', textTransform: 'uppercase', letterSpacing: '0.6px' }}>
      {children}
    </div>
  )
}
function Empty({ text, tone }: { text: string; tone?: string }) {
  return (
    <div style={{ padding: 16, borderRadius: 6, border: '1px dashed var(--border)', color: tone ?? 'var(--text-2)', fontSize: 12, textAlign: 'center', marginTop: 8 }}>
      {text}
    </div>
  )
}
function primaryBtn(): React.CSSProperties {
  return { padding: '7px 14px', borderRadius: 6, border: 'none', background: 'var(--accent)', color: 'var(--on-accent)', fontSize: 12, fontWeight: 600, cursor: 'pointer' }
}
function secondaryBtn(): React.CSSProperties {
  return { padding: '7px 14px', borderRadius: 6, border: '1px solid var(--border)', background: 'var(--surface-2)', color: 'var(--text-1)', fontSize: 12, fontWeight: 600, cursor: 'pointer' }
}
function rowBtn(): React.CSSProperties {
  return { width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', marginBottom: 2, borderRadius: 4, border: '1px solid var(--border)', background: 'var(--surface-1)', fontSize: 12, cursor: 'pointer' }
}
function selectStyle(): React.CSSProperties {
  return { background: 'var(--surface-2)', color: 'var(--text-1)', border: '1px solid var(--border)', borderRadius: 4, padding: '3px 6px', fontSize: 11 }
}
