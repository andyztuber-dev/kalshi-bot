import { BtcMarketView } from './components/BtcMarketView'

function App() {
  return (
    <div style={{display:'flex',flexDirection:'column',height:'100dvh',minWidth:0,background:'#0b111b',color:'#e7edf6'}}>
      <header style={{display:'flex',alignItems:'center',justifyContent:'space-between',gap:12,padding:'12px 16px',borderBottom:'1px solid #263344',flexShrink:0}}>
        <strong style={{fontSize:16}}>BTC / USD · 15M</strong>
        <span style={{fontSize:12,color:'#a0aec0'}}>Análisis predictivo · Sin órdenes</span>
      </header>
      <BtcMarketView />
    </div>
  )
}
export default App
