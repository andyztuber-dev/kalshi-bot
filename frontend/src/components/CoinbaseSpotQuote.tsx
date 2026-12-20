import {useEffect,useRef,useState} from 'react'
import {chooseSpot,coinbaseSocketUrl,parseTicker,type SpotTick} from './coinbaseQuote'

type Props={fallbackPrice:number|null;fallbackEventAt:number|null|undefined;fallbackSource?:'rest'|'websocket';
  serverAt?:number;responseAt:number}
const fmt=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'})

// Keep the high-frequency updates local to this component, not the chart or engines.
export default function CoinbaseSpotQuote({fallbackPrice,fallbackEventAt,fallbackSource,serverAt,responseAt}:Props){
  const [direct,setDirect]=useState<SpotTick|null>(null)
  const [,refresh]=useState(0)
  const serverClock=useRef({serverAt,responseAt})
  serverClock.current={serverAt,responseAt}
  const now=()=>{
    const {serverAt:at,responseAt:received}=serverClock.current
    return typeof at==='number'&&Number.isFinite(at)&&received>0
      ?at+Math.max(0,Date.now()-received)/1000:Date.now()/1000
  }
  useEffect(()=>{
    let stopped=false, socket:WebSocket|null=null, reconnect=0, frame=0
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
      socket=ws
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
          latest=parsed;delay=1000
          if(!frame)frame=window.requestAnimationFrame(()=>{
            frame=0
            if(!stopped&&socket===ws)setDirect(latest)
          })
        }catch{/* malformed messages cannot replace genuine prices */}
      }
      ws.onerror=()=>{if(!stopped&&socket===ws)ws.close()}
      ws.onclose=()=>{
        if(stopped||socket!==ws)return
        socket=null;latest=null
        if(frame){window.cancelAnimationFrame(frame);frame=0}
        setDirect(null)
        schedule()
      }
    }
    connect()
    const watchdog=window.setInterval(()=>{
      if(socket&&performance.now()-lastMessage>(socket.readyState===WebSocket.CONNECTING?8000:15000))socket.close()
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
  const label=result.source==='direct'?'WebSocket directo · Coinbase':result.source==='fallback'?
    (fallbackSource==='websocket'?'Respaldo · WebSocket del servidor':'Respaldo · REST del servidor'):'Precio en vivo no disponible'
  return <div className="pro-quote-section"><h2>BTC / USD · Coinbase</h2>
    <strong className="pro-spot">{price===undefined?'—':fmt.format(price)}</strong>
    <small className={price===undefined?'pro-neutral':'pro-up'}>{label} · Solo análisis</small>
    {result.source==='direct'&&result.tick&&<small>Último dato recibido hace {Math.round(Math.max(0,Date.now()-result.tick.receivedAt)/100)/10} s</small>}
  </div>
}
