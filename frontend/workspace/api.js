import {config,session,ApiError,paths} from './core.js';
import {mockRequest} from './mock.js';
let refreshJob;
let blockedUntil=0;
const publicPaths=new Set([paths.login,paths.register,paths.otp,paths.verify,paths.reset]);
function base(){const u=new URL(config().apiBaseUrl);if(!['http:','https:'].includes(u.protocol)||u.username||u.password||u.search||u.hash)throw new Error('Use an API base URL without credentials, query or fragment.');if(u.protocol!=='https:'&&!['localhost','127.0.0.1','[::1]'].includes(u.hostname))throw new Error('LAN connections require trusted HTTPS.');return u.href.replace(/\/?$/,'/');}
async function decode(response){if(response.status===204)return null;const type=response.headers.get('content-type')||'';const body=type.includes('json')?await response.json():await response.text();if(!response.ok){const retry=response.headers.get('Retry-After');const seconds=/^\d+$/.test(retry||'')?Number(retry):Math.max(0,(Date.parse(retry)-Date.now())/1000)||0;if(response.status===429)blockedUntil=Date.now()+seconds*1000;throw new ApiError(response.status,body?.error?.message||'The request could not be completed.',body?.error?.details||{},seconds)}return body;}
async function refresh(){if(!refreshJob)refreshJob=(async()=>{const old=session.get();if(!old?.refresh)throw new ApiError(401,'Your session ended. Please sign in again.');const response=await fetch(new URL(paths.refresh,base()),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh:old.refresh})});const updated=await decode(response);session.set(updated);return updated;})().catch(error=>{session.clear();window.dispatchEvent(new Event('session-ended'));throw error}).finally(()=>{refreshJob=null});return refreshJob;}
export async function request(path,{method='GET',data,key,signal,blob=false,retried=false}={}){
 if(config().mode==='mock')return mockRequest(path,{method,data,key,signal});
 if(Date.now()<blockedUntil)throw new ApiError(429,'Please wait before retrying.',{},Math.ceil((blockedUntil-Date.now())/1000));
 let endpoint;try{endpoint=new URL(path,base());const allowed=new URL(base());if(endpoint.origin!==allowed.origin||!endpoint.pathname.startsWith(allowed.pathname))throw new Error('Endpoint outside configured API.')}catch(e){throw new ApiError(0,e.message||'Configure your backend API URL first.')}
 const headers={Accept:blob?'*/*':'application/json'};const s=session.get();if(s?.access&&!publicPaths.has(path))headers.Authorization='Bearer '+s.access;if(key)headers['Idempotency-Key']=key;const multipart=data instanceof FormData;if(data&&!multipart)headers['Content-Type']='application/json';
 let response;try{response=await fetch(endpoint,{method,headers,body:data?(multipart?data:JSON.stringify(data)):undefined,signal,credentials:'omit'})}catch(e){if(e.name==='AbortError')throw e;throw new ApiError(0,'Connection problem. Last saved data is still shown. Check the API address, HTTPS trust and connection.')}
 if(response.status===401&&!publicPaths.has(path)&&path!==paths.logout&&!retried){await refresh();return request(path,{method,data,key,signal,blob,retried:true})}
 if(response.status===401&&!publicPaths.has(path)){session.clear();window.dispatchEvent(new Event('session-ended'));}
 if(blob&&response.ok)return response.blob();return decode(response);
}
export async function allPages(path,limit=100){let result=[],next=path;for(let i=0;next&&i<limit;i++){const data=await request(next);result.push(...(Array.isArray(data)?data:data.results||[]));next=data.next?config().mode==='mock'?data.next:data.next:null;}if(next)throw new ApiError(400,'Too many records to load at once. Narrow the filters.');return result;}
export async function privatePhoto(url){const value=await request(url,{blob:true});return URL.createObjectURL(value);}
export function adminUrl(){try{return new URL('/admin/',base()).href}catch{return null}}
