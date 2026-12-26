/* Development checks only. The application itself still has no Node dependency. */
const fs=require('fs'), path=require('path'), vm=require('vm'), assert=require('assert');
const root=path.resolve(__dirname,'..');
const document={addEventListener(){},getElementById(){return null},querySelector(){return null}};
const context=vm.createContext({document,console,URLSearchParams,Set,Date,location:{search:'',hash:''},
  getComputedStyle:()=>({getPropertyValue:()=>"#000"})});
vm.runInContext(fs.readFileSync(path.join(root,'static/core.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(root,'static/charts.js'),'utf8'),context);
const views=fs.readFileSync(path.join(root,'static/views.js'),'utf8');
vm.runInContext(views.slice(0,views.indexOf('document.getElementById("tabs").addEventListener')),context);
const run=code=>vm.runInContext(code,context);
assert.equal(run(`RAW={project_aliases:{old:'current'}}; S.projs=new Set(['old','current']); canonicalProjectFilters(); [...S.projs].join(',')`),'current');
assert.equal(run(`RAW={project_aliases:{a:'b',b:'a'}}; S.projs=new Set(['a']); canonicalProjectFilters(); [...S.projs].join(',')`),'a');
run(`RAW=null; S.projs=new Set()`);
assert.equal(run(`SRC.codex.icon`),'openai');
assert.equal(run(`SRC.opencode.label`),'OpenCode');
assert.match(run(`toolLabel('opencode')`),/>OpenCode</);
assert.match(run(`srcBadge('opencode')`),/OpenCode/);
assert.equal(run(`sdkUsageNote({source:'copilot'})`),'');
assert.match(run(`sdkUsageNote({copilot_sdk:{usage_status:'unavailable',missing_turns:1}})`),/unavailable, not zero/);
assert.match(run(`sdkUsageNote({copilot_sdk:{usage_status:'partial',errors:2,aborts:1}})`),/2 SDK errors/);
assert.match(run(`sdkUsageBadge({copilot_sdk:{usage_status:'unavailable'}})`),/tabindex="0"/);
assert.equal(run(`sdkUsageBadge({copilot_sdk:{usage_status:'recorded'}})`),'');
assert.equal(run(`sdkField({copilot_sdk:{recorded_fields:['in','out']}},'cc','0')`),'Unavailable');
assert.equal(run(`sdkField({copilot_sdk:{recorded_fields:['cc']}},'cc','0')`),'0');
assert.match(run(`sdkUsageDetails({copilot_sdk:{usage_status:'recorded',usage_sources:['vscode_turn_usage']}})`),/VS Code saved turn totals/);
assert.match(run(`sdkUsageDetails({copilot_sdk:{usage_status:'recorded',usage_sources:['usage_receipts']}})`),/Saved SDK per-call receipts/);
assert.match(run(`sdkUsageNote({copilot_sdk:{usage_status:'partial',missing_turns:2}})`),/2 session turns without fully reconciled usage/);
assert.doesNotMatch(run(`sdkUsageDetails({copilot_sdk:{usage_status:'partial',limitations:['undated_usage'],shutdown_totals:[{model:'<img src=x onerror=alert(1)>',in:100}]}})`),/<img src=x/);
assert.match(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:89,resets_at:2000},{observed_at:1000},1000)`),/89% left/);
assert.match(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:0,resets_at:2000},{observed_at:1000},1000)`),/value="0"/);
assert.doesNotMatch(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:null,resets_at:null},{observed_at:1000},1000)`),/<progress|100% left/);
assert.match(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:89,resets_at:1100},{observed_at:1000},1301)`),/Stale|Reset passed/);
assert.match(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:89,resets_at:1100},{observed_at:1000},1301)`),/89% left/);
assert.doesNotMatch(run(`quotaWindowHTML({label:'<img src=x onerror=alert(1)>',remaining_percent:89,resets_at:2000},{observed_at:1000},1000)`),/<img src=x/);
// Run-out forecast: the server's estimate, shown with its basis, never for a passed reset or an unknown percentage.
const T0=1797094171, quota=f=>`quotaWindowHTML({label:'5-hour limit',remaining_percent:40,resets_at:${T0+3600},forecast:${f}},{observed_at:${T0}},${T0})`;
assert.match(run(quota(`{since:${T0-14400},runs_out_at:${T0+1800}}`)),/At the pace since <time datetime="[^"]+">[^<]+<\/time>, it runs out around <time datetime="[^"]+">[^<]+<\/time><\/p>/);
assert.match(run(quota(`{since:${T0-14400},runs_out_at:${T0+1800}}`)),/warn-ic" aria-hidden="true">⚠/);
assert.match(run(quota(`{since:${T0-14400},runs_out_at:null}`)),/it lasts until the reset/);
assert.doesNotMatch(run(quota(`{since:${T0-14400},runs_out_at:null}`)),/⚠/);
assert.match(run(`quotaForecastHTML({since:${T0-14400},runs_out_at:${T0-60}},${T0})`),/may already have run out/);
assert.match(run(`quotaForecastHTML({since:${T0-14400},runs_out_at:null},${T0})`),/title="Estimate from the share used so far, not a figure from the provider\."/);
for(const bad of ['null','undefined','{}',`{since:'x',runs_out_at:null}`,`{since:${T0},runs_out_at:'soon'}`,`{since:${T0},runs_out_at:NaN}`,'{since:1e20,runs_out_at:null}',`{since:${T0},runs_out_at:1e20}`])
  assert.equal(run(`quotaForecastHTML(${bad},${T0})`),'',bad);
assert.doesNotMatch(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:40,resets_at:${T0},forecast:{since:${T0-18000},runs_out_at:null}},{observed_at:${T0-60}},${T0+1})`),/quota-forecast/);
assert.doesNotMatch(run(`quotaWindowHTML({label:'5-hour limit',remaining_percent:null,resets_at:${T0+60},forecast:{since:${T0-18000},runs_out_at:null}},{observed_at:${T0}},${T0})`),/quota-forecast/);
// A time today reads as a clock time; later in the week with its weekday; further off with its date.
assert.doesNotMatch(run(`quotaWhen(${T0+60},${T0})`),/Mon|Tue|Wed|Thu|Fri|Sat|Sun|Dec/);
assert.match(run(`quotaWhen(${T0+3*86400},${T0})`),/Mon|Tue|Wed|Thu|Fri|Sat|Sun/);
assert.match(run(`quotaWhen(${T0+8*86400},${T0})`),/Dec|Jan/);
assert.match(run(`sessionAccountDetails({source:'codex',account_metadata:{creator_account_id:'creator-A'}})`),/Thread creator account/);
assert.match(run(`sessionAccountDetails({source:'claude'})`),/Not recorded/);
assert.doesNotMatch(run(`sessionAccountDetails({source:'claude',account_metadata:{recorded_account_ids:['<img src=x onerror=alert(1)>']}})`),/<img src=x/);
assert.doesNotMatch(run(`accountEntryHTML({source:'codex',profile:'<img src=x onerror=alert(1)>',identity:{auth:'apiKey',email:'<img src=x>',plan:null},snapshots:[]})`),/<img src=x/);
{
  const spend=run(`overviewSpendSummary({cost:209.49},['2026-10-14','2026-10-15'],
    [{date:'2026-10-14',cost:100},{date:'2026-10-15',cost:109.49}])`);
  assert.equal(spend.label,'Est. spend');
  assert.equal(spend.value,'$209','Overview spend must use complete priced record costs with the design’s whole-dollar formatting');
  assert.match(spend.title,/cache reads are included/);
  assert.match(spend.spark,/<svg/,'The spend row should retain its wide trend sparkline');
  const cache=run(`overviewCacheDetail({tok:1190000000,cr:1137000000})`);
  assert.equal(cache.value,'53M','Excluded-cache tokens must be total tokens minus cached reads, rounded to whole millions');
  assert.match(cache.title,/Tokens excluding cache reads: 53M\./);
  assert.equal(run(`overviewCacheDetail({tok:1190000000,cr:52700000}).value`),'1.14B');
  assert.match(cache.title,/remain included in estimated spend/);
  assert.equal(run(`overviewCacheDetail({tok:100,cr:120}).value`),'0','Malformed overcount must not produce negative excluded tokens');
  const hero=run(`heroHTML({label:'Tokens',value:'1.19B',
    valueTooltip:{id:'ovTokenTooltip',text:overviewCacheDetail({tok:1190000000,cr:1137000000}).title},
    feature:{label:'Est. spend',value:'$209',title:'API estimate',spark:'<svg></svg>'},
    facts:[{l:'Daily average',v:'27.6M'}]})`);
  assert.match(hero,/<div class="hero-value" tabindex="0" aria-describedby="ovTokenTooltip">1.19B<\/div>/);
  assert.match(hero,/id="ovTokenTooltip" role="tooltip">Tokens excluding cache reads: 53M\./);
  assert.doesNotMatch(hero,/>53M<|Excluded Cache|hero-secondary/,'Cache-excluded count must appear only in the hover tooltip');
  assert.doesNotMatch(hero,/<div class="hero-value"[^>]*title=/,'Use the visible tooltip instead of a delayed browser title');
  assert.match(run(`heroHTML({label:'Tokens',value:'1',valueTooltip:{id:'"<id>',text:'"<unsafe>'}})`),/id="&quot;&lt;id&gt;" role="tooltip">&quot;&lt;unsafe&gt;/);
  assert.ok(hero.indexOf('hero-feature')<hero.indexOf('hero-facts'));
  assert.match(hero,/hero-feature-spark/);
}
{
  // Render the actual Overview with mock DOM/usage, without Chart.js or a real ledger.
  const nodes=new Map();
  const node=id=>{
    if(!nodes.has(id)) nodes.set(id,{tagName:'DIV',innerHTML:'',style:{},attributes:{},
      classList:{toggle(){}},setAttribute(k,v){this.attributes[k]=v},
      querySelector:()=>({addEventListener(){}})});
    return nodes.get(id);
  };
  const overview=vm.createContext({console,Date,Set,URLSearchParams,location:{search:'',hash:''},
    document:{addEventListener(){},getElementById:node,
      querySelector:selector=>selector==='.tv[data-tv="monthlyRhythm"]'?node('monthToggle'):null},
    getComputedStyle:()=>({getPropertyValue:()=>"#000"})});
  for(const file of ['static/core.js','static/charts.js'])
    vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),overview);
  vm.runInContext(views.slice(0,views.indexOf('document.getElementById("tabs").addEventListener')),overview);
  const check=code=>vm.runInContext(code,overview);
  check(`var calendarDays;
    mk=()=>{}; renderDeviceDistribution=()=>{}; renderHighlights=()=>{};
    renderHeat=()=>{}; renderTokenMix=()=>{};
    renderCalendar=days=>{calendarDays=days};
    var windows=activityMonthWindows(12), today=windows[11].to;
    var tomorrow=new Date(today+'T00:00:00');tomorrow.setDate(tomorrow.getDate()+1);
    var exactRow={date:today,source:'copilot',device:'Mac',model:'M',project:'P',ide:'VS Code',
      in:900000,out:100000,cost:10,asst:9,user:8,active:600,
      exact:{in:1000,out:200,cost:.25,asst:1,user:1,active:60}};
    RAW={device:{id:'Mac'},devices:[],sessions:[],hourly:[],model_vendor:{M:'OpenAI'},
      records:[exactRow,{...exactRow,exact:null},
        {...exactRow,date:windows[0].from,source:'codex',in:300,out:100,exact:null},
        {...exactRow,date:'2000-01-01'},
        {...exactRow,date:dkey(tomorrow)}]};
    S.preset='custom'; S.from=today; S.to=today; S.exactOnly=true;
    S.tools=new Set(['copilot','codex']);
    var originalRecords=JSON.stringify(RAW.records);
    viewOverview(slice());`);
  assert.equal(check('totals(slice().recs).tok'),1200,'Hero must use the exact Copilot subset');
  assert.equal(check('monthlyRhythmRows()[11].value'),1200,'Monthly bars must exclude estimated and future usage');
  assert.equal(check('monthlyRhythmRows()[0].value'),400,'The fixed month window must retain older exact tool usage');
  assert.equal(check('monthlyRhythmRows().reduce((n,r)=>n+r.value,0)'),1600,'Monthly history must exclude dates before its 12-month window');
  assert.equal(check('calendarDays[today]'),1200,'Activity calendar and hero must use the same precision');
  assert.equal(check('JSON.stringify(RAW.records)===originalRecords'),true,'Rendering must not mutate telemetry');
  for(const [filter,value] of [['tools','claude'],['models','Missing'],['provs','Anthropic'],
      ['projs','Missing'],['ides','Missing'],['devs','PC']]){
    check(`var savedFilter=S.${filter}; S.${filter}=new Set([${JSON.stringify(value)}]); viewOverview(slice());`);
    assert.equal(check('monthlyRhythmRows().reduce((n,r)=>n+r.value,0)'),0,filter+' must filter monthly activity');
    assert.equal(check('Object.keys(calendarDays).length'),0,filter+' must filter the calendar');
    check(`S.${filter}=savedFilter;`);
  }
  check(`S.exactOnly=false;viewOverview(slice());`);
  assert.equal(check('monthlyRhythmRows()[11].value'),2000000,'Normal mode must retain estimated contributions');
  assert.equal(check('calendarDays[today]'),2000000);
  for(const metric of ['tokens','cost','messages','time']){
    check(`S.metric=${JSON.stringify(metric)};S.exactOnly=true;viewOverview(slice());`);
    const hero=node('ovHero').innerHTML, tiles=node('kpis').innerHTML;
    assert.equal(hero.includes('role="tooltip"'),metric==='tokens','Only token mode needs the cache tooltip');
    assert.match(hero+tiles,/Est\. spend/,metric+' must retain an estimated spend summary');
    assert.equal((tiles.match(/Est\. spend/g)||[]).length,['messages','time'].includes(metric)?1:0,
      metric+' must not duplicate spend already shown in the hero');
    if(['messages','time'].includes(metric)) assert.match(tiles,/>\$0\.25</,'Spend must use exact filtered costs');
  }
  assert.match(check('chartTable("monthlyRhythm")'),/>1,200</,'Monthly table must show full token counts');
  assert.equal((check('chartTable("monthlyRhythm")').match(/<tr>/g)||[]).length,13,'All 12 months need a table row');
  check(`S.tableView.add('monthlyRhythm');applyTableView('monthlyRhythm');`);
  assert.equal(node('tv-monthlyRhythm').hidden,false);
  assert.equal(node('monthlyRhythm').style.display,'none');
  assert.equal(node('monthlyRhythmCard').style.display,undefined,'Table toggle must keep the card and its controls visible');
  assert.equal(node('monthToggle').attributes['aria-pressed'],'true');
  check(`S.tools=new Set(['claude']);viewOverview(slice());`);
  assert.match(node('monthlyRhythm').innerHTML,/No activity/);
  assert.doesNotMatch(node('tv-monthlyRhythm').innerHTML,/>1,200</,'Open table must refresh when filters change');
  assert.equal((node('tv-monthlyRhythm').innerHTML.match(/>0<\/td>/g)||[]).length,12,'Empty filters must retain zero-valued months');
  assert.equal(node('tv-monthlyRhythm').hidden,false,'Re-render must preserve the table choice');
  check(`S.tableView.delete('monthlyRhythm');applyTableView('monthlyRhythm');`);
  assert.equal(node('tv-monthlyRhythm').hidden,true);
  assert.equal(node('monthlyRhythm').style.display,'');
  // Existing canvas twins must continue hiding only their chart container.
  node('dailyChart').tagName='CANVAS';node('dailyChart').parentElement=node('dailyBox');
  check(`charts.dailyChart={data:{labels:['Day'],datasets:[{label:'Tokens',data:[42]}]}};
    S.tableView.add('dailyChart');applyTableView('dailyChart');`);
  assert.equal(node('dailyBox').style.display,'none');
  assert.match(node('tv-dailyChart').innerHTML,/>42</);
  console.log('Overview retains spend across metrics and applies precision/dimension filters to monthly and daily activity; SVG and canvas table twins remain usable.');
}
const shell=fs.readFileSync(path.join(root,'index.html'),'utf8');
const overviewShell=shell.slice(shell.indexOf('id="v-overview"'),shell.indexOf('id="v-cost"'));
const costShell=shell.slice(shell.indexOf('id="v-cost"'),shell.indexOf('id="v-models"'));
assert.doesNotMatch(overviewShell,/accountLimitsCard/);
assert.ok(costShell.indexOf('accountLimitsCard')>costShell.indexOf('tv-dailyCost'),'Limits must follow every other Cost card');
{
  const host={innerHTML:costShell,dataset:{}}, filtersNode={style:{display:""},classList:{toggle(){}}}, node={textContent:""}, today=run('dkey(new Date())');
  let costRenders=0;
  const emptyCost=vm.createContext({Date,Set,console,Object,dkey:date=>run(`dkey(new Date(${date.getTime()}))`),
    RAW:{records:[],device:{id:'local'},sessions:[{source:'codex',days:{[today]:[1]}}]},
    S:{view:'cost',devs:new Set(),tools:new Set(['codex'])},VIEW_TITLES:{cost:'Cost',overview:'Overview'},
    document:{querySelectorAll:()=>[],getElementById:id=>id==='v-cost'?host:id==='filters'?filtersNode:node},
    syncRangeUI(){},syncMetricUI(){},buildFilterPanels(){},renderPills(){},renderSidebarDevices(){},filtersToURL(){},
    EXT:{views:[],panels:[]},slice:()=>({recs:[],sessions:[]}),viewCost(){costRenders++;}});
  emptyCost.hasPrev=()=>false;
  vm.runInContext(views.slice(views.indexOf('function activeQuotaSources('),views.indexOf('function quotaEntries(')),emptyCost);
  vm.runInContext(views.slice(views.indexOf('const VIEW_HTML={};'),views.indexOf('function syncSearchBoxes(')),emptyCost);
  vm.runInContext('renderAll()',emptyCost);
  assert.equal(costRenders,1,'An empty historical date range must not suppress current quotas');
  assert.equal(filtersNode.style.display,'','The Cost view should keep the shared page header visible');
  assert.match(host.innerHTML,/accountLimitsCard/);
  vm.runInContext('RAW.sessions=[];renderAll()',emptyCost);
  assert.match(host.innerHTML,/No activity/,'No current sessions should keep the regular empty view');
}
run(`var previousQuotaRaw=RAW;var quotaDay='2026-10-13';var quotaNow=new Date('2026-10-13T12:00:00');
 RAW={device:{id:'local'},sessions:[{source:'codex',device:'local',days:{[quotaDay]:[0,0,0,0,0,0,1]}},
   {source:'claude',device:'local',days:{'2026-10-12':[1]}},{source:'claude',device:'remote',days:{[quotaDay]:[1]}}]};`);
