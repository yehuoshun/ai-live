// Windows 本机测量：限定测试夹具，真实浏览器、真实 SAPI，不评生成质量。
import { spawn } from 'node:child_process';
import { mkdir, mkdtemp, readdir, readFile, writeFile, rename } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { once } from 'node:events';
import { createServer } from 'node:net';
const tmp=path.resolve('../../tmp/ai-live'); await mkdir(tmp,{recursive:true});
const dir=await mkdtemp(path.join(tmp,'boundary-')); console.log('测试目录',dir);
const sock=createServer(); sock.listen(0,'127.0.0.1'); await once(sock,'listening'); const port=sock.address().port; await new Promise(r=>sock.close(r));
const stage=`http://127.0.0.1:${port}`, kids=[];
const env={...process.env,PORT:String(port),AI_LIVE_STAGE:stage,AI_LIVE_SESSION_DIR:dir,AI_LIVE_TMP:dir,AI_LIVE_DATA:dir,AI_LIVE_TTS:'sapi'};
function start(bin,args){ const p=spawn(bin,args,{env,stdio:['ignore','pipe','ignore'],windowsHide:true});kids.push(p);p.on('error',e=>console.error(e.message));return p; }
async function until(fn,ms=30000){const end=Date.now()+ms;do{const v=await fn();if(v)return v;await delay(50);}while(Date.now()<end);throw Error('等待超时');}
let token='';
async function get(p){return (await fetch(stage+p,{headers:token?{Authorization:'Bearer '+token}:{},credentials:'omit'})).json();}
async function rows(){const log=(await readdir(dir)).find(x=>x.endsWith('.jsonl'));return log?(await readFile(path.join(dir,log),'utf8')).trim().split('\n').filter(Boolean).map(x=>JSON.parse(x)):[];}
try{
 const server=start(process.execPath,['server.mjs']);
 server.stdout.on('data',chunk=>{const m=/本次启动 API Token[^：]*：([0-9a-f]{64})/.exec(String(chunk));if(m)token=m[1];});
 await until(async()=>token && get('/health').catch(()=>false));
 start(process.env.AI_LIVE_EDGE || path.join(process.env['ProgramFiles(x86)'],'Microsoft/Edge/Application/msedge.exe'),['--headless=new','--mute-audio','--no-first-run','--disable-background-networking','--autoplay-policy=no-user-gesture-required',`--user-data-dir=${dir}/edge`,stage+'/puppet.html?auto=1']);
 await until(async()=>(await get('/health')).sseClients===1);
 const pilotEnv={...env,AI_LIVE_TOKEN:token};
 const pilot=spawn(process.execPath,['bots/pilot.mjs'],{env:pilotEnv,stdio:'ignore'});kids.push(pilot); const session=await until(async()=>(await readdir(dir)).find(x=>x.startsWith('session-')));
 async function answer(n,decision){const key=String(n).padStart(3,'0'),base=path.join(dir,session);await until(async()=>(await readdir(base)).includes(`request-${key}.json`));const part=path.join(base,`answer-${key}.part`);await writeFile(part,JSON.stringify({speech:n===1?'测试句末，先读完这一句。':'测试回复。',decision,reason:'示例理由',candidates:[],preference:'测试',progress:'测试'}));await rename(part,path.join(base,`answer-${key}.json`));}
 await answer(1,'none');const first=await until(async()=>(await rows()).find(x=>x.event==='turn'));const state=id=>get('/pilot/playback?id='+encodeURIComponent(id));await until(async()=>(await state(first.sayId)).started);
 await fetch(stage+'/danmaku',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({user:'mock',text:'测试插话'})});await answer(2,'take');const second=await until(async()=>(await rows()).find(x=>x.event==='turn'&&x.chatId));const play=await until(async()=>(await state(second.sayId)).started);
 const records=await rows(), request=records.find(x=>x.event==='model-request'),decision=records.find(x=>x.event==='decision');const ended=(await state(first.sayId)).ended;
 if(!ended||play<ended||request.chatId!==second.chatId||decision.chatId!==second.chatId)throw Error('关联或自然播放边界错误');
 console.log(JSON.stringify({chatId:second.chatId,sayId:second.sayId,arrivedAt:request.arrivedAt,requestedAt:request.requestedAt,decidedAt:decision.decidedAt,startedAt:play,endedAtPrevious:ended,afterEndMs:request.requestedAt-ended,totalMs:play-request.arrivedAt}));
} finally {for(const p of kids.reverse())if(p.pid&&p.exitCode===null){const close=once(p,'close');p.kill();await close;}}
