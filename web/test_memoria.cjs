const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const store=new Map(), ctx={
 localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},
 fetch:async()=>{throw Error('offline')}
};
vm.runInNewContext(['assistente.js','memoria.js'].map(x=>fs.readFileSync(require('node:path').join(__dirname,'ui',x),'utf8')).join('\n')+'\nthis.mem=Archivio;',ctx);
async function test(){
 const {strategia,controlla,calcolo,mem,validaRisposta}=ctx;
 assert.equal(strategia('ciao','auto',[],0,0,false).nome,'Rapido');
 assert.equal(strategia('continua','auto',[{content:'Analizza una rete'}],0,0,false).verifica,true);
 assert.equal(strategia('Analizza','off',[],0,0,false).effort,'off');
 assert.equal(strategia('spiega','auto',[],0,0,false).nome,'Bilanciato');
 assert.equal(calcolo('12 / 5'),null);
 assert.equal(calcolo('2/0'),null);
 assert.equal(calcolo('3+2*5'),null);
 assert.equal(calcolo('999999999999 * 999999999999'),'999999999998000000000001');
 assert.equal((await validaRisposta('Quanto fa 17 * 19?','322',[],[],false)).testo,'323');
 assert.equal(controlla('cita','[test.md §9]',[{fonte:'test.md §1'}]).problemi.length,1);
 assert.equal(controlla('cita','[test.md §1]',[{fonte:'test.md §1'}]).problemi.length,0);
 mem.salva('Dove ho parcheggiato la mia macchina?','ROSSO');
 mem.salva('Dove ho parcheggiato la mia macchina?','BLU');
 assert.equal(mem.leggi().length,1);
 assert.equal((await mem.trova('Dove ho parcheggiato la mia macchina')).dati[0].risposta,'BLU');
 assert.equal((await mem.trova('macchina parcheggiato dove')).metodo,'lessicale');
 assert.equal((await mem.trova('portatile')).dati.length,0);
 mem.elimina(mem.leggi()[0].domanda);
 assert.equal(mem.leggi().length,0);
 const risposta=content=>async()=>({ok:true,json:async()=>({choices:[{finish_reason:'stop',message:{content}}]})});
 ctx.fetch=risposta('{"x":3}');
 const ok=await validaRisposta('Solo JSON','{x:3}',[],[],false);
 assert.equal(ok.testo,'{"x":3}');assert.ok(ok.rivista);
 ctx.fetch=risposta('no');
 const errore=await validaRisposta('Solo JSON','{x:3}',[],[],false);
 assert.match(errore.esito,/non superato/);
 assert.equal(errore.testo,'{x:3}');
 console.log('Verifiche locali superate');
}
test().catch(e=>{console.error(e);process.exitCode=1});
