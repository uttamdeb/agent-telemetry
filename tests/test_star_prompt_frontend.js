/* The free app's one GitHub star request: the card, the daily check and both answers. No Node dependency in the app. */
const fs=require('fs'), path=require('path'), vm=require('vm'), assert=require('assert');
const root=path.resolve(__dirname,'..');
const card={innerHTML:'',hidden:true,dataset:{}};
const document={addEventListener(){},getElementById(id){return id==='starPrompt'?card:null},querySelector(){return null}};
const calls=[];
let reply={ok:true,show:false}, failing=false;
const fetch=async(url,options={})=>{
  calls.push({url,method:options.method,type:(options.headers||{})['Content-Type'],body:JSON.parse(options.body||'null')});
  if(failing) throw new TypeError('Failed to fetch');
  return {ok:reply.ok,json:async()=>({show:reply.show})};
};
const context=vm.createContext({document,console:{...console,error(){}},URLSearchParams,Set,Date,fetch,location:{search:'',hash:''},
  getComputedStyle:()=>({getPropertyValue:()=>"#000"})});
vm.runInContext(fs.readFileSync(path.join(root,'static/core.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(root,'static/charts.js'),'utf8'),context);
const views=fs.readFileSync(path.join(root,'static/views.js'),'utf8');
vm.runInContext(views.slice(0,views.indexOf('document.getElementById("tabs").addEventListener')),context);
const run=code=>vm.runInContext(code,context);

(async()=>{
  // The card: what it says, a real link to the repository that leaves the page, and two answers.
  const html=run('starPromptHTML()');
  assert.match(html,/Enjoying AgentTelemetry\?/);
  assert.match(html,/<a class="btn sm primary" data-star="open" href="https:\/\/github\.com\/uttamdeb\/agent-telemetry" target="_blank" rel="noopener noreferrer">/);
  assert.match(html,/<button type="button" class="btn sm" data-star="later">Not now<\/button>/);

  // The page asks the server once a day; it shows the card only on an explicit yes.
  await run('checkStarPrompt(new Date(2026,11,14,9))');
  assert.deepEqual(calls.map(c=>[c.url,c.method,c.type,c.body.action]),[['/api/star-prompt','POST','application/json','seen']]);
  assert.equal(card.hidden,true); assert.equal(card.innerHTML,'');
  await run('checkStarPrompt(new Date(2026,11,14,18))');
  assert.equal(calls.length,1,'a second load the same day does not ask again');
  reply={ok:true,show:true};
  await run('checkStarPrompt(new Date(2026,11,16,8))');
  assert.equal(calls.length,2); assert.equal(card.hidden,false); assert.match(card.innerHTML,/Star on GitHub/);

  // Either answer hides it at once and tells the server it is done.
  await run('finishStarPrompt()');
  assert.equal(card.hidden,true); assert.equal(card.innerHTML,'');
  assert.equal(calls.at(-1).body.action,'done');

  // A refusal, an error status, a non-true answer or a dead server never show it.
  for(const [r,fail] of [[{ok:false,show:true},false],[{ok:true,show:'yes'},false],[{ok:true,show:true},true]]){
    reply=r; failing=fail; card.hidden=true;
    run('starCheckedDay=null');
    await run('checkStarPrompt(new Date(2026,11,20,8))');
    assert.equal(card.hidden,true,JSON.stringify(r)+' '+fail);
  }
  failing=false;
  // Hiding still works when the "done" request fails; the next day's check asks the server again.
  reply={ok:true,show:true}; run('renderStarPrompt(true)'); failing=true;
  await run('finishStarPrompt()');
  assert.equal(card.hidden,true);

  // Shown above Overview only, and its markup survives refreshes (written once per answer).
  failing=false; reply={ok:true,show:true}; run('starCheckedDay=null');
  await run('checkStarPrompt(new Date(2026,11,21,8))');
  assert.equal(card.hidden,false);
  card.innerHTML+='<!-- focus marker -->';
  run('syncStarPrompt()'); assert.match(card.innerHTML,/focus marker/,'a refresh does not rewrite the card');
  run('S.view="cost"; syncStarPrompt()'); assert.equal(card.hidden,true);
  run('S.view="overview"; syncStarPrompt()'); assert.equal(card.hidden,false);
  // The page carries the empty, hidden card outside every view, so the empty-period swap of a view can't drop it.
  const index=fs.readFileSync(path.join(root,'index.html'),'utf8');
  assert.match(index,/<main id="views">[\s\S]{0,300}<div class="card star-card" id="starPrompt" role="region" aria-label="Star AgentTelemetry on GitHub" hidden><\/div>\s*<!-- =+ OVERVIEW =+ -->/);
  assert.match(fs.readFileSync(path.join(root,'static/app.css'),'utf8'),/\.star-card\[hidden\]\{display:none\}/);
  console.log('Star request: third-day check once a day, explicit yes only, both answers end it, failures stay quiet.');
})().catch(e=>{ console.error(e); process.exit(1); });
