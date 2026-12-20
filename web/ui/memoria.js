'use strict';
const Archivio = (() => {
  const chiave='spartacus-ricordi-v1', cache=new Map();
  function leggi(){
    const lista=JSON.parse(localStorage.getItem(chiave)||'[]');
    if(!Array.isArray(lista)||lista.some(x=>typeof x.domanda!=='string'||typeof x.risposta!=='string')) throw Error('Archivio non leggibile');
    return lista;
  }
  function salva(domanda,risposta,precedente=''){
    domanda=domanda.trim(); risposta=risposta.trim();
    if(!domanda||!risposta||domanda.length>500||risposta.length>1000) throw Error('Inserisci domanda e risposta entro i limiti indicati.');
    const lista=leggi().filter(x=>x.domanda!==precedente&&x.domanda.toLowerCase()!==domanda.toLowerCase());
    if(lista.length>=100) throw Error('Limite di 100 ricordi raggiunto.');
    lista.unshift({domanda,risposta});
    localStorage.setItem(chiave,JSON.stringify(lista)); cache.clear();
  }
  function elimina(domanda){
    const lista=leggi().filter(x=>x.domanda!==domanda);
    localStorage.setItem(chiave,JSON.stringify(lista)); cache.clear();
  }
  async function vettori(testi,signal){
    const r=await fetch('/memoria/vettori',{method:'POST',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(testi)});
    if(!r.ok) throw Error('MiniLM non disponibile');
    const v=await r.json();
    if(v.length!==testi.length||v.some(x=>x.length!==384)) throw Error('Vettori non validi');
    return v;
  }
  async function trova(q,signal){
    const lista=leggi();
    if(!lista.length) return {dati:[],metodo:''};
    const normalizza=s=>s.toLowerCase().trim().replace(/[.?!]+$/,'');
    const esatta=lista.find(x=>normalizza(x.domanda)===normalizza(q));
    if(esatta) return {dati:[esatta],metodo:'esatta'};
    const domande=lista.map(x=>x.domanda);
    const mancanti=domande.filter(x=>!cache.has(x));
    let punteggi, metodo='semantica';
    try {
      for(let i=0;i<mancanti.length;i+=16){
        const blocco=mancanti.slice(i,i+16), v=await vettori(blocco,signal);
        blocco.forEach((s,j)=>cache.set(s,v[j]));
      }
      const [query]=await vettori([q.slice(0,1500)],signal);
      punteggi=domande.map(s=>cache.get(s).reduce((a,v,i)=>a+v*query[i],0));
    } catch(e) {
      if(signal?.aborted) throw e;
      metodo='lessicale';
      const parole=termini(q);
      punteggi=domande.map(s=>{
        const t=termini(s), comuni=[...t].filter(w=>parole.has(w)).length;
        return comuni>=2?comuni/Math.sqrt(t.size*parole.size):0;
      });
    }
    const dati=lista.map((x,i)=>({x,p:punteggi[i]})).filter(r=>r.p>=0.65)
      .sort((a,b)=>b.p-a.p).slice(0,2).map(r=>r.x);
    return {dati,metodo};
  }
  return {leggi,salva,elimina,trova};
})();

function strategia(q,scelta,precedenti,documenti,ricordi,richiesta){
  const seguito=precedenti.length&&q.length<100&&/^(e |ora |quindi|continua|perch[eé]|approfondisci|confronta|correggi|verifica)/i.test(q.trim());
  const contesto=seguito?precedenti.slice(-2).map(m=>m.content).join(' ').slice(-700)+' ':'';
  let effort=livello(contesto+q,scelta);
  if(scelta==='auto'){
    if(/ottimizz|dimostra|diagnosi|complessità|passo per passo|\x60{3}|debug|refactor|progetta/i.test(q)
       ||(q.match(/\?/g)||[]).length>=3||documenti>=3&&q.length>100) effort='high';
    else if(effort==='off'&&(documenti||ricordi||seguito||/sintetizz|traduci|riassumi|correggi|scrivi/i.test(q))) effort='low';
  }
  const nome={off:'Rapido',low:'Bilanciato',high:'Approfondito'}[effort];
  return {nome,effort,verifica:richiesta||(scelta==='auto'&&effort==='high')};
}

function calcolo(q){
  const m=q.trim().match(/^(?:(?:quanto (?:fa|vale)|calcola|risolvi)\s*[:]?\s*)?(-?\d{1,12})\s*([+*×x/÷-])\s*(-?\d{1,12})\s*[=?!.]*\s*(?:rispondi solo (?:col|con il) numero[.!]?)?$/i);
  if(!m)return null;
  const a=BigInt(m[1]), b=BigInt(m[3]);
  switch(m[2]){
    case '+':return String(a+b);
    case '-':return String(a-b);
    case '/':case '÷':return b!==0n&&a%b===0n?String(a/b):null;
    default:return String(a*b);
  }
}
function controlla(q,a,fonti){
  const problemi=[], prove=[], numero=calcolo(q);
  if(numero!==null){
    prove.push('calcolo intero');
    if(a.trim()!==numero) problemi.push('Risultato esatto del calcolo: '+numero);
  }
  if(/\b(?:solo|soltanto|esclusivamente|unicamente)\s+(?:un\s+)?json\b/i.test(q)){
    prove.push('sintassi JSON');
    try{JSON.parse(a);}catch{problemi.push('Restituisci JSON valido senza testo aggiuntivo o delimitatori Markdown.');}
  }
  if(fonti.length){
    const citazioni=[...a.matchAll(/\[([^\]\n]{1,250} §\d+)\]/g)].map(m=>m[1]);
    if(citazioni.length)prove.push('identificativi delle fonti');
    if(citazioni.some(s=>!fonti.some(f=>f.fonte===s))) problemi.push('Correggi i riferimenti usando esclusivamente gli identificativi dei brani forniti.');
    if(!citazioni.length&&/\bcita\b/i.test(q)) problemi.push('Manca la citazione richiesta nel formato [file §numero].');
  }
  return {problemi,prove,numero};
}

async function validaRisposta(q,bozza,fonti,history,verifica,signal){
  const primo=controlla(q,bozza,fonti);
  if(primo.numero!==null) return {testo:primo.numero,esito:'Calcolo verificato localmente',rivista:false};
  if(!verifica&&!primo.problemi.length)return {testo:bozza,esito:primo.prove.join(', '),rivista:false};
  try {
    const testo=await revisione(history,bozza,signal,primo.problemi.join(' '));
    const secondo=controlla(q,testo,fonti);
    if(!secondo.problemi.length)return {testo,esito:['Seconda lettura',...secondo.prove].join(' · '),rivista:true};
  }catch(e){
    if(signal?.aborted) return {testo:bozza,esito:'Revisione interrotta',rivista:false};
  }
  return {testo:bozza,esito:primo.problemi.length?'Controllo non superato. '+primo.problemi.join(' '):'Prima risposta conservata · revisione non riuscita',rivista:false};
}
