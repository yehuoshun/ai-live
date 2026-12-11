// 将每个新请求交给正在工作的会话模型。不是本机模型，不缓存或回放回答。
import { mkdir, mkdtemp, readFile, writeFile, rename } from 'node:fs/promises';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
export async function sessionModel(parent) {
  await mkdir(parent,{recursive:true});
  const dir = await mkdtemp(path.join(parent,'session-'));
  console.log('会话模型交接目录（只限本机）：', dir);
  let seq = 0;
  return async (request, stop) => {
    const n = String(++seq).padStart(3,'0');
    const file = path.join(dir,`request-${n}.json`);
    await writeFile(file+'.part',JSON.stringify(request,null,2),'utf8'); await rename(file+'.part',file);
    const signal = AbortSignal.any([stop,AbortSignal.timeout(60000)]);
    while (!signal.aborted) {
      let raw;
      try { raw = await readFile(path.join(dir,`answer-${n}.json`),'utf8'); }
      catch(e) { if (e.code !== 'ENOENT') throw e; }
      if (raw !== undefined) return JSON.parse(raw.replace(/^\uFEFF/,''));
      await sleep(200,null,{signal});
    }
    signal.throwIfAborted();
  };
}
