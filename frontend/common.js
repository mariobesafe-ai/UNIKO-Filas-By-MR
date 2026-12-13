const API="https://uniko-filas-by-mr-production.up.railway.app";
const token=()=>sessionStorage.getItem("uniko_token");
async function api(path,opts={}){const headers={"Content-Type":"application/json",...(opts.headers||{})};if(token())headers.Authorization="Bearer "+token();const res=await fetch(API+path,{...opts,headers});const body=await res.text();let data={};try{data=body?JSON.parse(body):{}}catch{data={detail:body}}if(!res.ok)throw new Error(data.detail||"Erro de comunicação ("+res.status+").");return data}
function key(){return new URLSearchParams(location.search).get("e")||""}
function logout(){sessionStorage.removeItem("uniko_token");location.replace("index.html")}
function slimHeader(sub,showLogout=false){return `<header class="top"><div class="brand">UNIKO <b>FILAS</b><small>BY MR</small></div><div style="display:flex;align-items:center;gap:16px"><div class="sub">${sub}</div>${showLogout?'<button type="button" onclick="logout()" style="background:#ffffff20;border:1px solid #ffffff70;color:white;border-radius:7px;padding:8px 12px;cursor:pointer">Terminar sessão</button>':''}</div></header>`}
function foot(){return `<footer class="foot">UNIKO FILAS · BY MR</footer>`}

async function applyThemeFromPublicKey(){try{const d=await api("/api/public/theme?key="+encodeURIComponent(key()));applyTheme(d.primary_color)}catch(e){console.warn("Não foi possível carregar o tema",e)}}
function applyTheme(color){if(!/^#[0-9A-Fa-f]{6}$/.test(color||""))return;document.documentElement.style.setProperty("--brand",color);document.documentElement.style.setProperty("--brand-soft",color+"22");document.querySelectorAll(".top,header,footer,.foot").forEach(el=>{el.style.backgroundColor=color});document.querySelectorAll("button:not(.secondary),.current").forEach(el=>{el.style.backgroundColor=color})}