assert.equal(run(`activeQuotaSources(quotaNow).join(',')`),'codex','Yesterday and remote sessions must not show tools');
run(`RAW.sessions.push({source:'claude',device:'local',days:{},compactions:[{date:quotaDay}]});`);
assert.equal(run(`activeQuotaSources(quotaNow).join(',')`),'codex,claude','Compaction-only activity counts as a session today');
run(`S.tools.delete('claude');`);
assert.equal(run(`activeQuotaSources(quotaNow).join(',')`),'codex');
run(`S.tools.add('claude');S.devs.add('remote');`);
assert.equal(run(`activeQuotaSources(quotaNow).length`),0,'Private account cards must not appear for remote-only devices');
run(`S.devs.clear();RAW.sessions=[{source:'codex',start:'2026-10-13T09:00:00',days:{}}];`);
assert.equal(run(`activeQuotaSources(quotaNow).join(',')`),'codex','A newly started session can have no usage yet');
assert.equal(run(`activeQuotaSources(new Date('2026-10-14T12:00:00')).length`),0,'Visibility must update at midnight');
run(`var quotaSnapshot={origin:'Local Codex log',limit_id:'codex',observed_at:1000,windows:[{label:'5-hour limit',remaining_percent:89,resets_at:2000}]};
 ACCOUNTS={entries:[{source:'codex',device:'local',profile:'C:\\\\Users\\\\fixture\\\\.codex',identity:null,snapshots:[]},
  {source:'codex',device:'local',profile:'C:/Users/fixture/.codex',identity:null,snapshots:[quotaSnapshot]},
  {source:'codex',device:'local',profile:'C:/Users/fixture/.codex',identity:null,snapshots:[{...quotaSnapshot,limit_id:'premium',windows:[]}]},
  {source:'codex',device:'remote',profile:'remote',identity:null,snapshots:[quotaSnapshot]}]};`);
