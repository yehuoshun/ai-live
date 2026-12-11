import test from 'node:test';
import assert from 'node:assert/strict';
import { fresh, applyTurn, Inbox, localBase } from './pilot.mjs';

// 仅测试状态转换的假模型数据，不是试播用的生成后端。
const fake = {speech:'测试口播', candidates:['示例名'], preference:'示例偏好', progress:'已试读', decision:'none', reason:'测试理由'};
test('无弹幕也能记录新候选并将偏好与进展带入下一轮',()=>{
  const a=applyTurn(fresh(),fake,null).memory;
  const b=applyTurn(a,{...fake,candidates:['示例二'],progress:'已比较'},null).memory;
  assert.deepEqual(b.candidates,['示例名','示例二']); assert.equal(b.turn,2); assert.equal(b.preference,a.preference); assert.equal(b.progress,'已比较');
});
test('延后跨过一轮，可接话或跳过，不无限重排',()=>{
  for(const later of ['take','skip','defer']) {
    const inbox=new Inbox(); inbox.add([{seq:1,text:'测试插话'}]); const x=inbox.next(1);
    inbox.settle(x,applyTurn(fresh(),{...fake,decision:'defer'},x).decision,1);
    assert.equal(inbox.next(2),undefined); const y=inbox.next(3); assert.ok(y.deferred);
    inbox.settle(y,applyTurn(fresh(),{...fake,decision:later},y).decision,3); assert.equal(inbox.next(8),undefined);
  }
});
test('拒绝假想观众、过长台词、缺字段，弹幕突发时保持有界',()=>{
  assert.throws(()=>applyTurn(fresh(),{...fake,decision:'take'},null));
  assert.throws(()=>applyTurn(fresh(),{...fake,speech:'长'.repeat(101)},null));
  assert.throws(()=>applyTurn(fresh(),{...fake,progress:null},null));
  const inbox=new Inbox(); inbox.add(Array.from({length:20},(_,seq)=>({seq,text:'示例'}))); assert.equal(inbox.pending.length,12);
});
test('拒绝非本地端点',()=>{ assert.throws(()=>localBase('https://example.org')); assert.equal(localBase('http://127.0.0.1:8788/'),'http://127.0.0.1:8788'); });
