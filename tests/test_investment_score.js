const assert = require('node:assert/strict');
const {test} = require('node:test');
const {calculate,eligible} = require('../docs/investment-score.js');
const row=(id,d=10,i=10,c=50,extra={})=>({id,kraj:'Praha',active:1,skryto:0,vlastnictvi:'Osobní',dispozice:'2+kk',sleva_pct:d,hypotecni_scenare:{20:{irr_vlastniho_kapitalu_pct:i,pokryti_splatky_pct:c}},...extra});
test('all criteria excluded before calculating, including incomplete and extremes',()=>{
 const bad=[{kraj:'Středočeský'},{active:0},{skryto:1},{kontrola:'problem'},{duvod_vyrazeni:'problem'},{vlastnictvi:'Družstevní'},{anuita_stav:'nesplacena'},{anuita_stav:'neznamo'},{dispozice:'Atypický'},{postoupeni_stav:'ano'},{prizemi_text:1},{patro:0},{patro:-1},{puda_vymery:1},{sleva_pct:50.01},{sleva_pct:-50.01},{sleva_pct:null},{hypotecni_scenare:{}}].map((x,j)=>row(j+3,10,10,50,x));
 const clean=[row(1,20,12,60),row(2,-20,8,40)];
 const base=calculate(clean), full=calculate([...clean,...bad]);
 assert.equal(full.n,2); assert.deepEqual(full.mean,base.mean); assert.deepEqual(full.sd,base.sd); assert.deepEqual(full.scores,base.scores);
 assert.ok(eligible(row(99,50))); assert.ok(eligible(row(100,-50)));
});
test('weights and population standard deviation',()=>{
 const r=calculate([row(1,10,1,1),row(2,0,3,3)]);
 assert.deepEqual(r.mean,[5,2,2]); assert.deepEqual(r.sd,[5,1,1]);
 assert.equal(r.scores.get(1).score,0); assert.equal(r.scores.get(2).score,0);
 const b=calculate([row(1,10,1,3),row(2,0,3,1)]);
 assert.equal(b.scores.get(1).score,.5);
});
test('constant metric contributes zero, empty and missing are not scored',()=>{
 assert.equal(calculate([row(1)]).scores.size,0);
 assert.equal(calculate([]).scores.size,0);
 assert.equal(calculate([row(1),row(2)]).scores.get(1).score,0);
});
