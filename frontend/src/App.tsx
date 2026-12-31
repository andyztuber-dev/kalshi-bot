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

const ProThirteen = lazy(() => import('./components/ProThirteen'))

type View = 'V13' | 'V9SOLO' | 'V12' | 'V11' | 'V10' | 'G15' | 'G1748' | 'BTC' | 'ORO' | 'PRO' | 'PRO3' | 'PRO5' | 'LAB13' | 'LAB10' | 'advanced' | 'LAB' | 'NEXT'

const primary = [['LAB13','V9 + Externos','13 min'],['PRO5','PRO','5 min'],['PRO3','PRO','3 min']] as const
const remaining = [
  ['V13','PRO V13 · 3 min'],['V12','V12 Global Intelligence'],['BTC','BTC / USD'],['ORO','ORO / USD']
] as const
const laboratory = [
  ['V10','PRO V10 Global'],['V11','PRO V11 Global'],['PRO','Panel PRO'],
  ['G1748','V9 Global · 17:48'],['G15','V9 Global · 15m'],
  ['V9SOLO','V9 + Externos · Solo'],['NEXT','PRO 2:49']
] as const

function App() {
  const [asset,setAsset]=useState<View>(() => {
    const tab = new URLSearchParams(location.search).get('asset')
    if (!tab) return 'LAB13'
    if (tab==='timing') return 'PRO3'
    if (tab==='gold') return 'ORO'
    if (tab==='v5') return 'PRO'
    if (tab==='advanced') return 'advanced'
    if (tab==='lab' || tab==='lab10') return tab==='lab'?'LAB':'LAB10'
    return [...primary,...remaining,...laboratory].find(([id])=>id.toLowerCase()===tab)?.[0] ?? 'BTC'
  })
  const [labOpen,setLabOpen]=useState(false)
  const activeLab=laboratory.find(([id])=>id===asset)
  const disk=useQuery({queryKey:['storage'],refetchInterval:60000,queryFn:async()=>{
    const response=await fetch('/api/v5/storage',{cache:'no-store',signal:AbortSignal.timeout(8000)})
    if(!response.ok)throw Error()
    return response.json() as Promise<{alert:boolean|null;percent:number;free:number}>
  }})
  const advanced = asset === 'advanced'
  const bitcoin = asset === 'BTC' || advanced
  function selectTab(tab: View) {
    setLabOpen(false)
    setAsset(tab)
    const url = new URL(location.href)
    url.searchParams.set('asset',tab.toLowerCase())
    history.replaceState(null,'',url)
  }
  return (
    <div style={{display:'flex',flexDirection:'column',height:'100dvh',minWidth:0,background:'#0b111b',color:'#e7edf6'}}>
      {disk.data?.alert&&<div role="alert" style={{background:'#442412',color:'#ffdfad',padding:'9px 16px',fontSize:14}}>
        Almacenamiento al {disk.data.percent} % · {(disk.data.free/1e6).toFixed(1)} MB disponibles. Amplía el disco de Railway para proteger el historial.
      </div>}
      <header style={{display:'flex',alignItems:'center',justifyContent:'space-between',flexWrap:'wrap',gap:8,padding:'12px 16px',borderBottom:'1px solid #263344',flexShrink:0}}>
        <nav aria-label="Paneles" className="w-full min-w-0">
          <div className="grid grid-cols-3 gap-2">
            {primary.map(([id,label,delay],i)=>{
              const active=asset===id
              return <button key={id} aria-pressed={active} onClick={()=>selectTab(id)}
                className="rounded-lg border px-1 py-2 text-sm font-semibold max-[480px]:text-xs"
                style={{background:active?'#103735':'#131e2e',borderColor:active?'#47ddc0':'#40536b'}}>
                <span style={{color:'#60e5ce'}}>{i+1} · </span>{label}
                <span className="block text-xs font-normal" style={{color:'#c1cddd'}}>{delay}</span>
              </button>
            })}
          </div>
          <div className="mt-2 flex flex-wrap gap-1">
            {remaining.map(([id,label])=><button key={id} aria-pressed={asset===id} onClick={()=>selectTab(id)}
              className="rounded-md border px-2 py-2 text-xs"
              style={{background:asset===id?'#29456b':'#131e2e',borderColor:'#40536b'}}>{label}</button>)}
            <button type="button" aria-expanded={labOpen} aria-controls="lab-panels"
              onClick={()=>setLabOpen(open=>!open)}
              className="rounded-md border px-3 py-2 text-xs font-medium"
              style={{color:'#77e4d2',borderColor:'#34716c',background:labOpen||activeLab?'#103735':'#101e27'}}>
              Laboratorio{activeLab?' · '+activeLab[1]:''} <span aria-hidden="true">{labOpen?'▴':'▾'}</span>
            </button>
          </div>
          <div id="lab-panels" hidden={!labOpen}>
            <div className="mt-2 grid grid-cols-2 gap-1 rounded-lg border border-slate-700 bg-slate-900 p-2 sm:grid-cols-4 lg:grid-cols-7 max-h-40 overflow-y-auto">
              {laboratory.map(([id,label])=><button key={id} aria-pressed={asset===id} onClick={()=>selectTab(id)}
                className="rounded-md px-2 py-2 text-xs text-slate-200 hover:bg-slate-800 aria-pressed:bg-[#29456b]">{label}</button>)}
            </div>
          </div>
        </nav>
        <div className="flex items-center gap-2 justify-between sm:gap-5 max-sm:w-full text-xs">
          <span style={{color:'#a0aec0'}}><span className="max-[380px]:hidden">Análisis predictivo · </span>Sin órdenes</span>
          {bitcoin && <button type="button" aria-pressed={advanced} onClick={()=>selectTab(advanced?'BTC':'advanced')}
            className="rounded-md px-2 py-2 font-medium text-sky-200 hover:bg-slate-800 aria-pressed:bg-[#29456b]">
            Información avanzada
          </button>}
        </div>
      </header>
      {(asset==='V12'||asset==='NEXT')&&<nav aria-label="Vistas de V12" className="flex justify-center gap-1 py-1 text-xs">
        <button className="rounded-md px-3 py-2 aria-pressed:bg-[#29456b]" aria-pressed={asset==='V12'} onClick={()=>selectTab('V12')}>V12 · Global</button>
        <button className="rounded-md px-3 py-2 aria-pressed:bg-[#29456b]" aria-pressed={asset==='NEXT'} onClick={()=>selectTab('NEXT')}>PRO 2:49 · Independiente</button>
      </nav>}
      {bitcoin?<BtcMarketView advanced={advanced}/>:
        <Suspense fallback={<div style={{padding:20}}>Cargando panel…</div>}>{asset==='V13'?<ProThirteen onDelay={m=>selectTab(m===5?'PRO5':'PRO3')}/>:asset==='V9SOLO'?<iframe title="V9 + Externos · Solo" src="/dashboard/v9.html" style={{border:0,width:'100%',flex:1,minHeight:0}}/>:asset==='V12'?<iframe title="V12 Global Intelligence" src="/dashboard/v12.html" style={{border:0,width:'100%',flex:1,minHeight:0}}/>:asset==='V11'?<ProEleven/>:asset==='V10'?<ProGlobal/>:asset==='G15'||asset==='G1748'?<GlobalBTC period={asset==='G15'?900:1068}/>:asset==='NEXT'?<NextCycle/>:(asset==='LAB13'||asset==='LAB10'||asset==='LAB')?<LabView mode={asset==='LAB13'?13:asset==='LAB10'?10:5} pick={m=>selectTab(m===13?'LAB13':m===10?'LAB10':'LAB')}/>: asset==='ORO'?<GoldView/>:<ProView key={asset} timed={asset==='PRO3'||asset==='PRO5'} initialDelay={asset==='PRO5'?5:3} onDelay={m=>selectTab(m===5?'PRO5':'PRO3')}/>}</Suspense>}
    </div>
  )
}
export default App
