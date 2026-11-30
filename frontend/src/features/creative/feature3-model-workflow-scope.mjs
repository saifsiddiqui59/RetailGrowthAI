/** Ephemeral browser-only reviewer state scope: never a JWT or server grant. */
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i
const sessions=new WeakMap()
let next=0
export function feature3ModelWorkflowSessionKey(shopId,api) {
 if(typeof shopId!=='string'||!UUID.test(shopId)||!api||
    (typeof api!=='object'&&typeof api!=='function'))return null
 let number=sessions.get(api)
 if(!number){number=++next;sessions.set(api,number)}
 return shopId.toLowerCase()+':'+number
}

/** One operation per signed API/shop even when the gallery is hidden/remounted.
 * A ticket is ephemeral concurrency state only; it conveys no rights and
 * never retries or resolves an uncertain server-side operation.
 */
const operations=new WeakMap()
export function feature3ModelOperationGate(shopId,api) {
 const scope=feature3ModelWorkflowSessionKey(shopId,api)
 if(!scope)return null
 let byShop=operations.get(api)
 if(!byShop){byShop=new Map();operations.set(api,byShop)}
 let gate=byShop.get(scope)
 if(!gate){
  let pending=null
  gate=Object.freeze({
   begin(){
    if(pending)return null
    pending=Object.freeze({})
    return pending
   },
   release(ticket){
    if(!ticket||pending!==ticket)return false
    pending=null
    return true
   },
   busy:()=>pending!==null,
  })
  byShop.set(scope,gate)
 }
 return gate
}
