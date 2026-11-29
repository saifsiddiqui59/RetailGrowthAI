// Linux-only one-use render permit for the two retained DEV shops. A real
// operator must provide a private, persistent, shared directory; a CI temp
// directory cannot establish durability across runs. Never delete a claim
// after an uncertain POST or allow a new revision to spend a second permit.
import { constants, openSync, fstatSync, lstatSync, realpathSync, statSync,
  closeSync, writeSync, fsyncSync } from 'node:fs'
import { isAbsolute, resolve } from 'node:path'
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const SHA = /^[a-f0-9]{64}$/
function require(ok, code) { if (!ok) throw Error(code) }

export function openRenderPermits(directory, subjects) {
  require(process.platform==='linux' && typeof process.getuid==='function', 'LINUX_PRIVATE_PERMITS_REQUIRED')
  require(typeof directory==='string' && isAbsolute(directory) && resolve(directory)===directory,
    'PERMIT_DIRECTORY_UNSAFE')
  require(Array.isArray(subjects)&&subjects.length===2&&subjects.every(s=>UUID.test(s.shopId)&&UUID.test(s.planId))&&
    new Set(subjects.map(s=>s.shopId)).size===2&&new Set(subjects.map(s=>s.planId)).size===2,'PERMIT_SCOPE_INVALID')
  const allowed=new Map(subjects.map(s=>[s.shopId,s.planId]))
  let fd=null
  try {
    const before=lstatSync(directory)
    require(before.isDirectory()&&!before.isSymbolicLink()&&realpathSync(directory)===directory,
      'PERMIT_DIRECTORY_UNSAFE')
    fd=openSync(directory,constants.O_RDONLY|constants.O_DIRECTORY|constants.O_NOFOLLOW)
    const info=fstatSync(fd)
    require(info.isDirectory()&&info.dev===before.dev&&info.ino===before.ino&&
      info.uid===process.getuid()&&(info.mode&0o077)===0,'PERMIT_DIRECTORY_UNSAFE')
    // Hold the directory descriptor, so a subsequent rename cannot redirect
    // an exclusive creation to a different directory through a pathname race.
    const base='/proc/self/fd/'+fd, check=statSync(base)
    require(check.dev===info.dev&&check.ino===info.ino,'PERMIT_DIRECTORY_UNSAFE')
    return Object.freeze({
      claim(shop,plan,reviewHash) {
        require(fd!==null&&allowed.has(shop)&&allowed.get(shop)===plan&&SHA.test(reviewHash),'PERMIT_SCOPE_INVALID')
        let claim
        try { claim=openSync(base+'/retained-f4-render-v1-'+shop+'.claimed',
          constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL|constants.O_NOFOLLOW,0o600) }
        catch(e) { if(e.code==='EEXIST')return false;throw Error('RENDER_PERMIT_UNCONFIRMED') }
        try {
          const marker=Buffer.from('ONE_USE_RETAINED_F4_RENDER_V1\n')
          require(writeSync(claim,marker)===marker.length,'RENDER_PERMIT_UNCONFIRMED')
          fsyncSync(claim)
        } finally { closeSync(claim) }
        fsyncSync(fd)
        return true
      },
      close() { if(fd!==null){closeSync(fd);fd=null} }
    })
  } catch {
    if(fd!==null)closeSync(fd)
    throw Error('PERMIT_DIRECTORY_UNSAFE')
  }
}