assert.equal(run(`quotaEntries('codex').length`),1,'Path separators must not duplicate the same profile');
assert.equal(run(`quotaEntries('codex')[0].snapshots.length`),1,'Empty and remote buckets must be hidden');
const tidyQuota=run(`accountEntryHTML(quotaEntries('codex')[0])`);
assert.match(tidyQuota,/89% left/);
assert.match(tidyQuota,/Account unverified/);
assert.match(tidyQuota,/data-account-refresh="codex"/);
assert.doesNotMatch(tidyQuota,/CLI profile:|Account \/ auth \/ plan unavailable|Quota percentages unavailable|Reported plan:|billing account is not recorded|premium/);
run(`ACCOUNTS.entries[0].identity={auth:'apiKey',email:'fixture@example.invalid'};`);
const apiQuota=run(`accountEntryHTML(quotaEntries('codex')[0])`);
assert.match(apiQuota,/API key · fixture@example.invalid/);
assert.doesNotMatch(apiQuota,/<progress|89% left/,'An API-key sign-in must not show an old subscription quota');
run(`ACCOUNTS.entries[0].identity=null;ACCOUNTS.entries.push({source:'codex',profile:'/other-profile',snapshots:[quotaSnapshot]});`);
assert.equal(run(`quotaEntries('codex').length`),2,'Distinct profiles must remain separate');
assert.match(run(`accountEntryHTML(quotaEntries('codex')[1])`),/Profile 2/);
assert.match(run(`accountEntryHTML({source:'claude',snapshots:[]})`),/How to show Claude limits/);
// Connect Claude's status line: only this machine's own dashboard gets a state, and each state has one control.
const claudeCard=state=>{run(`ACCOUNTS={entries:[],claude_statusline:${JSON.stringify(state)}}`);return run(`accountEntryHTML({source:'claude',snapshots:[]})`);};
assert.match(claudeCard({state:'off'}),/data-statusline="connect"[^>]*>Connect Claude's status line</);
assert.doesNotMatch(claudeCard({state:'off'}),/How to show Claude limits|data-statusline="disconnect"/);
assert.match(claudeCard({state:'connected'}),/Status line connected\. Limits appear after Claude Code's next reply/);
assert.match(claudeCard({state:'connected'}),/data-statusline="disconnect"/);
assert.match(claudeCard({state:'connected',reading:{observed_at:1797234000,limits:0}}),/reported no plan limits: API-key sign-ins have none/);
assert.doesNotMatch(claudeCard({state:'connected',reading:{observed_at:1797234000,limits:2}}),/no plan limits/);
assert.doesNotMatch(claudeCard({state:'off',reading:{observed_at:1797234000,limits:0}}),/no plan limits/);
assert.doesNotMatch(claudeCard({state:'connected'}),/data-statusline="connect"/);
assert.match(claudeCard({state:'broken',error:'<img src=x> gone'}),/warnbar">&lt;img src=x&gt; gone[\s\S]*data-statusline="connect"[^>]*>Reconnect</);
assert.match(claudeCard({state:'unreadable',error:"isn't valid <b>JSON</b>"}),/isn't valid &lt;b&gt;JSON/);
assert.doesNotMatch(claudeCard({state:'unreadable'}),/data-statusline/);
assert.match(claudeCard({state:'<script>'}),/How to show Claude limits/,'An unknown state must fall back to the written steps');
run(`ACCOUNTS={entries:[],claude_statusline:{state:'off'}}`);
assert.doesNotMatch(run(`accountEntryHTML({source:'claude',snapshots:[quotaSnapshot]})`),/data-statusline/,'Limits that already show need no connect button');
assert.doesNotMatch(run(`accountEntryHTML({source:'codex',snapshots:[]})`),/data-statusline/,'Codex has no status line to connect');
run(`RAW=previousQuotaRaw;ACCOUNTS=null;`);
assert.equal(run(`SRC.claude.icon`),run(`SRC['claude-desktop'].icon`));
for(const source of run(`ORDER`)){
  const name=run(`SRC[${JSON.stringify(source)}].icon`);
  assert.ok(fs.existsSync(path.join(root,'static/tool-icons',name+'.svg')),source+' lacks its bundled mark');
  assert.ok(run(`toolIcon(${JSON.stringify(source)})`).includes('role="img"'));
  assert.ok(!run(`toolIcon(${JSON.stringify(source)})`).includes('https://'),'Logo fetch would leak a local dashboard visit');
}
assert.ok(run(`toolDot('codex')`).includes('/static/tool-icons/openai.svg'));
assert.ok(run(`srcBadge('copilot')`).includes('/static/tool-icons/copilot.svg'));
assert.ok(run(`toolLabel('codex')`).includes('aria-hidden="true"'));
assert.ok(run(`legendHTML('test',[{source:'codex',label:'Codex',color:'#fff'}])`).includes('data-k="Codex"'));
assert.ok(!run(`toolIcon('<img src=x onerror=alert(1)>')`).includes('<img src=x'));
{
  // A model's maker mark: the backend's four providers, then the model families it files under "Other",
  // as the parsers spell them (PRICING, OpenCode, Copilot, Cursor, Hermes). Unknown makers get no mark.
  const makers={
    'Claude Opus 5.5':'anthropic','GPT-6.2 Sol':'openai','GPT-6.1 Terra (fast)':'openai','o3':'openai','GPT-OSS':'openai',
    'Gemini 3 Flash':'google','Gemma 4 26B':'google','Muse Ember 1.1':'meta','muse-ember-1.1-instruct':'meta',
    'MAI Code 2 Flash':'microsoft','MAI-Code-1.1-Flash':'microsoft','MAI Code 2':'microsoft',
    'GLM 5.3':'zai','GLM 5.2':'zai','Kimi K2.7 Code':'moonshot','Kimi K3':'moonshot',
    'DeepSeek V4 Flash Free':'deepseek','Qwen 3.7 Max':'qwen','qwen3-coder':'qwen','Grok Code Fast 1':'xai',
    'Codestral 25.08':'mistral','Devstral Medium':'mistral','MiniMax M2':'minimax','Cursor Composer 2':'cursor',
    'Hermes 4 405B':'nous','nousresearch/hermes-4-70b':'nous',
    'Raptor Mini':null,'Big Pickle':null,'North Mini Code':null,'codex-auto-review':null,'Unknown':null,'Auto':null,'(synthetic)':null,
  };
  const vendors={'Claude Opus 5.5':'Anthropic','GPT-6.2 Sol':'OpenAI','GPT-6.1 Terra (fast)':'OpenAI','o3':'OpenAI','GPT-OSS':'OpenAI',
    'Gemini 3 Flash':'Google','Gemma 4 26B':'Google','Muse Ember 1.1':'Meta','muse-ember-1.1-instruct':'Meta'};
  run(`RAW={model_vendor:${JSON.stringify(vendors)}}`);
  for(const [model,maker] of Object.entries(makers))
    assert.equal(run(`modelMaker(${JSON.stringify(model)})`),maker,model);
  for(const key of run(`Object.keys(MAKERS)`)){
    const icon=run(`MAKERS[${JSON.stringify(key)}].icon`);
    assert.ok(fs.existsSync(path.join(root,'static/tool-icons',icon+'.svg')),key+' lacks its bundled mark');
    const html=run(`makerIcon(${JSON.stringify(key)})`);
    assert.match(html,/role="img" aria-label="Made by [^"]+"/);
    assert.ok(html.includes(`/static/tool-icons/${icon}.svg`) && !html.includes('https://'));
  }
  assert.match(run(`modelIcon('GPT-6.2 Sol',true)`),/aria-hidden="true"[^>]*><img src="\/static\/tool-icons\/openai\.svg"/);
  assert.equal(run(`modelIcon('Big Pickle')`),'','an unknown maker draws nothing');
  assert.match(run(`modelIcon('Big Pickle',false,true)`),/maker-icon none" aria-hidden="true"/,'a table keeps the room');
  assert.match(run(`providerIcon('Meta')`),/meta\.svg/);
  assert.equal(run(`providerIcon('Other')`),'');
  assert.match(run(`legendHTML('m',[{label:'MAI Code 2 Flash',model:'MAI Code 2 Flash',color:'#fff'}])`),/microsoft\.svg[^]*MAI Code 2 Flash/);
  assert.match(run(`legendStatic([{label:'Anthropic',provider:'Anthropic',color:'#fff'}])`),/anthropic\.svg/);
  assert.doesNotMatch(run(`legendHTML('m',[{label:'<img src=x onerror=alert(1)>',model:'<img src=x onerror=alert(1)>',color:'#fff'}])`),/<img src=x/);
  // Model and provider names carry the maker's mark and no colour swatch; the bar keeps the colour,
  // an unknown maker keeps the mark's room, and a row with no maker (a token kind) keeps its swatch.
  assert.match(run(`providerIcon('Other',true,true)`),/maker-icon none" aria-hidden="true"/);
  {
    const html=run(`(()=>{const el={};barList(el,[{label:'GPT-6.2 Sol',model:'GPT-6.2 Sol',value:3,color:'#1baf7a'},
      {label:'Big Pickle',model:'Big Pickle',value:2,color:'#884466'},{label:'Cache read',value:1,color:'#2a78d6'}]);return el.innerHTML})()`);
    const rows=html.split('<div class="bar-row');
    assert.match(rows[1],/openai\.svg/); assert.doesNotMatch(rows[1],/class="sw"/); assert.match(rows[1],/bar-fill[^>]*background:#1baf7a/);
    assert.match(rows[2],/maker-icon none/); assert.doesNotMatch(rows[2],/class="sw"/);
    assert.match(rows[3],/class="sw" style="background:#2a78d6"/);
  }
  {
    const panel={};
    run(`document.getElementById=()=>globalThis.__panel`); context.__panel=panel;
    run(`multiPanel('p',[{key:'Meta',label:'Meta',provider:'Meta',color:'#e8a33a'},{key:'Other',label:'Other',provider:'Other',color:'#e87ba4'},
      {key:'GPT-6.2 Sol',label:'GPT-6.2 Sol',model:'GPT-6.2 Sol',color:'#1baf7a'}],new Set())`);
    run(`document.getElementById=()=>null`);
    assert.doesNotMatch(panel.innerHTML,/class="sw"/);
    assert.match(panel.innerHTML,/meta\.svg[^]*maker-icon none[^]*openai\.svg/);
  }
  for(const fn of ['viewOverview','viewModels']){
    const src=views.slice(views.indexOf(`function ${fn}(`)); const body=src.slice(0,src.indexOf('\nfunction ',1));
    assert.doesNotMatch(body,/class="sw" style="background:\$\{(modelColor|provColor)\(/,fn+' puts a swatch beside a model or provider name');
  }
  // Every maker mark is in each package's file list, so no build ships a broken image.
  const lists=['pyproject.toml','MANIFEST.in','vscode/scripts/backend-files.js','tests/check_python_distribution.py']
    .map(name=>[name,fs.readFileSync(path.join(root,name),'utf8')]);
  for(const icon of new Set(run(`Object.values(MAKERS).map(m=>m.icon)`)))
    for(const [name,text] of lists) assert.ok(text.includes(`static/tool-icons/${icon}.svg`),`${name} lacks ${icon}.svg`);
  for(const [name,text] of lists) assert.ok(text.includes('static/tool-icons/LICENSE.lobe-icons.txt'),`${name} lacks the Lobe Icons licence`);
  run(`RAW=null`);
}
assert.ok(!run(`renameButton({device:'Mac',source:'codex',id:'fixture',title:'<img src=x onerror=alert(1)>'})`).includes('<img src=x'));
assert.notEqual(run(`sessionIdentity({device:'Mac',source:'codex',id:'same'})`),
                run(`sessionIdentity({device:'PC',source:'codex',id:'same'})`));
assert.notEqual(run(`sessionIdentity({device:'Mac',source:'claude',id:'same',rename_id:'same-uuid-one'})`),
                run(`sessionIdentity({device:'Mac',source:'claude',id:'same',rename_id:'same-uuid-two'})`));
run(`let haikuPreviousRaw=RAW;
 RAW={pricing:{'Claude Haiku 5.5':[.1,.5,.125,.2,.01]},
      prices:{'Claude Haiku 5.5':[.1,.5,.125,.2,.01]},
      pricing_long_context:{'Claude Haiku 5.5':[.5,2.5,.625,1,.05]}};
 let haikuRow={model:'Claude Haiku 5.5',date:'2026-10-12',in:2,out:3,cc5:4,cc1:5,cr:100001,
     asst:2,lc_in:1,lc_out:2,lc_cc5:3,lc_cc1:4,lc_cr:100000,lc_asst:1};`);
const near=(value,expected)=>assert.ok(Math.abs(value-expected)<1e-10,`${value} != ${expected}`);
near(run(`Object.values(tokenCostParts(haikuRow)).reduce((a,b)=>a+b,0)/1e6`),.00501231);
near(run(`cacheSavings(haikuRow)`),.04500009);
near(run(`cachedRequestRate(haikuRow)`),.03);
run(`RAW.pricing['Legacy']=[1,5,0,0,.1];`);
near(run(`tokenCostParts({model:'Legacy',in:1,out:2,cc:3,cr:4}).cw`),3);
run(`RAW.prices['Legacy']=[1,5,0,0,.1]; RAW.pricing_history={'Legacy':[['2026-01-01',[2,10,0,0,.2]]]};`);
near(run(`tokenCostParts({model:'Legacy',date:'2025-12-31',cc:3}).cw`),6);
near(run(`cachedRequestRate({model:'Legacy',date:'2025-12-31',asst:1})`),.1);
run(`RAW=haikuPreviousRaw;`);
run(`RAW={device:{id:'Mac'},devices:[{id:'Mac',name:'Mac'},{id:'PC',name:'PC'}],
 records:[],sessions:[],hourly:[],tools:[],pricing:{'Claude Opus 5.5 (US)':[4.4,22,5.5,8.8,.22]},
 prices:{'Claude Opus 5.5 (fast)':[8,40,10,16,.4]}};
 S.tools=new Set(['copilot','codex','claude']);`);
const monthWindows=JSON.parse(run(`JSON.stringify(activityMonthWindows(3,new Date(2026,9,11)).map(x=>({from:x.from,to:x.to,label:x.label,current:x.current})))`));
assert.deepEqual(monthWindows,[
  {from:'2026-08-01',to:'2026-08-31',label:'Aug',current:false},
  {from:'2026-09-01',to:'2026-09-30',label:'Sep',current:false},
  {from:'2026-10-01',to:'2026-10-11',label:'Oct',current:true},
]);
assert.equal(run(`priceOf('Claude Opus 5.5 (US)','2026-10-02')[0]`),4.4);
assert.equal(run(`priceOf('Claude Opus 5.5 (fast)')[0]`),8);
run(`RAW.pricing_history={'Claude Opus 5.5 (US)':[['2026-09-01',[5.5,27.5,6.875,11,.55]]]};`);
assert.equal(run(`priceOf('Claude Opus 5.5 (US)','2026-08-01')[0]`),5.5);
run(`RAW.records=[{date:'2026-10-02',source:'copilot',device:'Mac',model:'M',project:'P',ide:'VS Code',in:500,out:50,cost:1,
 exact:{in:100,out:10,asst:1,user:1,req:1,cost:.2}}]; S.exactOnly=true;`);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).recs[0].in`),100);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).recs[0].cost`),.2);
run(`RAW.records.push({date:'2026-10-02',source:'copilot',device:'Mac',model:'M',in:5});`);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).recs.length`),1);
run(`S.exactOnly=false; S.ides=new Set(['Missing']); RAW.hourly=[{date:'2026-10-02',source:'copilot',device:'Mac',hour:10,tokens:110,msgs:1}];`);
assert.equal(run(`!!dimFiltered()`),true);
run(`S.ides.clear(); S.models=new Set(['Secondary']); RAW.sessions=[{source:'claude',project:'P',model:'Primary',
 model_days:{'Primary':{'2026-10-02':[9,900,90,0,0,9,0,0,0,0,9,0,0,0,0]},
 'Secondary':{'2026-10-02':[1,100,10,0,0,1,0,0,0,0,1,0,0,0,0]}},
 days:{'2026-10-02':[10,1000,100,0,0,10,0,0,0,0,10,0,0,0,0]}}];`);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).sessions[0].cost`),1);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).sessions[0].req`),1);
run(`S.models.clear(); RAW.sessions=[{source:'copilot',model:'M',exact_days:{'2026-10-02':[.2,100,10,0,0,1,1,0,0,0,1]},
 exact_model_days:{'M':{'2026-10-02':[.2,100,10,0,0,1,1,0,0,0,1]}},days:{'2026-10-02':[1,500,50,0,0,5,5,0,0,0,5]}}]; S.exactOnly=true;`);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).sessions[0].in`),100);
