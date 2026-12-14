export const uid = () => crypto.randomUUID();
export const now = () => new Date().toISOString();
export const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const label = v => String(v ?? 'unknown').replaceAll('_',' ').replace(/^./, c => c.toUpperCase());
export const litres = v => v === null || v === undefined ? 'Unknown' : `${new Intl.NumberFormat('en-RW',{maximumFractionDigits:3}).format(v/1000)} L`;
export const money = v => v === null || v === undefined ? 'Unknown' : `${new Intl.NumberFormat('en-RW').format(v)} RWF`;
export const date = v => v ? new Intl.DateTimeFormat('en-GB',{timeZone:'Africa/Kigali',dateStyle:'medium',timeStyle:'short'}).format(new Date(v)) : 'No timestamp available';
export const phone = v => { let p=String(v??'').replace(/[\s()-]/g,''); if(p.startsWith('00250'))p='+'+p.slice(2);if(/^07\d{8}$/.test(p))p='+25'+p;if(/^2507\d{8}$/.test(p))p='+'+p;return p; };
export const rows = v => Array.isArray(v) ? v : v?.results ?? [];
export const query = params => {const q=new URLSearchParams();Object.entries(params).forEach(([k,v])=>{if(v!==''&&v!==undefined&&v!==null)q.set(k,v)});return q.toString()?'?'+q:'';};
export const home = role => role==='customer' ? '/customer' : role==='technician' ? '/jobs' : '/portal';
export class ApiError extends Error {constructor(status,message,details={},retryAfter=0){super(message);this.status=status;this.details=details;this.retryAfter=retryAfter;}}
export const config = () => {
 const base={...window.CASHWATER_CONFIG,mode:'live'};
 try {
  const saved=JSON.parse(localStorage.getItem('cw-config')||'null');
  if(base.allowFixtureMode===true&&saved?.mode==='mock')return {...base,mode:'mock'};
  if(saved?.mode==='live'&&saved.apiBaseUrl){
   const url=new URL(saved.apiBaseUrl);
   if(!url.username&&!url.password&&!url.search&&!url.hash&&url.pathname.endsWith('/api/v1/')&&(url.protocol==='https:'||url.protocol==='http:'&&['localhost','127.0.0.1','[::1]'].includes(url.hostname)))base.apiBaseUrl=url.href;
  }
 }catch{}
 return base;
};
const sessionContext=()=>{const c=config();return c.mode==='mock'?'fixture:v1':'api:'+new URL(c.apiBaseUrl,window.location.origin).href;};
export const session = {
 get(){try{const saved=JSON.parse(sessionStorage.getItem('cw-session')||'null');if(!saved)return null;if(saved._context!==sessionContext()||(config().mode==='live'&&saved.mock_version!==undefined)){this.clear();return null}return saved}catch{this.clear();return null}},
 set(s){sessionStorage.setItem('cw-session',JSON.stringify({...s,_context:sessionContext()}));},
 clear(){sessionStorage.removeItem('cw-session');sessionStorage.removeItem('cw-meter');sessionStorage.removeItem('cw-challenge');Object.keys(sessionStorage).filter(k=>k.startsWith('cw-attempt:')).forEach(k=>sessionStorage.removeItem(k));}
};
export function attempt(key){let v=sessionStorage.getItem('cw-attempt:'+key);if(!v){v=uid();sessionStorage.setItem('cw-attempt:'+key,v)}return v;}
export function finishAttempt(key){sessionStorage.removeItem('cw-attempt:'+key)}
export const paths={me:'auth/me/',login:'auth/login/',register:'auth/register/',otp:'auth/otp/request/',verify:'auth/otp/verify/',reset:'auth/password/reset/',refresh:'auth/refresh/',logout:'auth/logout/',meters:'meters/',claims:'claims/',claim:'devices/claim/',preview:'payments/preview/',purchase:'payments/mock/',payments:'payments/',incidents:'incidents/',reports:'incidents/reports/',notifications:'notifications/',unread:'notifications/unread-count/',metrics:'portal/metrics/',registry:'portal/meters/',map:'portal/map/',audit:'portal/audit/',branches:'portal/branches/',grants:'portal/grants/',exceptions:'portal/payment-exceptions/',callbacks:'billing/callbacks/',tariffs:'tariffs/',alerts:'portal/alert-policies/',rules:'incidents/rules/',technicians:'incidents/technicians/',provision:'devices/provision/'};
export function safeTarget(target){if(!target||typeof target!=='object')return '/notifications';const id=encodeURIComponent(target.meter_id||'');if(target.screen==='purchase'&&id)return '/buy?meter='+id;if(target.screen==='incident'&&target.incident_id)return '/incidents/'+encodeURIComponent(target.incident_id);if(target.screen==='meter'&&id)return '/customer?meter='+id;return '/notifications';}
