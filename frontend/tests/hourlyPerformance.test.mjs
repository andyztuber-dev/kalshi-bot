import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import ts from 'typescript'
const code=ts.transpileModule(readFileSync(new URL('../src/components/hourlyPerformance.ts',import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText
const {hourKey,hourLabel,hourlyRanking,hourlyLeaders}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))
assert.equal(hourKey(Date.parse('2026-12-21T06:00:00Z')/1000),'00')
assert.equal(hourKey(Date.parse('2026-07-21T06:00:00Z')/1000),'01')
assert.equal(hourLabel('23'),'23:00 – 00:00')
const model=(n,hits)=>({n,hits,hours:{'23':{n,hits}}})
const payload={timezone:'America/Chicago',models:{a:model(4,3),b:model(8,6),c:model(1,1),d:model(0,0),invalid:model(4,5)}}
assert.deepEqual(hourlyRanking(payload,'23',true).map(r=>r.id),['c','b','a'])
assert.equal(hourlyRanking(payload,'23').find(r=>r.n>=4).id,'b')
assert.deepEqual(hourlyRanking(payload,'22'),[])
assert.deepEqual(hourlyRanking(undefined,'23'),[])
assert.deepEqual(hourlyRanking({...payload,timezone:'UTC'},'23'),[])
console.log('8 hourly history checks passed')

assert.deepEqual(hourlyLeaders(hourlyRanking(payload,'23')).map(r=>r.id),['b','a'])
assert.deepEqual(hourlyLeaders(hourlyRanking(payload,'22')),[])
const more={...payload,models:{...payload.models,e:model(5,5),f:model(9,7),g:model(10,7)}}
assert.deepEqual(hourlyLeaders(hourlyRanking(more,'23',true)).map(r=>r.id),['e','f','b'])
console.log('3 top-three historical ranking checks passed')
assert.deepEqual(hourlyRanking(payload,'23').map(r=>r.id),['b','a','c'])
