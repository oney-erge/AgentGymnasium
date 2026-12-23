import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, downloadUrl } from '../api/client'
import { BridgeComparison, type BridgePair, type BridgeTrial } from '../components/BridgeComparison'
import { TopBar } from '../components/shared/TopBar'

export default function BridgeComparisonScreen() {
  const [params, setParams] = useSearchParams()
  const choice = Number(params.get('deck') ?? 73)
  const deck = Number.isInteger(choice) && choice >= 25 && choice <= 100 ? choice : 73
  const requestedGravity = params.get('gravity')
  const gravity = requestedGravity === 'light' || requestedGravity === 'strong' ? requestedGravity : 'standard'
  const [pair, setPair] = useState<BridgePair | null>(null)
  const [error, setError] = useState(false)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let current = true
    Promise.all([
      api.get<BridgeTrial>(`/bridge-comparison/v1?deck=70&gravity=${gravity}`),
      api.get<BridgeTrial>(`/bridge-comparison/v1?deck=${deck}&gravity=${gravity}`),
    ]).then(([baseline, variant]) => {
      if (current) { setError(false); setPair({ baseline, variant, deck, gravity }) }
    }).catch(() => { if (current) setError(true) })
    return () => { current = false }
  }, [deck, gravity, retry])

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      <TopBar projectName="Bridge comparison" status={error ? 'offline' : pair ? 'online' : 'connecting'} />
      <div style={{ flex: 1, overflow: 'auto' }}>
        {error ? (
          <div className="bridge-comparison" role="alert">
            The bridge traces could not be loaded. <button onClick={() => { setError(false); setRetry(retry + 1) }}>Retry</button>
          </div>
        ) : pair?.deck !== deck || pair.gravity !== gravity ? <div className="bridge-comparison" role="status">Preparing two scripted runs…</div> :
          <BridgeComparison pair={pair} key={`${deck}-${gravity}`} nextRound={
            <button type="button" onClick={() => setParams({ deck: deck === 73 ? '74' : '73', gravity })}>
              {deck === 73 ? 'Next round · 74% deck' : 'Play the 73% round'}
            </button>
          } controls={
            <form className="bridge-controls" onSubmit={(event) => {
              event.preventDefault()
              const form = new FormData(event.currentTarget)
              setParams({ deck: String(form.get('deck')), gravity: String(form.get('gravity')) })
            }}>
              <label>Trial deck (% of original) <input type="number" name="deck" min={25} max={100} step={1} defaultValue={deck} required /></label>
              <label>Gravity <select name="gravity" defaultValue={gravity}>
                <option value="light">Light (−7 m/s²)</option><option value="standard">Standard (−9.81 m/s²)</option>
                <option value="strong">Strong (−12 m/s²)</option></select></label>
              <button type="submit">Test deck length</button>
              <button type="button" onClick={() => downloadUrl(`/bridge-comparison/v1/replay?deck=${deck}&gravity=${gravity}`)}>Download shareable comparison</button>
              <Link to={`/setup?case=bridge_builder-${gravity}`}>Use my model</Link>
            </form>
          } />}
      </div>
    </div>
  )
}
