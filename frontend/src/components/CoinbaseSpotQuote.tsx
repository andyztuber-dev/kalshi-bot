import {useEffect,useRef,useState} from 'react'
import {publishSpot,chooseSpot,coinbaseSocketUrl,parseTicker,type SpotTick} from './coinbaseQuote'

type Props={compact?:boolean;fallbackPrice:number|null;fallbackEventAt:number|null|undefined;fallbackSource?:'rest'|'websocket';
  serverAt?:number;responseAt:number}
const fmt=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'})

// Keep the high-frequency updates local to this component, not the chart or engines.
export default function CoinbaseSpotQuote({compact,fallbackPrice,fallbackEventAt,fallbackSource,serverAt,responseAt}:Props){
  const [direct,setDirect]=useState<SpotTick|null>(null)
  const [,refresh]=useState(0)
  const serverClock=useRef({serverAt,responseAt})
  serverClock.current={serverAt,responseAt}
  const now=()=>{
    const {serverAt:at,responseAt:received}=serverClock.current
    const local=Date.now()/1000
    const estimate=typeof at==='number'&&Number.isFinite(at)&&received>0
      ?at+Math.max(0,Date.now()-received)/1000:local
    // Avoid treating HTTP travel time as zero age on a synchronized device.
    return Math.abs(local-estimate)<10?local:estimate
  }
  useEffect(()=>{
    let stopped=false, socket:WebSocket|null=null, reconnect=0, frame=0
    let lastTicker=0
    let latest:SpotTick|null=null, lastMessage=0, delay=1000
    const schedule=()=>{
      if(stopped||reconnect)return
      reconnect=window.setTimeout(()=>{reconnect=0;connect()},delay)
      delay=Math.min(delay*2,15000)
    }
    const connect=()=>{
      if(stopped)return
      lastMessage=performance.now()
      let ws:WebSocket
      try{ws=new WebSocket(coinbaseSocketUrl)}catch{schedule();return}
      socket=ws;lastTicker=performance.now()
      ws.onopen=()=>{
        if(stopped||socket!==ws)return
        lastMessage=performance.now()
        ws.send(JSON.stringify({type:'subscribe',product_ids:['BTC-USD'],channels:['ticker','heartbeat']}))
      }
      ws.onmessage=event=>{
        if(stopped||socket!==ws)return
        lastMessage=performance.now()
        try{
          const msg=JSON.parse(event.data)
          if(msg.type==='error'){ws.close();return}
          const parsed=parseTicker(msg,now(),Date.now(),latest)
          if(!parsed)return
          lastTicker=performance.now();latest=parsed;delay=1000
          if(!frame)frame=window.requestAnimationFrame(()=>{
            frame=0
            if(!stopped&&socket===ws)setDirect(latest)
          })
        }catch{/* malformed messages cannot replace genuine prices */}
      }
      ws.onerror=()=>{if(!stopped&&socket===ws)ws.close()}
      ws.onclose=()=>{
        if(stopped||socket!==ws)return
        socket=null
        if(frame){window.cancelAnimationFrame(frame);frame=0}

        schedule()
      }
    }
    connect()
    const watchdog=window.setInterval(()=>{
      if(socket&&(performance.now()-lastMessage>8000||performance.now()-lastTicker>10000))socket.close()
    },1000)
    const ageTimer=window.setInterval(()=>refresh(n=>n+1),250)
    return ()=>{
      stopped=true
      clearTimeout(reconnect);clearInterval(watchdog);clearInterval(ageTimer)
      if(frame)window.cancelAnimationFrame(frame)
      const ws=socket;socket=null
      if(ws){ws.onopen=null;ws.onmessage=null;ws.onerror=null;ws.onclose=null;ws.close()}
    }
    // serverClock is updated independently, so HTTP responses never reconnect the socket.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[])
  const fallback:SpotTick|null=fallbackPrice!=null&&typeof fallbackEventAt==='number'&&responseAt>0
    ?{price:fallbackPrice,eventAt:fallbackEventAt,receivedAt:responseAt}:null
  const result=chooseSpot(direct,fallback,now(),Date.now())
  const price=result.tick?.price
  useEffect(()=>{publishSpot(price??null)},[price])
  useEffect(()=>()=>publishSpot(null),[])
  const age=result.tick?Math.max(0,now()-result.tick.eventAt):null
  const label=result.source==='direct'?'WebSocket directo · Coinbase':result.source==='fallback'?
    (fallbackSource==='websocket'?'Respaldo · WebSocket del servidor':'Respaldo · REST del servidor'):'Precio en vivo no disponible'
  return <div className={compact?'btc-spot':'pro-quote-section'}>
    {compact?<span>BTC / USD · Coinbase</span>:<h2>BTC / USD · Coinbase</h2>}
    <strong className={compact?undefined:'pro-spot'}>{price===undefined?'—':fmt.format(price)}</strong>
    <small className={price===undefined?'pro-neutral':'pro-up'}>{label} · Solo análisis</small>
    {age!==null&&<small style={age>=2?{color:'#fbbf24'}:undefined}>
      {age>=2?'Dato demorado · ':''}Última operación hace {age.toFixed(1)} s
    </small>}
  </div>
}