// Claude Code bills some requests it never logs. Their estimate is in the totals, and "Exact tokens only" leaves it out.
run(`S.exactOnly=false; S.ides.clear(); S.models.clear(); S.projs.clear(); S.metric='tokens'; RAW.records=[
 {date:'2026-10-02',source:'claude',device:'Mac',model:'Opus',project:'P',ide:'CLI',in:900,out:50,cr:20,cc:10,asst:2,user:1,req:2,cost:3,
  exact:{in:100,out:40,cr:20,cc:10,asst:2,user:1,req:2,cost:1}},
 {date:'2026-10-02',source:'claude',device:'Mac',model:'Haiku',project:'P',ide:'CLI',in:70,out:5,cr:0,cc:0,asst:0,user:0,req:0,cost:.5,exact:null},
 {date:'2026-10-02',source:'claude',device:'Mac',model:'Sonnet',project:'P',ide:'CLI',in:8,out:2,cr:0,cc:0,asst:1,user:0,req:1,cost:.1},
 {date:'2026-10-02',source:'codex',device:'Mac',model:'GPT',project:'P',ide:'CLI',in:6,out:4,cr:0,cc:0,asst:1,user:0,req:1,cost:.2,exact:null}];
 RAW.sessions=[]; var oct2={from:'2026-10-02',to:'2026-10-02'};`);
