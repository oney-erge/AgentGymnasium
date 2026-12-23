import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import '../bridge-comparison.css'
import type { CreateRunResponse } from '../../api/types'

type Options = { gravity: number; beams: string[]; retests: string[] }

export function DesignTest({ runId }: { runId: string }) {
  const navigate = useNavigate()
  const [options, setOptions] = useState<Options | null>(null)
  const [beam, setBeam] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function open() {
    setBusy(true)
    setError('')
    try {
      setOptions(await api.get<Options>(`/runs/${runId}/test-design`))
    } catch {
      setError('This replay does not have a saved simulation configuration.')
    } finally {
      setBusy(false)
    }
  }

  async function test(data: FormData) {
    setBusy(true)
    setError('')
    try {
      const gravity = Number(data.get('gravity'))
      const { run_id } = await api.post<CreateRunResponse>(`/runs/${runId}/test-design`, {
        gravity: gravity === options?.gravity ? null : gravity,
        beam_id: beam || null,
        length_percent: beam ? Number(data.get('length')) : 100,
      })
      navigate(`/compare?runs=${runId},${run_id}`)
    } catch {
      setError('Could not test this design. Choose a saved beam and a supported gravity.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="bridge-controls" style={{ margin: 0 }}>
      {!options ? <button disabled={busy} onClick={() => void open()}>Test this design</button> :
        <form className="bridge-controls" onSubmit={(event) => { event.preventDefault(); void test(new FormData(event.currentTarget)) }}>
          <label>Gravity (m/s²) <input type="number" aria-describedby="design-test-gravity" step="any" name="gravity" defaultValue={options.gravity} required /></label>
          <span id="design-test-gravity" style={{ fontSize: 11 }}>Use the original value or choose between −20 and −1 m/s².</span>
          {options.beams.length > 0 && <label>Beam <select value={beam} onChange={(event) => setBeam(event.target.value)}>
            <option value="">Original lengths</option>
            {options.beams.map(id => <option key={id}>{id}</option>)}
          </select></label>}
          {beam && <label>Beam length (%) <input type="number" name="length" min={25} max={100} step="any" defaultValue={70} required /></label>}
          {options.retests.length > 0 && <details><summary>Previous design tests ({options.retests.length})</summary>
            {options.retests.map(id => <p key={id}><Link to={`/compare?runs=${runId},${id}`}>Compare test {id.slice(0, 8)} with source</Link></p>)}
          </details>}
          <button disabled={busy} type="submit">{busy ? 'Simulating…' : 'Simulate and compare'}</button>
        </form>}
      {error && <span role="alert">{error}</span>}
    </div>
  )
}
