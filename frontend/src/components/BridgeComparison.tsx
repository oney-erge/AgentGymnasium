import { useEffect, useState } from 'react'
import type { EpisodeTrace, ScoreCard } from '../api/types'
import { WorldView } from './studio/WorldView'
import './bridge-comparison.css'

export type BridgeTrial = { trace: EpisodeTrace; score: ScoreCard; length_m: number; endpoint_m: [number, number] }
export type BridgePair = { baseline: BridgeTrial; variant: BridgeTrial; deck: number; gravity?: string }

type Outcome = 'Crosses' | 'Falls' | 'Finishes short'
const outcomes: Outcome[] = ['Crosses', 'Falls', 'Finishes short']

function decision(trial: BridgeTrial): { outcome: Outcome; t: number } {
  const metrics = trial.score.metrics
  if (metrics.first_fall_s != null) return { outcome: 'Falls', t: metrics.first_fall_s }
  if (trial.score.success && metrics.goal_time_s != null) return { outcome: 'Crosses', t: metrics.goal_time_s }
  return { outcome: 'Finishes short', t: trial.trace.frames.at(-1)?.t ?? 0 }
}

export function BridgeComparison({ pair, controls, nextRound }: { pair: BridgePair; controls?: React.ReactNode; nextRound?: React.ReactNode }) {
  const { baseline, variant, deck } = pair
  const [time, setTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [full, setFull] = useState(false)
  const [show, setShow] = useState(false)
  const [prediction, setPrediction] = useState<Outcome | null>(null)
  const trialDecision = decision(variant)
  const revealTime = Math.max(decision(baseline).t, trialDecision.t)
  const end = full ? Math.max(...[baseline, variant].map(({ trace }) => trace.frames.at(-1)?.t ?? 0)) : revealTime

  useEffect(() => {
    if (!playing) return
    const start = performance.now()
    let handle = 0
    const step = (now: number) => {
      let t = time + (now - start) / 1000
      if (!full && revealTime > 15 && time < revealTime - 2 && t >= 8) {
        t += revealTime - 2 - Math.max(8, time)
      }
      t = Math.min(end, t)
      setTime(t)
      if (t >= revealTime) setShow(true)
      if (t < end) handle = requestAnimationFrame(step)
      else setPlaying(false)
    }
    handle = requestAnimationFrame(step)
    return () => cancelAnimationFrame(handle)
    // Playback starts at the scrubber position at the moment Play is pressed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, end, full, revealTime])

  function seek(t: number) {
    setPlaying(false)
    setTime(t)
    if (t >= revealTime) setShow(true)
  }

  return (
    <main className="bridge-comparison">
      <h1>Bridge comparison</h1>
      <p>Predict where the crate will end up. The percentage gives the deck length relative to the original beam, and the ring marks the far end. Gravity is {pair.gravity ?? 'standard'} for both runs.</p>
      <div className="bridge-controls">
        <span>Predict the {deck}% deck</span>
        {outcomes.map(outcome => <button type="button" key={outcome} disabled={show}
          aria-pressed={prediction === outcome} onClick={() => setPrediction(outcome)}>{outcome}</button>)}
        <button type="button" disabled={show} onClick={() => seek(revealTime)}>Show result</button>
      </div>
      <div className="bridge-views">
        {[{ trial: baseline, title: 'Reference deck · 70%' }, { trial: variant, title: `Trial deck · ${deck}%` }].map(({ trial, title }) => {
          let index = trial.trace.frames.findIndex((frame) => frame.t >= time)
          if (index < 0) index = trial.trace.frames.length - 1
          return (
            <section key={title} className="bridge-panel">
              <h2>{title}</h2>
              <p>{trial.length_m.toFixed(2)} m long · far end at x = {trial.endpoint_m[0].toFixed(2)} m</p>
              <div className="bridge-world"><WorldView trace={trial.trace} frameIndex={index} /></div>
              {show && <p className="bridge-result">{trial.score.summary}</p>}
            </section>
          )
        })}
      </div>
      <div className="bridge-controls">
        <button type="button" onClick={() => { if (time >= end) setTime(0); setPlaying(!playing) }}>
          {playing ? 'Pause replays' : 'Play replays'}
        </button>
        <input type="range" aria-label="Comparison replay time" min={0} max={end} step={0.01} value={time}
          onChange={(event) => seek(Number(event.target.value))} />
        <span>{time.toFixed(1)} / {end.toFixed(1)} s</span>
        <label><input type="checkbox" checked={full} onChange={(event) => { seek(0); setFull(event.target.checked) }} /> Full recording</label>
      </div>
      {show && (
        <div className="bridge-controls" role="status">
          <strong>Trial outcome: {trialDecision.outcome}.</strong>
          {prediction !== null && (prediction === trialDecision.outcome ? 'Your prediction matched the replay.' : 'The crate did something different than you predicted.')}
          {[baseline, variant].map((trial, i) => {
            const { outcome, t } = decision(trial)
            return <button type="button" key={i} onClick={() => seek(t)}>
              {i === 0 ? 'Reference' : 'Trial'} · {outcome} at {t.toFixed(1)} s
            </button>
          })}
          {nextRound}
        </div>
      )}
      {!full && revealTime > 15 && <p>Preview jumps from 8 s to the final two seconds. Full recording plays every frame.</p>}
      {controls}
    </main>
  )
}
