import {useQuery} from '@tanstack/react-query'
import { useState, lazy, Suspense } from 'react'
import { BtcMarketView } from './components/BtcMarketView'

const ProEleven = lazy(() => import('./components/ProEleven'))
const ProGlobal = lazy(() => import('./components/ProGlobal'))
const GlobalBTC = lazy(() => import('./components/GlobalBTC'))
const NextCycle = lazy(() => import('./components/NextCycle'))
const LabView = lazy(() => import('./components/LabView'))
const GoldView = lazy(() => import('./components/GoldView'))
const ProView = lazy(() => import('./components/ProView'))

type View = 'V11' | 'V10' | 'G15' | 'G1748' | 'BTC' | 'ORO' | 'PRO' | 'TIMING' | 'advanced' | 'LAB' | 'NEXT'

function App() {
  const [asset,setAsset]=useState<View>(() => {
    const tab = new URLSearchParams(location.search).get('asset')
    return tab === 'v11' ? 'V11' : tab === 'v10' ? 'V10' : tab === 'g15' ? 'G15' : tab === 'g1748' ? 'G1748' : tab === 'next' ? 'NEXT' : tab === 'lab' ? 'LAB' : tab === 'timing' ? 'TIMING' : tab === 'oro' || tab === 'gold' ? 'ORO' : (tab === 'v5' || tab === 'pro') ? 'PRO' : tab === 'advanced' ? 'advanced' : 'BTC'
  })
  const disk=useQuery({queryKey:['storage'],refetchInterval:60000,queryFn:async()=>{
    const response=await fetch('/api/v5/storage',{cache:'no-store',signal:AbortSignal.timeout(8000)})
    if(!response.ok)throw Error()
    return response.json() as Promise<{alert:boolean|null;percent:number;free:number}>
  }})
  const advanced = asset === 'advanced'
  const bitcoin = asset === 'BTC' || advanced
  function selectTab(tab: View) {
    setAsset(tab)
    const url = new URL(location.href)
    if (tab !== 'BTC') url.searchParams.set('asset',tab.toLowerCase())
    else url.searchParams.delete('asset')
    history.replaceState(null,'',url)
  }
  return (
    <div style={{display:'flex',flexDirection:'column',height:'100dvh',minWidth:0,background:'#0b111b',color:'#e7edf6'}}>
      {disk.data?.alert&&<div role="alert" style={{background:'#442412',color:'#ffdfad',padding:'9px 16px',fontSize:14}}>
        Almacenamiento al {disk.data.percent} % · {(disk.data.free/1e6).toFixed(1)} MB disponibles. Amplía el disco de Railway para proteger el historial.
      </div>}
      <header style={{display:'flex',alignItems:'center',justifyContent:'space-between',flexWrap:'wrap',gap:8,padding:'12px 16px',borderBottom:'1px solid #263344',flexShrink:0}}>
        <div className="flex flex-wrap gap-2 max-[480px]:gap-1 max-[480px]:text-xs">
          {(['BTC','ORO','TIMING','PRO','V11','V10','G15','G1748','LAB','NEXT'] as const).map(a=><button key={a} aria-pressed={asset===a} onClick={()=>selectTab(a)}
            className="py-2 px-3.5 max-[480px]:px-2" style={{background:asset===a?'#29456b':'#131e2e',color:'#e7edf6',border:'1px solid #40536b',borderRadius:6}}>{a==='V11'?'PRO V11 Global':a==='V10'?'PRO V10 Global':a==='G15'?'V9 Global · 15m':a==='G1748'?'V9 Global · 17:48':a==='NEXT'?'Pro 2:49':a==='LAB'?'V9 + Externos':a==='TIMING'?'Pro 3/5 min':a==='PRO'?'Panel Pro':a+' / USD'}</button>)}
        </div>
        <div className="flex items-center gap-2 justify-between sm:gap-5 max-sm:w-full text-xs">
          <span style={{color:'#a0aec0'}}><span className="max-[380px]:hidden">Análisis predictivo · </span>Sin órdenes</span>
          {bitcoin && <button type="button" aria-pressed={advanced} onClick={()=>selectTab(advanced?'BTC':'advanced')}
            className="rounded-md px-2 py-2 font-medium text-sky-200 hover:bg-slate-800 aria-pressed:bg-[#29456b]">
            Información avanzada
          </button>}
        </div>
      </header>
      {bitcoin?<BtcMarketView advanced={advanced}/>:
        <Suspense fallback={<div style={{padding:20}}>Cargando panel…</div>}>{asset==='V11'?<ProEleven/>:asset==='V10'?<ProGlobal/>:asset==='G15'||asset==='G1748'?<GlobalBTC period={asset==='G15'?900:1068}/>:asset==='NEXT'?<NextCycle/>:asset==='LAB'?<LabView/>:asset==='ORO'?<GoldView/>:<ProView key={asset} timed={asset==='TIMING'}/>}</Suspense>}
    </div>
  )
}
export default App
