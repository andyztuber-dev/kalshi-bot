import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import ts from 'typescript'
const code=ts.transpileModule(readFileSync(new URL('../src/components/coinbaseQuote.ts',import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText
const {parseTicker,chooseSpot}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))
const now=1800000000,local=now*1000
const msg={type:'ticker',product_id:'BTC-USD',time:new Date(local-100).toISOString(),price:'46538.35',sequence:100}
const tick=parseTicker(msg,now,local)
assert.equal(tick.price,46538.35)
assert.equal(parseTicker({...msg,price:'NaN'},now,local),null)
assert.equal(parseTicker({...msg,price:-1},now,local),null)
assert.equal(parseTicker({...msg,product_id:'ETH-USD'},now,local),null)
assert.equal(parseTicker({...msg,time:new Date(local-13000).toISOString()},now,local),null)
assert.equal(parseTicker({...msg,time:new Date(local+3000).toISOString()},now,local),null)
assert.equal(parseTicker({...msg,sequence:99},now,local,tick),null)
assert.equal(chooseSpot(tick,null,now,local).source,'direct')
assert.equal(chooseSpot(tick,{...tick,eventAt:now},now,local).source,'fallback')
assert.equal(chooseSpot(null,tick,now,local).source,'fallback')
assert.equal(chooseSpot(tick,tick,now+13,local+13000).source,'none')
console.log('11 Coinbase quote validation and fallback checks passed')
assert.equal(chooseSpot(tick,null,now+5,local+5000).source,'none')
const {observeSpot,publishSpot}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))
const prices=[]
const unsubscribe=observeSpot(price=>prices.push(price))
publishSpot(49000)
publishSpot(49000)
publishSpot(49001)
publishSpot(null)
unsubscribe()
publishSpot(49002)
assert.deepEqual(prices,[null,49000,49001,null])
