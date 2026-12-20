const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const url='http://127.0.0.1:8090';
async function prova(){
 const html=await (await fetch(url)).text();
 new Function(html.split('<script>')[1].split('</script>')[0]);
 const js=await (await fetch(url+'/assistente.js')).text();
 const ctx={fetch:(p,o)=>fetch(url+p,o)};
 vm.runInNewContext(js,ctx);
 assert.equal(ctx.livello('ciao','auto'),'off');
 assert.equal(ctx.livello('analizza il progetto','auto'),'high');
 assert.equal(ctx.livello('analizza','low'),'low');
 const docs=ctx.indicizza('registro.md','Il codice del deposito Orione vale VELA72.').concat(ctx.indicizza('altro.txt','Il magazzino Aurora usa PINO91.'));
 const risultati=[];
 for(const [q,atteso,nota] of [
 ['Quanto fa 17 * 19? Rispondi solo col numero.','323',''],
 ['Quale codice ha il deposito Orione?','VELA72',''],
 ['Quale colore preferisco? Rispondi solo col nome del colore.','turchese','Il mio colore preferito e turchese.'],
 ['Rispondi con la sola parola FINE.','FINE','']]){
  for(const nuovo of [false,true]){
   const messages=[{role:'user',content:q}], effort=nuovo?ctx.livello(q,'auto'):'off';
   if(nuovo)ctx.arricchisci(messages,nota,ctx.cerca(q,docs));
   const t=Date.now();
   const r=await ctx.fetch('/v1/chat/completions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages,max_tokens:512,reasoning_effort:effort,chat_template_kwargs:{enable_thinking:effort!=='off'},temperature:0})});
   const d=await r.json();if(!r.ok)throw Error(JSON.stringify(d));
   const a=d.choices[0].message.content, ms=Date.now()-t;
   const b=nuovo?await ctx.revisione(messages,a):a;
   const ok=x=>atteso==='VELA72' ? /VELA72/.test(x)&&x.includes('registro.md')&&!x.includes('PINO91') :
      x.trim().replace(/[*_.!]/g,'').toLowerCase()===atteso.toLowerCase();
   const row={q,nuovo,effort,ms,totale:Date.now()-t,token:d.usage.completion_tokens,prima:ok(a),dopo:ok(b),risposta:b};
   risultati.push(row);console.log(JSON.stringify(row));
  }
 }
 fs.writeFileSync(__dirname+'/risultati_otto.json',JSON.stringify(risultati,null,2));
 if(risultati.some(x=>x.nuovo&&!x.dopo))process.exitCode=1;
}
prova().catch(e=>{console.error(e);process.exitCode=1});
