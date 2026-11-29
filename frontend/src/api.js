let csrf = '';
export async function api(path, method='GET', data) {
  const r = await fetch('/api'+path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},...(data===undefined?{}:{body:JSON.stringify(data)})});
  const value = await r.json();
  if (!r.ok) throw new Error(value.error||'Request failed. Please try again.');
  if(value.csrf) csrf=value.csrf;
  return value;
}
