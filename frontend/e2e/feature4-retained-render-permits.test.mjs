import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,rmSync,mkdirSync,symlinkSync,readdirSync,statSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {openRenderPermits} from './feature4-retained-render-permits.mjs'
const id=n=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`
const subjects=[{shopId:id(1),planId:id(2)},{shopId:id(3),planId:id(4)}]
const sha='a'.repeat(64)
function fixture(fn){const d=mkdtempSync(join(tmpdir(),'rgai-permits-'));try{fn(d)}finally{rmSync(d,{recursive:true,force:true})}}
test('one permanent permit per exact retained shop, even across reopening or plan revision',()=>fixture(d=>{
  let p=openRenderPermits(d,subjects)
  try{assert.equal(p.claim(id(1),id(2),sha),true);assert.equal(p.claim(id(1),id(2),sha),false);assert.throws(()=>p.claim(id(1),id(4),sha),/PERMIT_SCOPE_INVALID/)}finally{p.close()}
  p=openRenderPermits(d,[{shopId:id(1),planId:id(5)},subjects[1]])
  try{assert.equal(p.claim(id(1),id(5),sha),false);assert.equal(p.claim(id(3),id(4),sha),true)}finally{p.close()}
  assert.equal(readdirSync(d).length,2);for(const name of readdirSync(d))assert.equal(statSync(join(d,name)).mode&0o777,0o600)
}))
test('independent handles compete for a single exclusive claim',()=>fixture(d=>{
  const a=openRenderPermits(d,subjects),b=openRenderPermits(d,subjects)
  try{assert.equal(a.claim(id(1),id(2),sha),true);assert.equal(b.claim(id(1),id(2),sha),false)}finally{a.close();b.close()}
}))
test('refuses missing, insecure and symlink directories, invalid revision and closed permits',()=>fixture(d=>{
  mkdirSync(join(d,'insecure'),{mode:0o755});symlinkSync(d,join(d,'alias'))
  for(const path of [join(d,'insecure'),join(d,'alias'),join(d,'missing')])assert.throws(()=>openRenderPermits(path,subjects),/PERMIT_DIRECTORY_UNSAFE/)
  const p=openRenderPermits(d,subjects)
  try{assert.throws(()=>p.claim(id(1),id(2),'bad'),/PERMIT_SCOPE_INVALID/);assert.throws(()=>p.claim(id(7),id(2),sha),/PERMIT_SCOPE_INVALID/)}finally{p.close()}
  assert.throws(()=>p.claim(id(1),id(2),sha),/PERMIT_SCOPE_INVALID/)
}))
