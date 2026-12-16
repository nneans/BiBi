import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import '../source/대시보드/metrics.js';
const M=globalThis.BIBI_METRICS,D=JSON.parse(fs.readFileSync(new URL('../source/대시보드/mdl.json',import.meta.url)));
test('final-model eligible alert population retains exactly the 11 upstream flags',()=>{
  const eligible=Object.values(D.p).filter(p=>M.eligible(p,D.minOp));assert.equal(eligible.length,295);
  assert.equal(eligible.filter(p=>p.up).length,11);
  assert.deepEqual(new Set(eligible.filter(p=>p.up).map(p=>Object.keys(D.p).find(k=>D.p[k]===p))),new Set(D.rising.map(r=>r[0])));
});
test('category shares use exact overall monthly opinions rather than aspect counts',()=>{
  const c=M.categories(D),values=Object.values(c);assert.equal(values.reduce((s,v)=>s+v.pos+v.neg,0),962078);assert.equal(values.reduce((s,v)=>s+v.neg,0),62514);
  const mixed={p:{a:{c:'a',pr:[80],cp:[20],op:100,up:0,top:[],a:[[0,1,1]]},b:{c:'a',pr:[90],cp:[10],op:100,up:0,top:[],a:[]}}};assert.equal(M.categories(mixed).a.neg,30);assert.equal(M.categories(mixed).a.pos,170);
});
test('Wilson order accounts for sample size while retaining raw proportion',()=>{
  assert.ok(M.wilson(70,100)>M.wilson(8,10));assert.equal(M.wilson(0,0),0);
  assert.ok(M.wilson(50,100)<.5);assert.ok(M.wilson(500,1000)>M.wilson(50,100));
});