assert.deepEqual(JSON.parse(run(`JSON.stringify(slice(oct2).recs.map(r=>[r.model,r.in,r.cost]))`)),[['Opus',900,3],['Haiku',70,.5],['Sonnet',8,.1],['GPT',6,.2]]);
assert.equal(run(`totals(slice(oct2).recs).unlogged`),885,'the estimated part is 810 of Opus and all 75 of Haiku');
assert.equal(run(`totals(slice(oct2).recs).unloggedCost`),2.5);
assert.match(run(`unloggedNote(totals(slice(oct2).recs))`),/^Includes about 885 tokens estimated for requests Claude Code bills but doesn't log\.$/);
assert.match(run(`unloggedNote(totals(slice(oct2).recs),true)`),/about \$2\.50 estimated/);
run(`S.exactOnly=true;`);
assert.deepEqual(JSON.parse(run(`JSON.stringify(slice(oct2).recs.map(r=>[r.model,r.in,r.cost]))`)),[['Opus',100,1],['Sonnet',8,.1],['GPT',6,.2]],
  'a row that is only an estimate goes; a logged row and another tool stay');
assert.equal(run(`unloggedNote(totals(slice(oct2).recs))`),'');
run(`S.exactOnly=false; var chat={source:'claude',model:'Opus',models:['Opus'],
 days:{'2026-10-02':[3.5,970,55,20,10,2,1]},model_days:{Opus:{'2026-10-02':[3,900,50,20,10,2,1]},Haiku:{'2026-10-02':[.5,70,5,0,0,0,0]}},
 exact_days:{'2026-10-02':[1,100,40,20,10,2,1]},exact_model_days:{Opus:{'2026-10-02':[1,100,40,20,10,2,1]}}};
 RAW.sessions=[chat];`);
assert.equal(run(`slice(oct2).sessions[0].in`),970);
assert.deepEqual(JSON.parse(run(`JSON.stringify(sessionModelsInRange(chat,oct2).models)`)),['Opus'],'a model seen only in the estimate is not named as one the chat used');
assert.deepEqual(JSON.parse(run(`JSON.stringify(sessionUnlogged(chat,oct2))`)),{tok:885,cost:2.5});
assert.equal(run(`sessionUnlogged(chat,{from:'2026-10-03',to:'2026-10-03'})`),null);
assert.equal(run(`sessionUnlogged({...chat,exact_model_days:undefined},oct2)`),null);
run(`S.exactOnly=true;`);
assert.equal(run(`slice(oct2).sessions[0].in`),100);
assert.equal(run(`sessionUnlogged(chat,oct2)`),null,'nothing to point out when the estimate is left out');
run(`S.exactOnly=false; RAW.sessions=[{source:'claude',model:'(user)',model_days:{'(user)':{'2026-10-02':[0,0,0,0,0,0,1]}},days:{'2026-10-02':[0,0,0,0,0,0,1]}}];`);
assert.equal(run(`slice({from:'2026-10-02',to:'2026-10-02'}).sessions[0].user`),1);
run(`S.exactOnly=false; RAW.tools=[];`);
run(`var deviceData={recs:[{device:'Mac',in:100,out:10,asst:2,cost:1},{device:'PC',in:200,out:20,asst:1,cost:4}]}; S.metric='tokens';`);
assert.equal(run(`deviceDistribution(deviceData).reduce((n,x)=>n+x.value,0)`),330);
assert.equal(run(`deviceDistribution(deviceData)[0].id`),'PC');
run(`S.metric='messages';`);assert.equal(run(`deviceDistribution(deviceData)[0].id`),'Mac');
run(`S.metric='cost';`);assert.equal(run(`deviceDistribution(deviceData)[0].value`),4);
run(`S.devs=new Set(['Mac']);`);assert.equal(run(`deviceDistribution(deviceData).length`),1);
assert.equal(run(`deviceDistribution(deviceData)[0].value`),1);
// Sidebar selection uses the existing device filter rather than a separate scope.
run(`S.devs.clear();`);
assert.equal(run(`sidebarDeviceState().value`),'all');
assert.equal(run(`selectSidebarDevice('device:PC')`),true);
assert.equal(run(`deviceDistribution(deviceData).length`),1);
assert.equal(run(`deviceDistribution(deviceData)[0].value`),4);
assert.equal(run(`sidebarDeviceState().name`),'PC');
assert.equal(run(`selectSidebarDevice('device:missing')`),false);
assert.equal(run(`sidebarDeviceState().value`),'device:PC');
assert.equal(run(`selectSidebarDevice('all')`),true);
assert.equal(run(`deviceDistribution(deviceData).length`),2);
run(`RAW.devices.push({id:'Third',name:'Third'});S.devs=new Set(['Mac','PC']);`);
assert.equal(run(`sidebarDeviceState().value`),'selected');
assert.ok(run(`sidebarDeviceState().options`).includes('value="selected" disabled'));
run(`RAW.devices=[{id:'Mac',name:'Mac'}];S.devs.clear();`);
assert.equal(run(`sidebarDeviceState().multiple`),false);
run(`RAW.devices=[{id:'Mac',name:'Mac'},{id:'PC',name:'PC'}];`);
const syncCode=views.slice(views.indexOf('const POLL_KEY='),views.indexOf('let nativeSettingsTimer;'));
for(const search of ['', '?nativeApp=1&nativePollSeconds=300']){
  const fixture=vm.createContext({URLSearchParams,location:{search}, document, console});
  vm.runInContext(syncCode,fixture);
  assert.equal(vm.runInContext('pollMs()',fixture),15000);
  assert.equal(vm.runInContext('acceptRefreshSync({seconds:60,revision:"tick"})',fixture),true);
  assert.equal(vm.runInContext('pollMs()',fixture),60000);
  assert.equal(vm.runInContext('acceptRefreshSync({seconds:60,revision:"tick"})',fixture),false);
  assert.equal(vm.runInContext('acceptRefreshSync({seconds:0,revision:"manual"})',fixture),true);
  assert.equal(vm.runInContext('pollMs()',fixture),0);
  for(const seconds of [true,1,-1,Infinity,'60']){
    assert.throws(()=>vm.runInContext(`acceptRefreshSync({seconds:${JSON.stringify(seconds)},revision:'bad'})`,fixture));
    assert.equal(vm.runInContext('pollMs()',fixture),0);
  }
}
run(`S.tools=new Set(['claude']);S.devs.clear();S.projs.clear();S.ides.clear();S.models.clear();S.provs.clear();S.exactOnly=false;
 var compactSession={source:'claude',model:'M',title:'Fixture',device:'Mac',
   days:{'2026-10-09':[1,100,10,0,0,1,1,0,0,0,1]},model_days:{M:{'2026-10-09':[1,100,10,0,0,1,1,0,0,0,1]}},
   compactions:[{id:'one',date:'2026-10-10',timestamp:'2026-10-10T13:09:08+06:00',trigger:'manual',before:558980,after:16124,duration_ms:93029},
   {id:'two',date:'2026-10-11',timestamp:'2026-10-11T13:09:08+06:00',trigger:'auto',before:100,after:200,duration_ms:null}]};
 RAW.sessions=[compactSession];RAW.records=[];RAW.hourly=[];`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),1);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].compaction_count`),1);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].in`),0);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].user`),0);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].cost`),0);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].span`),3);
assert.equal(run(`sessionWhen(slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0])`),'2026-10-10T13:09:08+06:00');
assert.equal(run(`sessionWhen({in:100,end:'2026-10-09',compactions:compactSession.compactions})`),'2026-10-09');
assert.equal(run(`slice({from:'2026-10-12',to:'2026-10-12'}).sessions.length`),0);
run(`S.models=new Set(['M']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0,'Unknown event model must not satisfy a billed model filter');
assert.equal(run(`slice({from:'2026-10-09',to:'2026-10-09'}).sessions[0].in`),100);
run(`S.models.clear();S.devs=new Set(['PC']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
run(`S.devs.clear();S.tools=new Set(['codex']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
run(`S.tools=new Set(['claude']);`);
assert.equal(run(`clipSession({source:'claude',days:{}},{from:'2026-10-10',to:'2026-10-10'}).compaction_count`),null);
assert.match(run(`compactionDetails({source:'claude'})`),/Not recorded in this ledger entry/);
assert.match(run(`compactionDetails({source:'claude',compactions:[]})`),/Compactions · 0/);
const compactHTML=run(`compactionDetails(clipSession(compactSession,{from:'2026-10-10',to:'2026-10-11'}))`);
assert.match(compactHTML,/1 manual · 1 auto/);
assert.match(compactHTML,/100 → 200/,'A context increase must remain visible');
assert.match(compactHTML,/Before: 558,980; after: 16,124/);
assert.match(compactHTML,/93s/);
assert.match(compactHTML,/tokens and cost are not recorded/);
assert.match(run(`compactionDetails({source:'claude',compactions:[{timestamp:'<script>',trigger:'unexpected',before:null,after:null,duration_ms:null}]})`),/&lt;script&gt;/);
assert.match(run(`compactionDetails({source:'codex'})`),/Not recorded in this ledger entry/);
const timedCodexHTML=run(`compactionDetails({source:'codex',compactions:[{timestamp:'2026-10-12T11:42:38+06:00',trigger:'unknown',before:null,after:null,duration_ms:163391}]})`);
assert.match(timedCodexHTML,/163s/);
assert.match(timedCodexHTML,/do not report a manual\/auto trigger or context sizes/);
assert.match(timedCodexHTML,/uniquely matched completion/);
assert.doesNotMatch(timedCodexHTML,/does not record type, context sizes or duration/);
assert.match(timedCodexHTML,/without a recorded trigger/);
assert.match(timedCodexHTML,/>Trigger</);
assert.match(timedCodexHTML,/>Not recorded</);
assert.doesNotMatch(timedCodexHTML,/Unknown|\bunknown\b|— → —/);
assert.match(run(`compactionDetails({source:'codex',compactions:[{timestamp:'2026-10-12T11:42:38+06:00',trigger:'unknown',before:null,after:null,duration_ms:null}]})`),/missing or cannot be matched uniquely\."\>Unavailable<\/td>/);
assert.match(run(`compactionDetails({source:'codex',compactions:[{timestamp:'2026-10-12T11:42:38+06:00',trigger:'unknown',before:null,after:null,duration_ms:0}]})`),/>0s<\/td>/);
const sdkCompactions=run(`compactionDetails({source:'copilot',copilot_sdk:{},compactions:
  ['threshold','context_limit_retry','memory_pressure','model_switch','manual','unknown'].map(trigger=>({trigger}))})`);
assert.match(sdkCompactions,/3 auto/);
assert.match(sdkCompactions,/1 manual/);
assert.match(sdkCompactions,/1 model switch/);
assert.match(sdkCompactions,/1 without a recorded trigger/);
assert.match(sdkCompactions,/Auto · context threshold/);
assert.match(sdkCompactions,/Auto · context limit/);
assert.match(sdkCompactions,/Auto · memory pressure/);
assert.match(sdkCompactions,/>Model switch<\/td>/);
assert.equal(run(`compactionDetails({source:'copilot'})`),'');
run(`S.tools=new Set(['codex']);var codexCompactSession={...compactSession,source:'codex',compactions:[
  {id:'response:fixture',date:'2026-10-10',timestamp:'2026-10-10T13:09:08+06:00',trigger:'unknown',before:null,after:null,duration_ms:null}]};
 RAW.sessions=[codexCompactSession];`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].compaction_count`),1);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0].cost`),0);
const codexHTML=run(`compactionDetails(slice({from:'2026-10-10',to:'2026-10-10'}).sessions[0])`);
assert.match(codexHTML,/1 without a recorded trigger/);
assert.match(codexHTML,/Not recorded/);
assert.match(codexHTML,/already included in session totals/);
assert.doesNotMatch(codexHTML,/tokens and cost are not recorded/);
assert.doesNotMatch(codexHTML,/— → —/);
run(`S.models=new Set(['M']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
assert.equal(run(`slice({from:'2026-10-09',to:'2026-10-09'}).sessions[0].in`),100);
run(`S.models.clear();S.tools=new Set(['claude']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
run(`S.tools=new Set(['codex']);S.devs=new Set(['PC']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
run(`S.devs.clear();S.projs=new Set(['Missing']);`);
assert.equal(run(`slice({from:'2026-10-10',to:'2026-10-10'}).sessions.length`),0);
run(`S.projs.clear();S.tools=new Set(['claude']);`);
console.log('Frontend regression checks passed: pricing, precision, scope, model contributions, device distribution, shared refresh and compaction metadata.');
(async()=>{
  const accountNode={innerHTML:''}, accountCard={hidden:true}; let accountCalls=[], resolveAccountOld;
  const fixtureDay=run('dkey(new Date())');
  const accountFixture=vm.createContext({Date,Number,Set,console,
    dkey:date=>`${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`,
    RAW:{device:{id:'local'},sessions:[{source:'codex',days:{[fixtureDay]:[1]}}]},S:{devs:new Set()},
    esc:value=>String(value??'').replaceAll('<','&lt;'),toolLabel:value=>value,
    document:{getElementById:id=>id==='accountLimitsCard'?accountCard:accountNode},askConfirm:async()=>false,
    fetch:async(url,options)=>{accountCalls.push({url,options});return {ok:true,json:async()=>({entries:[]})}}});
  vm.runInContext(views.slice(views.indexOf('let ACCOUNTS='),views.indexOf('function viewOverview(')),accountFixture);
  await vm.runInContext('loadAccounts()',accountFixture);
  await vm.runInContext('refreshAccount("codex")',accountFixture);
  assert.equal(accountCalls.length,1,'Declined consent ran a live lookup');
  assert.equal(accountCalls[0].options,undefined,'Local read unexpectedly posted a live lookup');
  accountFixture.askConfirm=async()=>true;
  accountFixture.fetch=async(url,options)=>{
    accountCalls.push({url,options});
    if(!options) return await new Promise(resolve=>{resolveAccountOld=resolve});
    return {ok:true,json:async()=>({entries:[{source:'codex',profile:'new-account',snapshots:[],identity:{auth:'apiKey'}}]})};
  };
  const oldAccountLoad=vm.runInContext('loadAccounts()',accountFixture);
  await vm.runInContext('refreshAccount("codex")',accountFixture);
  resolveAccountOld({ok:true,json:async()=>({entries:[{source:'codex',profile:'old-account',snapshots:[]}]})});
  await oldAccountLoad;
  assert.equal(vm.runInContext('ACCOUNTS.entries[0].profile',accountFixture),'new-account','Late GET undid a newer account lookup');
  assert.equal(JSON.parse(accountCalls.at(-1).options.body).confirmed,true);
  assert.equal(accountCalls.at(-1).options.headers['Content-Type'],'application/json');
  accountFixture.fetch=async()=>({ok:false});
  await vm.runInContext('loadAccounts()',accountFixture);
  assert.equal(vm.runInContext('ACCOUNTS.entries[0].profile',accountFixture),'new-account','Failed read dropped last successful account');
  assert.match(accountNode.innerHTML,/stale/i);
  // A failed opt-in lookup may have discarded a switched account on the server.
  // Re-read only local observations instead of indefinitely displaying its identity.
  accountCalls=[];
  accountFixture.fetch=async(url,options)=>{
    accountCalls.push({url,options});
    return options?{ok:false,json:async()=>({error:'Account changed during lookup'})}
      :{ok:true,json:async()=>({entries:[{source:'codex',profile:'current-profile',identity:null,snapshots:[]}]})};
  };
  await vm.runInContext('refreshAccount("codex")',accountFixture);
  assert.equal(accountCalls.length,2,'Failed lookup did not reconcile local account state');
  assert.equal(accountCalls[1].options,undefined,'Failure triggered another provider lookup');
  assert.doesNotMatch(accountNode.innerHTML,/new-account/,'Switched account remained visible after failure');
  assert.match(accountNode.innerHTML,/Account changed during lookup/);
  accountFixture.fetch=async(url,options)=>options
    ?{ok:false,json:async()=>({error:'Provider unavailable'})}
    :{ok:true,json:async()=>({entries:[{source:'codex',profile:'same-account',identity:{auth:'chatgpt',email:'verified@example.invalid'},snapshots:[]}]})};
  await vm.runInContext('refreshAccount("codex")',accountFixture);
  assert.match(accountNode.innerHTML,/verified@example.invalid/,'Verified same-account failure discarded local state');
  assert.match(accountNode.innerHTML,/stale/i);
  accountFixture.fetch=async()=>{throw new Error('Dashboard unreachable')};
  await vm.runInContext('refreshAccount("codex")',accountFixture);
  assert.doesNotMatch(accountNode.innerHTML,/verified@example.invalid/,'Unverified identity remained visible after failed reconciliation');
  assert.equal(vm.runInContext('accountBusy',accountFixture),false,'Failure left refresh disabled');
  assert.match(accountNode.innerHTML,/data-account-refresh="codex"/,'Failed reconciliation removed the retry control');
  vm.runInContext('S.devs.add("remote");renderAccountLimits()',accountFixture);
  assert.equal(accountCard.hidden,true);assert.equal(accountNode.innerHTML,'');
  vm.runInContext('S.devs.clear();RAW.sessions=[];renderAccountLimits()',accountFixture);
  assert.equal(accountCard.hidden,true,'No sessions today must hide the entire card');
  vm.runInContext(`RAW.sessions=[{source:'claude',days:{[dkey(new Date())]:[1]}}];renderAccountLimits()`,accountFixture);
  assert.equal(accountCard.hidden,false);
  assert.match(accountNode.innerHTML,/data-account-refresh="claude"/);
  assert.doesNotMatch(accountNode.innerHTML,/data-account-refresh="codex"/,'Unused tools must not have refresh controls');
  // Connect: the dialog shows the file and the exact change; declining changes nothing.
  let dialog=null, posted=[];
  const plan={state:'off',error:null,settings_path:'/home/<b>me</b>/.claude/settings.json',signature:'abc',folder_exists:true,
    previous_command:'~/.claude/<i>line</i>.sh',command:"'/py' '/AgentTelemetryNative/claude-statusline.py'"};
  accountFixture.askConfirm=async options=>{dialog=options;return false};
  accountFixture.fetch=async(url,options)=>{
    if(url==='/api/claude-statusline'&&!options) return {ok:true,json:async()=>plan};
    if(options) posted.push({url,body:JSON.parse(options.body)});
    return {ok:true,json:async()=>url==='/api/accounts'?{entries:[],claude_statusline:{state:'connected'}}:{state:'connected'}};
  };
  await vm.runInContext('changeStatusLine("connect")',accountFixture);
  assert.equal(posted.length,0,'Declining must not change Claude settings');
  assert.equal(dialog.title,"Connect Claude's status line");
  assert.match(dialog.body,/\/home\/&lt;b>me&lt;\/b>\/\.claude\/settings\.json/);
  assert.match(dialog.body,/keeps showing[\s\S]*~\/\.claude\/&lt;i>line&lt;\/i>\.sh/);
  assert.match(dialog.body,/VS Code chat panel may not run status lines/);
  assert.match(dialog.body,/The exact change[\s\S]*claude-statusline\.py/);
  accountFixture.askConfirm=async options=>{dialog=options;return true};
  await vm.runInContext('changeStatusLine("connect")',accountFixture);
  assert.deepEqual(posted,[{url:'/api/claude-statusline',body:{action:'connect',signature:'abc',confirmed:true}}]);
  assert.match(accountNode.innerHTML,/Status line connected\. Limits appear after/);
  assert.doesNotMatch(accountNode.innerHTML,/statusline-note/,'Connecting says it once, in the card');
  assert.equal(vm.runInContext('accountBusy',accountFixture),false);
  await vm.runInContext('changeStatusLine("disconnect")',accountFixture);
  assert.equal(dialog.title,"Disconnect Claude's status line");
  assert.match(dialog.body,/Your previous status line comes back[\s\S]*~\/\.claude\/&lt;i>line/);
  assert.match(accountNode.innerHTML,/statusline-note[^>]*>Disconnected\. Claude's settings are back as they were/);
  assert.equal(posted[1].body.action,'disconnect');
  // A refusal shows inline and leaves the controls usable.
  accountFixture.fetch=async(url,options)=>options?{ok:false,json:async()=>({error:"Claude's settings changed since you opened this."})}
    :{ok:true,json:async()=>url==='/api/accounts'?{entries:[],claude_statusline:{state:'off'}}:plan};
  await vm.runInContext('changeStatusLine("connect")',accountFixture);
  assert.match(accountNode.innerHTML,/warnbar statusline-note[^>]*>Claude's settings changed since you opened this/);
  assert.match(accountNode.innerHTML,/data-statusline="connect"(?![^>]*disabled)/);
  // No plan (another machine, or no Python path): no dialog at all.
  dialog=null;
  accountFixture.fetch=async url=>url==='/api/claude-statusline'?{ok:false,json:async()=>({error:"Claude's status line can be changed only on this machine"})}
    :{ok:true,json:async()=>({entries:[]})};
  await vm.runInContext('changeStatusLine("connect")',accountFixture);
  assert.equal(dialog,null);
  assert.match(accountNode.innerHTML,/only on this machine/);
  await vm.runInContext('changeStatusLine("install")',accountFixture);
  vm.runInContext('statusLineNote=null;ACCOUNTS=null',accountFixture);
  console.log('Account quota consent, privacy, stale values and superseded requests passed.');
  // A completed check must leave a way to check again without reloading.
  const versionNode={innerHTML:''}, updateRequests=[];
  let updateResult={behind:0,changes:[]};
  const updating=vm.createContext({RAW:{version:{git:true,commit:'fixture'}},esc:value=>String(value),
    document:{getElementById:()=>versionNode,addEventListener(){}},
    fetch:async(url,options)=>{updateRequests.push({url,options});return {ok:true,json:async()=>updateResult}}});
  vm.runInContext(views.slice(views.indexOf('let UPD ='),views.indexOf('/* ---------------- STORAGE')),updating);
  await vm.runInContext("updateAction('check')",updating);
  assert.match(versionNode.innerHTML,/Up to date/);
  assert.match(versionNode.innerHTML,/data-upd="check">Check for updates/);
  await vm.runInContext("updateAction('check')",updating);
  assert.equal(updateRequests.length,2,'Second update check did not issue a new request');
  for(const request of updateRequests){
    assert.equal(request.url,'/api/update');
    assert.equal(request.options.headers['Content-Type'],'application/json');
    assert.equal(JSON.parse(request.options.body).action,'check');
  }
  updateResult={behind:1,changes:['fixture update']};
  await vm.runInContext("updateAction('check')",updating);
  assert.match(versionNode.innerHTML,/data-upd="apply"/);
  assert.doesNotMatch(versionNode.innerHTML,/Up to date/);
  vm.runInContext("UPD={busy:'Checking…'};renderVersion()",updating);
  assert.doesNotMatch(versionNode.innerHTML,/data-upd=/,'Busy check allows duplicate clicks');
  vm.runInContext("UPD={error:'Offline'};renderVersion()",updating);
  assert.match(versionNode.innerHTML,/data-upd="check">Retry/);
  vm.runInContext("RAW.version.git=false;renderVersion()",updating);
  assert.doesNotMatch(versionNode.innerHTML,/data-upd=/,'Packaged build offers unsupported git update');
  console.log('Update checks remain repeatable after an up-to-date result.');
  // One-click updates for a packaged copy: Update appears only when this copy and its open app can install the
  // offer; it shows progress, reloads on the new version and keeps the release page on failure.
  {
    const node={innerHTML:''}, calls=[];
    const escape=value=>String(value).replace(/[&<>"']/g,ch=>`&#${ch.charCodeAt(0)};`);
    let answers=[];
    const offer={download_only:true,release_notes:{update_available:true,latest:{tag:'v2.3.9-<b>beta</b>.1',url:'https://github.com/uttamdeb/agent-telemetry/releases/tag/v2.3.9-beta.1'}},
      install:{supported:true,app:true,state:'idle'}};
    let reloaded=0;
    const ctx=vm.createContext({RAW:{version:{git:false,describe:'v2.3.8-beta.1'}},esc:escape,location:{reload(){reloaded++}},
      setTimeout:fn=>fn(),
      releaseNotesDownloadAction:result=>result&&result.download_only&&result.release_notes&&result.release_notes.update_available?'<a class="link" href="https://github.com/x">Download</a>':'',
      document:{getElementById:()=>node,addEventListener(){}},
      fetch:async(url,options)=>{calls.push([url,options&&options.method||'GET',options&&options.body]);
        const next=answers.shift(); if(next instanceof Error) throw next; return {ok:next.ok!==false,json:async()=>next.body}}});
    vm.runInContext(views.slice(views.indexOf('let UPD ='),views.indexOf('/* ---------------- STORAGE')),ctx);
    vm.runInContext('UPD=null',ctx);
    ctx.UPD_FIXTURE=offer;
    vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
    assert.match(node.innerHTML,/data-upd="install"[^>]*>Update to v2\.3\.9-&#60;b&#62;beta&#60;\/b&#62;\.1</,'Update was not offered, or its tag was not escaped');
    for(const install of [{supported:false,app:true},{supported:true,app:false},undefined]){
      ctx.UPD_FIXTURE=Object.assign({},offer,{install});
      vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
      assert.doesNotMatch(node.innerHTML,/data-upd="install"/,'Update was offered without a copy and app that can install it');
      assert.match(node.innerHTML,/Download/,'The release page link went missing');
    }
    ctx.UPD_FIXTURE=Object.assign({},offer,{release_notes:{update_available:false,latest:{tag:'v2.3.8-beta.1'}}});
    vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
    assert.doesNotMatch(node.innerHTML,/data-upd="install"/,'Update was offered with nothing newer');
    assert.match(node.innerHTML,/Up to date/,'A check that worked and found nothing newer is up to date');
    // GitHub refused the check (rate limited, offline) and nothing newer was found: say why, never "Up to date".
    ctx.UPD_FIXTURE=Object.assign({},offer,{release_notes:{status:'unavailable',update_available:false,latest:{tag:'v2.3.0'},
      error:'GitHub update information is temporarily rate limited. Try again later.'}});
    vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
    assert.doesNotMatch(node.innerHTML,/Up to date/,'A refused check said Up to date');
    assert.match(node.innerHTML,/class="ver-err"[^>]*>GitHub update information is temporarily rate limited\. Try again later\.</);
    assert.match(node.innerHTML,/data-upd="check">Retry</,'A refused check offered no retry');
    ctx.UPD_FIXTURE=Object.assign({},offer,{release_notes:{status:'unavailable',update_available:false}});
    vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
    assert.match(node.innerHTML,/Couldn&#39;t reach GitHub to check for updates/);
    assert.doesNotMatch(node.innerHTML,/Up to date/);
    // The beta listing failed but the stable answer came back: still not known to be up to date.
    ctx.UPD_FIXTURE=Object.assign({},offer,{release_notes:{status:'available',update_available:false,error:'GitHub release information could not be checked.'}});
    vm.runInContext('UPD=UPD_FIXTURE;renderVersion()',ctx);
    assert.doesNotMatch(node.innerHTML,/Up to date/);
    // Download, hand over, the app closes (fetch fails), then the new version answers: the page reloads.
    // The offered tag carries the <b> fixture escaping; the server's install.version is the clean tag the page compares.
    answers=[{body:{install:{state:'downloading',version:'v2.3.9-beta.1',progress:0.25}}},
      {body:{install:{state:'installing',version:'v2.3.9-beta.1'}}},
      {body:{version:{describe:'v2.3.8-beta.1'}}}, {body:{install:{state:'installing',version:'v2.3.9-beta.1'}}},
      new Error('closing'), {body:{version:{describe:'v2.3.9-beta.1'}}}];
    ctx.UPD_FIXTURE=Object.assign({},offer,{release_notes:{update_available:true,latest:{tag:'v2.3.9-beta.1',url:'https://github.com/x'}}});
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.deepEqual(calls[0],['/api/update','POST',JSON.stringify({action:'install'})]);
    assert.deepEqual(calls.slice(1).map(call=>call[0]),['/api/update','/api/data','/api/update','/api/data','/api/data']);
    assert.equal(reloaded,1,'The page did not reload on the new version');
    // A failure shows its reason and keeps the release page.
    calls.length=0; answers=[{body:{install:{state:'downloading',version:'v2.3.9-beta.1',progress:0}}},
      {body:{install:{state:'failed',version:'v2.3.9-beta.1',error:'The download didn\'t match its checksum, so it wasn\'t kept. Try again.'}}}];
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.match(node.innerHTML,/class="ver-err"[^>]*>The download didn&#39;t match its checksum/);
    assert.match(node.innerHTML,/Download/,'A failed update lost the release page');
    assert.match(node.innerHTML,/data-upd="install">Try again</,'A failed update offered no retry');
    // The app reopened on the old version: say so instead of waiting.
    answers=[{body:{install:{state:'installing',version:'v2.3.9-beta.1'}}}, {body:{version:{describe:'v2.3.8-beta.1'}}},
      {body:{install:{state:'idle'}}}];
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.match(node.innerHTML,/didn&#39;t install, so this copy is still v2\.3\.8-beta\.1/);
    // Reload only for the offered version: an unrelated version change must not reload.
    assert.equal(reloaded,1,'Reloaded for a version that was not offered');
    answers=[{body:{install:{state:'installing',version:'v2.3.9-beta.1'}}}, {body:{version:{describe:'v9.9.9'}}},
      {body:{install:{state:'failed',version:'v2.3.9-beta.1',error:'The app closed before it could install.'}}}];
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.equal(reloaded,1,'Reloaded for an unrelated version instead of showing the failure');
    assert.match(node.innerHTML,/The app closed before it could install\./);
    // The Windows app reports its bare version ("2.3.9-beta.1"), the Mac app its tag: both are the offered version.
    answers=[{body:{install:{state:'installing',version:'v2.3.9-beta.1'}}}, {body:{version:{describe:'2.3.9-beta.1'}}}];
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.equal(reloaded,2,'The Windows spelling of the offered version did not reload');
    assert.equal(vm.runInContext("canonicalVersion('v2.3.9-beta.1-4-gabcdef1-dirty')",ctx),'2.3.9-beta.1');
    assert.equal(vm.runInContext("isOfferedVersion('2.3.9','v2.3.9-beta.1')",ctx),false);
    assert.equal(vm.runInContext("isOfferedVersion('unknown','unknown')",ctx),false);
    answers=[{ok:false,body:{error:'Check for updates first.'}}];
    vm.runInContext('UPD=UPD_FIXTURE',ctx);
    await vm.runInContext("updateAction('install')",ctx);
    assert.match(node.innerHTML,/Check for updates first\./);
    console.log('One-click updates: offered only when installable, progress, reload on the new version, failures keep the release page.');
  }
  // Settings › Updates: the switch shows the channel, saves a pick through the loopback
  // release-notes endpoint, and drops what the footer offered for the other channel.
  {
    const nodes={chanBox:{innerHTML:''},version:{innerHTML:''}}, clicks=[], posts=[];
    const segButtons=[{disabled:false},{disabled:false}];
    nodes.chanSeg={dataset:{},querySelectorAll:()=>segButtons};
    let status={channel:'beta',channel_choice:null,running_version:'2.3.7-beta.1',stable_version:'2.3.0',ahead_of_stable:true};
    let saved={ok:true,value:{channel:'stable',channel_choice:'stable',running_version:'2.3.7-<b>beta</b>',stable_version:'2.3.0',ahead_of_stable:true}};
    const escape=value=>String(value).replace(/[&<>"']/g,ch=>`&#${ch.charCodeAt(0)};`);
    const channeling=vm.createContext({RAW:{version:{git:false,describe:'v2.3.7-beta.1'}},esc:escape,
      document:{getElementById:id=>nodes[id]||null,addEventListener(type,fn){if(type==='click')clicks.push(fn)}},
      fetch:async(url,options)=>{
        if(options&&options.method==='POST'){posts.push({url,body:JSON.parse(options.body),headers:options.headers});return {ok:saved.ok,json:async()=>saved.value}}
        return {ok:true,json:async()=>status};
      }});
    vm.runInContext(views.slice(views.indexOf('let UPD ='),views.indexOf('/* ---------------- STORAGE')),channeling);
    await vm.runInContext('loadUpdateChannel()',channeling);
    assert.match(nodes.chanBox.innerHTML,/data-chan="beta" aria-pressed="true" class="on"/,'The build\'s channel was not shown as selected');
    assert.match(nodes.chanBox.innerHTML,/Beta, because this copy is a beta release/);
    assert.doesNotMatch(nodes.chanBox.innerHTML,/never offered/,'The stable-only note showed on the beta channel');
    vm.runInContext("UPD={download_only:true,release_notes:{update_available:true}}",channeling);
    const click=chan=>({target:{closest:selector=>selector==='[data-chan]'?{dataset:{chan}}:null},preventDefault(){}});
    for(const fn of clicks) await fn(click('stable'));
    assert.deepEqual(posts.map(post=>[post.url,post.body]),[['/api/release-notes',{action:'channel',channel:'stable'}]]);
    assert.equal(posts[0].headers['Content-Type'],'application/json');
    assert.equal(vm.runInContext('UPD',channeling),null,'The other channel\'s offer stayed in the footer');
    assert.match(nodes.version.innerHTML,/data-upd="check">Check for updates/);
    assert.match(nodes.chanBox.innerHTML,/data-chan="stable" aria-pressed="true" class="on"/);
    assert.match(nodes.chanBox.innerHTML,/Stable saved\. <button class="link" data-upd="check">Check for updates<\/button>/);
    assert.match(nodes.chanBox.innerHTML,/An older version is never offered/);
    assert.match(nodes.chanBox.innerHTML,/2\.3\.7-&#60;b&#62;beta&#60;\/b&#62;/,'A version from the server was not escaped');
    assert.doesNotMatch(nodes.chanBox.innerHTML,/Stable until you pick Beta/,'A saved pick still read as the default');
    saved={ok:false,value:{error:'Choose the stable or the beta channel.'}};
    nodes.chanSeg.dataset={};
    for(const fn of clicks) await fn(click('beta'));
    assert.match(nodes.chanBox.innerHTML,/class="stg-msg err" id="chanMsg">Choose the stable or the beta channel\./);
    assert.match(nodes.chanBox.innerHTML,/data-chan="stable" aria-pressed="true"/,'A refused pick changed the switch');
    status={channel:'beta',channel_choice:'beta',channel_note:'This is <b>Pro</b> Beta. Its Stable is a separate app.'};
    await vm.runInContext('loadUpdateChannel()',channeling);
    assert.equal(nodes.chanBox.innerHTML,'<div class="stg-note">This is &#60;b&#62;Pro&#60;/b&#62; Beta. Its Stable is a separate app.</div>',
      'A product with its own channels was offered the switch, or its note was not escaped');
    nodes.chanBox.innerHTML=''; posts.length=0;
    vm.runInContext("RAW.version={git:true,branch:'beta',commit:'abc'}",channeling);
    await vm.runInContext('loadUpdateChannel()',channeling);
    assert.match(nodes.chanBox.innerHTML,/follows its\s+branch \(<code>beta<\/code>\)/);
    assert.doesNotMatch(nodes.chanBox.innerHTML,/data-chan=/,'A git checkout was offered a channel it does not use');
    console.log('The update channel switch saves, escapes and resets the footer.');
  }
  let tick={seconds:15,revision:'first'}, loads=0, requested;
  const clock=vm.createContext({URLSearchParams,location:{search:''},document,console,S:{live:true},
    load:async()=>{loads++;return true},fetch:async(url,options)=>{requested=options; if(options){tick={seconds:JSON.parse(options.body).seconds,revision:'native-setting'};}return {ok:true,json:async()=>tick}}});
  vm.runInContext(syncCode,clock);
  await vm.runInContext('pollRefreshSync()',clock);
  await vm.runInContext('pollRefreshSync()',clock);
  assert.equal(loads,1,'Unchanged sync tick refetched the entire payload');
  tick={seconds:0,revision:'manual'};
  await vm.runInContext('pollRefreshSync()',clock);
  await vm.runInContext('pollRefreshSync()',clock);
  assert.equal(loads,2,'Manual mode updated without a new shared tick');
  tick={seconds:0,revision:'tray-refreshed'};
  await vm.runInContext('pollRefreshSync()',clock);
  assert.equal(loads,3,'Native manual refresh did not update the browser');
  await vm.runInContext('setPollMs(60000)',clock);
  assert.equal(JSON.parse(requested.body).seconds,60);
  assert.equal(vm.runInContext('pollMs()',clock),60000);
  vm.runInContext('S.live=false',clock); tick={seconds:15,revision:'paused'};
  await vm.runInContext('pollRefreshSync()',clock);
  assert.equal(loads,4,'Paused dashboard updated its figures');
  vm.runInContext('S.live=true',clock);
  let failed=true;
  clock.load=async()=>{loads++;if(failed){failed=false;return false;}return true};
  await vm.runInContext('pollRefreshSync()',clock);
  await vm.runInContext('pollRefreshSync()',clock);
  await vm.runInContext('pollRefreshSync()',clock);
  assert.equal(loads,6,'Failed payload did not retry on the same shared tick');
  console.log('Browser follows shared ticks, tray refreshes, Manual and Pause; setting writes use the guarded API.');
  // Execute the actual load function with delayed HTTP responses. A failed
  // payload remains retryable; an older response must not replace newer data.
  let resolveOld, pending=0, rendered=0;
  const payload=token=>({records:[{date:'2026-10-10',in:token}],meta:{last_refresh:1,files:1},device:{},pricing_note:''});
  const loadNodes={statusText:{},livedot:{classList:{add(){}}},coverage:{},devName:{},devOs:{},device:{},pricingNote:{}};
  const loading=vm.createContext({console,Date,Set,S:{live:true,devs:new Set()},RAW:null,
    document:{getElementById:id=>loadNodes[id],documentElement:{dataset:{}}},
    fetch:async()=>{pending++;if(pending===1)return await new Promise(resolve=>{resolveOld=resolve});return {ok:true,json:async()=>payload(200)}},
    devices:()=>[],renderVersion(){},loadAccounts(){},fmtNum:value=>value,esc:run('esc'),renderAll(){rendered++}});
  vm.runInContext(views.slice(views.indexOf('let loadSequence='),views.indexOf('async function loadStorage()')),loading);
  const oldLoad=vm.runInContext('load()',loading);
  await vm.runInContext('load()',loading);
  resolveOld({ok:true,json:async()=>payload(100)});
  await oldLoad;
  assert.equal(vm.runInContext('RAW.records[0].in',loading),200);
  assert.equal(rendered,1,'Superseded payload rendered after a newer one');
  loading.fetch=async()=>({ok:true,json:async()=>({...payload(300),
    records:[{date:'2025-07-07'},{date:'2026-10-18'}],
    cache_error:'Cannot read <ledger> & backup',openclaw_undecoded:2,codex_compressed_unread:3,
    meta:{last_refresh:1,files:731,parse_errors:3,backup_error:true}})});
  assert.equal(await vm.runInContext('load()',loading),true);
  assert.doesNotMatch(loadNodes.coverage.innerHTML,/731 logs|2025-07-07|2026-10-18|coverage-dates/,
    'The sidebar no longer shows the log count or the date span');
  assert.match(loadNodes.coverage.innerHTML,/class="coverage-detail">Cannot read &lt;ledger&gt; &amp; backup<\/span>/);
  assert.doesNotMatch(loadNodes.coverage.innerHTML,/<ledger>/,'Coverage errors must remain text when rendered as HTML');
  assert.match(loadNodes.coverage.innerHTML,/>2 OpenClaw events unread — install zstd<\/span>/);
  assert.match(loadNodes.coverage.innerHTML,/>3 compressed Codex logs unread — install zstd or use Python 3\.14\+<\/span>/,
    'Compressed Codex logs this install cannot read are reported with their fix');
  assert.match(loadNodes.coverage.innerHTML,/>3 log errors — see Settings<\/span>/);
  assert.match(loadNodes.coverage.innerHTML,/>backup failed — see Settings<\/span>/);
  loading.fetch=async()=>({ok:true,json:async()=>({...payload(200),codex_compressed_unread:1})});
  assert.equal(await vm.runInContext('load()',loading),true);
  assert.match(loadNodes.coverage.innerHTML,/>1 compressed Codex log unread — install zstd or use Python 3\.14\+<\/span>/,
    'A single unread log is not pluralised');
  loading.fetch=async()=>({ok:true,json:async()=>({...payload(200),codex_compressed_unread:0,openclaw_undecoded:0})});
  assert.equal(await vm.runInContext('load()',loading),true);
  assert.equal(loadNodes.coverage.innerHTML,'','A resolved unread count leaves no note');
  loading.fetch=async()=>({ok:true,json:async()=>({...payload(200),records:[{date:'<img src=x onerror=alert(1)>',in:200}]})});
  assert.equal(await vm.runInContext('load()',loading),true);
  assert.doesNotMatch(loadNodes.coverage.innerHTML,/img/,'Record dates from a payload never reach the coverage note');
  assert.equal(loadNodes.coverage.innerHTML,'','Resolved coverage errors must disappear on refresh, leaving the note empty');
  loading.console={error(){}};
  loading.fetch=async()=>({ok:false});
  assert.equal(await vm.runInContext('load()',loading),false);
  assert.equal(vm.runInContext('RAW.records[0].in',loading),200);
  console.log('Actual dashboard load discards superseded results and retains data on HTTP failure.');
  let state={supported:true,installed:true,running:false,requested:false,label:'Menu bar app',error:null};
  const nodes={nativeAppToggle:{dataset:{}},nativeAppMsg:{}};
  const box={dataset:{},isConnected:true,set innerHTML(value){this.html=value;nodes.nativeAppToggle={dataset:{}};nodes.nativeAppMsg={};}};
  const fixture=vm.createContext({esc:value=>String(value),
    document:{getElementById:id=>id==='nativeAppBox'?box:nodes[id]},
    fetch:async()=>({ok:true,json:async()=>state})});
  vm.runInContext(views.slice(views.indexOf('async function loadNativeSettings()'),views.indexOf('function renderSettings(')),fixture);
  await vm.runInContext('loadNativeSettings()',fixture);
  const toggle=nodes.nativeAppToggle;
  await vm.runInContext('loadNativeSettings()',fixture);
  assert.strictEqual(nodes.nativeAppToggle,toggle,'Idle status polling replaced the focused native toggle');
  state={...state,running:true,requested:true};
  await vm.runInContext('loadNativeSettings()',fixture);
  assert.notStrictEqual(nodes.nativeAppToggle,toggle,'Changed status was not rendered');
  assert.match(box.html,/role="switch"/);
  assert.match(box.html,/>Running<\/span>/);
  const check=async(next,expected)=>{
    state={...state,...next};
    await vm.runInContext('loadNativeSettings()',fixture);
    assert.ok(box.html.includes(expected),box.html);
  };
  await check({running:false},'Starting…');
  await check({error:'No response'},'Failed to start');
  await check({requested:false,running:true,error:null},'Closing…');
  await check({installed:false,running:false},'Not installed');
  assert.match(box.html,/disabled/);
  await check({supported:false},'macOS and Windows');
  assert.doesNotMatch(box.html,/nativeAppToggle/);
  console.log('Native Settings preserves idle focus and distinguishes heartbeat and request states.');
})().catch(error=>{console.error(error);process.exitCode=1;});

(async()=>{
  // Exercise the same two-step form for a private Claude-child display name.
  // No request contains a transcript path, and native rename copy stays distinct.
  const nodes=new Map(),requests=[],confirmations=[];
  const node=id=>{
    if(id==='drawerBody') return null;
    if(!nodes.has(id)) nodes.set(id,{textContent:'',value:'',disabled:false,open:false,
      focus(){},select(){},showModal(){this.open=true},close(){this.open=false},querySelectorAll:()=>[]});
    return nodes.get(id);
  };
  const sid='parent-fixture/subagents/workflows/wf_fixture/agent-child-fixture';
  const state={device:{id:'fixture'},sessions:[{source:'claude',device:'fixture',id:'agent-ch',rename_id:sid,
    title:'Source child title',rename_scope:'display',rename_available:true}]};
  let confirm=false,display=true;
  const renaming=vm.createContext({RAW:state,esc:run('esc'),SRC:{claude:{label:'Claude Code'}},
    document:{getElementById:node,querySelectorAll:()=>[]},renderAll(){},
    askConfirm:async value=>{confirmations.push(value);return confirm},
    fetch:async(url,options)=>{
      const body=JSON.parse(options.body);requests.push({url,body});
      return {ok:true,json:async()=>body.action==='preview'
        ?{ticket:'fixture-ticket',name:body.name,current_name:'Source child title',scope:display?'display':undefined,target:sid}
        :{title:'Alias <safe>',name:'Alias <safe>',scope:display?'display':undefined,display_alias:true,original_title:'Source child title'}};
    }});
  vm.runInContext(views.slice(views.indexOf('function sessionIdentity('),views.indexOf('function sdkUsageNote(')),renaming);
  vm.runInContext(views.slice(views.indexOf('function renameButton('),views.indexOf('let SESS_CACHE=')),renaming);
  vm.runInContext('openSessionRename(sessionIdentity(RAW.sessions[0]))',renaming);
  assert.equal(node('sessionNameHeading').textContent,'Name in AgentTelemetry');
  assert.match(node('sessionNameHelp').textContent,/only in AgentTelemetry/);
  assert.match(node('sessionNameHelp').textContent,/parent session stay unchanged/);
  const button=vm.runInContext('renameButton(RAW.sessions[0],true)',renaming);
  assert.match(button,/>Name in AgentTelemetry</);
  assert.doesNotMatch(button,/disabled/,'Recognized Claude children offer the local display-name action');
  await vm.runInContext('saveSessionName("Alias <safe>")',renaming);
  assert.equal(requests.length,1,'Cancelling the preview must not save an alias');
  assert.equal(state.sessions[0].title,'Source child title');
  assert.equal(node('sessionNameDialog').open,true);
  assert.equal(confirmations[0].title,'Name in AgentTelemetry?');
  assert.equal(confirmations[0].ok,'Save display name');
  assert.match(confirmations[0].body,/Claude’s transcript, native subagent name, and parent session stay unchanged/);
  assert.match(confirmations[0].body,/Alias &lt;safe&gt;/);
  assert.doesNotMatch(confirmations[0].body,/Close this session|backup of the previous/);
  confirm=true;
  await vm.runInContext('saveSessionName("Alias <safe>")',renaming);
  assert.equal(requests.length,3);
  assert.deepEqual(requests[2],{url:'/api/session-name',body:{device:'fixture',source:'claude',id:sid,
    action:'rename',ticket:'fixture-ticket',confirmed:true}});
  assert.equal(state.sessions[0].title,'Alias <safe>');
  assert.equal(state.sessions[0].original_title,'Source child title');
  assert.equal(state.sessions[0].display_alias,true);
  assert.equal(node('sessionNameDialog').open,false);
  display=false;delete state.sessions[0].rename_scope;
  vm.runInContext('openSessionRename(sessionIdentity(RAW.sessions[0]))',renaming);
  assert.equal(node('sessionNameHeading').textContent,'Rename session');
  assert.match(node('sessionNameHelp').textContent,/original tool/);
  await vm.runInContext('saveSessionName("Native fixture")',renaming);
  const native=confirmations[confirmations.length-1];
  assert.equal(native.title,'Rename in Claude Code?');
  assert.equal(native.ok,'Rename in tool');
  assert.match(native.body,/original coding tool/);
  assert.match(native.body,/Close this session/);
  console.log('Claude-child display-name form keeps private scope, escaping, cancellation and full-ID confirmation distinct from native renames.');
})().catch(error=>{console.error(error);process.exitCode=1;});
{
  // Model labels are display metadata; synthetic vectors still drive accounting.
  const scoped=vm.createContext({console,Date,Set,URLSearchParams,document,
    location:{search:'',hash:''},getComputedStyle:()=>({getPropertyValue:()=> '#000'})});
  for(const file of ['static/core.js','static/charts.js'])
    vm.runInContext(fs.readFileSync(path.join(root,file),'utf8'),scoped);
  vm.runInContext(views.slice(0,views.indexOf('document.getElementById("tabs").addEventListener')),scoped);
  const check=code=>vm.runInContext(code,scoped),json=code=>JSON.parse(check(`JSON.stringify(${code})`));
  check(`RAW={model_vendor:{Historical:'Anthropic',Fable:'Anthropic',Other:'OpenAI'}};
    var session={source:'claude',model:'Historical',models:['Historical','Fable','Other'],nmodels:3,
      model_days:{Historical:{'2026-10-17':[4,4000,400,0,0,4,1,0,0,0,4]},
        Fable:{'2026-10-18':[1,100,10,0,0,1,1,0,0,0,1]},
        Other:{'2026-10-19':[2,200,20,900,0,2,1,0,0,0,2]}},
      days:{'2026-10-17':[4,4000,400,0,0,4,1,0,0,0,4],
        '2026-10-18':[1,100,10,0,0,1,1,0,0,0,1],
        '2026-10-19':[2,200,20,900,0,2,1,0,0,0,2]}};
    var original=JSON.stringify(session),range18={from:'2026-10-18',to:'2026-10-18'},
      rangeAll={from:'2026-10-17',to:'2026-10-19'};
    var selected=clipSession(session,range18);`);
  assert.deepEqual(json('selected.model_scoped'),{model:'Fable',models:['Fable'],nmodels:1,scope:'selected'});
  assert.equal(check('selected.in'),100);assert.equal(check('selected.cost'),1);
  assert.equal(check('selected.model'),'Historical','Historical metadata is retained unchanged');
  assert.equal(check('JSON.stringify(session)===original'),true,'Scoping does not mutate stored session metadata');
  assert.strictEqual(check('selected.model_days===session.model_days'),true,'The complete model-day maps remain available');
  assert.equal(check('sessionModelsInRange(session,rangeAll).model'),'Historical');
  check(`S.models=new Set(['Fable']);`);
  assert.deepEqual(json('sessionModelsInRange(session,rangeAll).models'),['Fable']);
  check(`S.models.clear();S.provs=new Set(['OpenAI']);`);
  assert.deepEqual(json('sessionModelsInRange(session,rangeAll).models'),['Other']);
  check(`S.provs.clear();`);
  assert.deepEqual(json(`sessionModelsInRange(session,{from:'2026-10-18',to:'2026-10-19'}).models`),['Other','Fable'],'Token ranking includes cache tokens in the selected scope');
  assert.match(check('sessionModelHTML(selected)'),/>Fable<\/span>/);
  assert.doesNotMatch(check('sessionModelHTML(selected)'),/>Historical</);
  check(`S.preset='custom';S.from=range18.from;S.to=range18.to;S.search='Fable';`);
  assert.equal(check('sessionRows({sessions:[selected]}).length'),1,'Search follows the displayed scoped model');
  check(`S.search='Historical';`);
  assert.equal(check('sessionRows({sessions:[selected]}).length'),0,'An out-of-range historical model does not satisfy model-name search');
  check(`var opposite={...selected,model:'A historical',model_scoped:{model:'Zulu',models:['Zulu'],nmodels:1,scope:'selected'}};`);
  assert.deepEqual(json(`sortSessionRows([opposite,selected],{key:'model',dir:1}).map(s=>s.model_scoped.model)`),['Fable','Zulu'],'Model sorting follows the displayed scoped label');
  assert.equal(check('opposite.model'),'A historical','Sorting preserves stored historical model names');
  for(const maps of [{},{'(user)':{'2026-10-18':[0,0,0,0,0,0,1]}},{Fable:{'2026-10-18':Array(15).fill(0)}}]){
    scoped.emptyMaps=maps;
    assert.equal(check('sessionModelsInRange({...session,model_days:emptyMaps},range18).model'),'No model usage');
  }
  assert.equal(check(`clipSession({...session,model_days:{},days:{},compactions:[{date:'2026-10-18'}]},range18).model_scoped.model`),'No model usage','Compaction-only activity does not inherit a historical model');
  assert.equal(check(`sessionModelsInRange({...session,model_days:{Fable:{'2026-10-18':[0,0,0,0,0,1]}}},range18).model`),'Fable','An observed reply can identify a model even when token usage is zero');
  check(`var old={source:'claude',model:'Historical',models:['Historical'],nmodels:1};`);
  assert.equal(check('sessionModelsInRange(old,range18).scope'),'whole-session');
  assert.match(check('sessionModelHTML(old)'),/Whole session/);
  assert.match(check('sessionModelHTML(old)'),/no model-by-day detail/);
  check(`S.exactOnly=true;var copilot={...session,source:'copilot',exact_model_days:{Exact:{'2026-10-18':[.1,1,2,0,0,1]}},exact_days:{'2026-10-18':[.1,1,2,0,0,1]}};`);
  assert.equal(check('clipSession(copilot,range18).model_scoped.model'),'Exact');
  assert.equal(check('clipSession(copilot,range18).in'),1);
  assert.equal(check('sessionModelsInRange({...copilot,exact_model_days:undefined},range18).scope'),'whole-session','Missing precision maps do not borrow estimated model identities');
  check(`S.exactOnly=false;var many={...session,model_days:Object.fromEntries(Array.from({length:8},(_,i)=>['Model '+i,{'2026-10-18':[1,100-i,1]}]))};var bounded=clipSession(many,range18);`);
  assert.equal(check('bounded.model_scoped.models.length'),6);
  assert.equal(check('bounded.model_scoped.nmodels'),8);
  assert.match(check('sessionModelHTML(bounded)'),/\+7/,'The +N total must count every scoped model');
  assert.match(check('sessionModelList(bounded.model_scoped)'),/2 more models/,'A bounded list explicitly discloses omitted names');
  assert.equal(check('Object.keys(bounded.model_days).length'),8);
  check(`S.search='Model 7';`);
  assert.equal(check('sessionRows({sessions:[bounded]}).length'),1,'Search includes scoped models beyond the six names displayed');
  check(`S.models=new Set(['Model 0']);`);
  assert.equal(check('sessionRows({sessions:[bounded]}).length'),0,'Search must not include a model excluded by the selected model filter');
  check(`S.models.clear();S.search='';`);
  assert.doesNotMatch(check(`sessionModelHTML({...old,model:'<img src=x>',models:['<img src=x>']})`),/<img src=x>/,'Labels and tooltips remain escaped');
  console.log('Sessions model labels follow date/model/provider/precision scope; zero activity, historical limitations and bounded lists stay honest.');
}

{ // The theme button shows the mode in use: sun (Light), moon (Dark), half and half (Auto).
  const use={href:null,setAttribute(name,value){if(name==='href')this.href=value;}};
  const button={title:'',label:'',setAttribute(name,value){if(name==='aria-label')this.label=value;},querySelector:()=>use};
  const docRoot={dataset:{},removeAttribute(name){delete this.dataset[name.replace('data-','')];}};
  const store={};
  const themed=vm.createContext({console,RAW:null,
    document:{documentElement:docRoot,getElementById:id=>id==='themeBtn'?button:null},
    localStorage:{getItem:key=>store[key]??null,setItem:(key,value)=>{store[key]=value;}},
    matchMedia:()=>({matches:false})});
  const core=fs.readFileSync(path.join(root,'static/core.js'),'utf8');
  vm.runInContext(core.slice(core.indexOf('/* ---------- theme ---------- */'),core.indexOf('/* ---------- dropdown plumbing ---------- */')),themed);
  for(const [mode,icon,name] of [['light','#i-theme-light','Light'],['dark','#i-theme-dark','Dark'],['auto','#i-theme-auto','Auto']]){
    vm.runInContext(`applyTheme(${JSON.stringify(mode)})`,themed);
    assert.equal(use.href,icon,mode);
    assert.equal(button.title,`Theme: ${name} (t)`);
    assert.equal(button.label,`Theme: ${name}. Change theme`);
  }
  vm.runInContext('applyTheme("light"); cycleTheme()',themed);
  assert.equal(use.href,'#i-theme-dark','Light is followed by Dark');
  vm.runInContext('applyTheme("<x>")',themed);
  assert.equal(use.href,'#i-theme-auto','an unknown mode from a link shows Auto');
  const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
  for(const id of ['i-theme-auto','i-theme-light','i-theme-dark']) assert.ok(html.includes(`<symbol id="${id}"`),id);
  console.log('Theme button shows a different icon for Light, Dark and Auto.');
}
