import { createRoot } from 'react-dom/client'
import Replay from './replay'
import { BridgeComparison, type BridgePair } from './components/BridgeComparison'

const pair = (window as Window & { AGENTGYMNASIUM_BRIDGE_PAIR?: BridgePair }).AGENTGYMNASIUM_BRIDGE_PAIR
if (pair) document.body.style.overflow = 'auto'
createRoot(document.getElementById('root')!).render(pair ? <BridgeComparison pair={pair} /> : <Replay />)
