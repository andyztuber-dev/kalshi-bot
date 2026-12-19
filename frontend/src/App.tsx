import { useState, useEffect, lazy, Suspense } from 'react'
import { BtcMarketView } from './components/BtcMarketView'

function GoldView() {
  const [market,setMarket]=useState<any>(null)
  const [status,setStatus]=useState('Consultando Kalshi…')
  const [now,setNow]=useState(Date.now())
  useEffect(()=>{
    let active=true
    const load=async()=>{
      try {
        const r=await fetch('https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXGOLD15M&status=open&limit=10')
        if(!r.ok) throw Error(String(r.status))
        const d=await r.json()
        if(active){setMarket(d.markets?.find((m:any)=>Date.parse(m.close_time)>Date.now())??null);setStatus('Sin contrato abierto')}
      } catch {if(active){setMarket(null);setStatus('Fuente Kalshi no disponible')}}
    }
    load()
    const poll=setInterval(load,10000), clock=setInterval(()=>setNow(Date.now()),1000)
    return ()=>{active=false;clearInterval(poll);clearInterval(clock)}
  },[])
  const seconds=market?Math.max(0,Math.floor((Date.parse(market.close_time)-now)/1000)):0
  return <main style={{padding:20,overflow:'auto'}}>
    <h2>ORO / USD · 15M</h2>
    <div style={{display:'grid',gap:16,gridTemplateColumns:'repeat(auto-fit,minmax(240px,1fr))'}}>
      <section style={{border:'1px solid #263344',padding:20,borderRadius:8}}>
        <div>Precio objetivo Kalshi</div><h1>{market&&seconds>0&&market.floor_strike!=null?'$'+market.floor_strike:'—'}</h1>
        <div>Tiempo restante</div><h1>{market&&seconds>0?Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'):'—'}</h1>
        <p>{market&&seconds>0?market.ticker:status}</p>
      </section>
      <section style={{border:'1px solid #263344',padding:20,borderRadius:8}}>
        <h3>Motor híbrido</h3><p>Sin predicción: índice histórico de oro no disponible.</p>
        <h3>Motor matemático</h3><p>Sin predicción: operaciones y profundidad de oro no disponibles.</p>
        <p>No se utilizan datos de Bitcoin como sustituto.</p>
      </section>
    </div>
  </main>
}
const V5View = lazy(() => import('./components/V5View'))

type View = 'BTC' | 'ORO' | 'V5' | 'advanced'

function App() {
  const [asset,setAsset]=useState<View>(() => {
    const tab = new URLSearchParams(location.search).get('asset')
    return tab === 'v5' ? 'V5' : tab === 'advanced' ? 'advanced' : 'BTC'
  })
  const advanced = asset === 'advanced'
  const bitcoin = asset === 'BTC' || advanced
  function selectTab(tab: View) {
    setAsset(tab)
    const url = new URL(location.href)
    if (tab === 'V5' || tab === 'advanced') url.searchParams.set('asset',tab.toLowerCase())
    else url.searchParams.delete('asset')
    history.replaceState(null,'',url)
  }
  return (
    <div style={{display:'flex',flexDirection:'column',height:'100dvh',minWidth:0,background:'#0b111b',color:'#e7edf6'}}>
      <header style={{display:'flex',alignItems:'center',justifyContent:'space-between',flexWrap:'wrap',gap:8,padding:'12px 16px',borderBottom:'1px solid #263344',flexShrink:0}}>
        <div className="flex gap-2 max-[380px]:gap-1 max-[380px]:text-sm">
          {(['BTC','ORO','V5'] as const).map(a=><button key={a} aria-pressed={asset===a} onClick={()=>selectTab(a)}
            className="py-2 px-3.5 max-[380px]:px-2" style={{background:asset===a?'#29456b':'#131e2e',color:'#e7edf6',border:'1px solid #40536b',borderRadius:6}}>{a==='V5'?'V5 · Prueba':a+' / USD'}</button>)}
        </div>
        <div className="flex items-center gap-2 justify-between sm:gap-5 max-sm:w-full text-xs">
          <span style={{color:'#a0aec0'}}><span className="max-[380px]:hidden">Análisis predictivo · </span>Sin órdenes</span>
          {bitcoin && <button type="button" aria-pressed={advanced} onClick={()=>selectTab(advanced?'BTC':'advanced')}
            className="rounded-md px-2 py-2 font-medium text-sky-200 hover:bg-slate-800 aria-pressed:bg-[#29456b]">
            Información avanzada
          </button>}
        </div>
      </header>
      {bitcoin?<BtcMarketView advanced={advanced}/>:asset==='ORO'?<GoldView/>:
        <Suspense fallback={<div style={{padding:20}}>Cargando V5…</div>}><V5View/></Suspense>}
    </div>
  )
}
export default App
