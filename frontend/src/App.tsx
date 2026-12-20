import { useState, lazy, Suspense } from 'react'
import { BtcMarketView } from './components/BtcMarketView'

const GoldView = lazy(() => import('./components/GoldView'))
const V5View = lazy(() => import('./components/V5View'))
const ProView = lazy(() => import('./components/ProView'))

type View = 'BTC' | 'ORO' | 'V5' | 'PRO' | 'advanced'

function App() {
  const [asset,setAsset]=useState<View>(() => {
    const tab = new URLSearchParams(location.search).get('asset')
    return tab === 'oro' || tab === 'gold' ? 'ORO' : tab === 'v5' ? 'V5' : tab === 'pro' ? 'PRO' : tab === 'advanced' ? 'advanced' : 'BTC'
  })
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
      <header style={{display:'flex',alignItems:'center',justifyContent:'space-between',flexWrap:'wrap',gap:8,padding:'12px 16px',borderBottom:'1px solid #263344',flexShrink:0}}>
        <div className="flex flex-wrap gap-2 max-[480px]:gap-1 max-[480px]:text-xs">
          {(['BTC','ORO','V5','PRO'] as const).map(a=><button key={a} aria-pressed={asset===a} onClick={()=>selectTab(a)}
            className="py-2 px-3.5 max-[480px]:px-2" style={{background:asset===a?'#29456b':'#131e2e',color:'#e7edf6',border:'1px solid #40536b',borderRadius:6}}>{a==='V5'?'V5 · Prueba':a==='PRO'?'Panel Pro':a+' / USD'}</button>)}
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
        <Suspense fallback={<div style={{padding:20}}>Cargando panel…</div>}>{asset==='ORO'?<GoldView/>:asset==='PRO'?<ProView/>:<V5View/>}</Suspense>}
    </div>
  )
}
export default App
