const API="https://uniko-filas-by-mr-production.up.railway.app";
const token=()=>sessionStorage.getItem("uniko_token");
async function api(path,opts={}){const headers={"Content-Type":"application/json",...(opts.headers||{})};if(token())headers.Authorization="Bearer "+token();const res=await fetch(API+path,{...opts,headers});const body=await res.text();let data={};try{data=body?JSON.parse(body):{}}catch{data={detail:body}}if(!res.ok)throw new Error(data.detail||"Erro de comunicação ("+res.status+").");return data}
function key(){return new URLSearchParams(location.search).get("e")||""}
function slimHeader(sub){return `<header class="top"><div class="brand">UNIKO <b>FILAS</b><small>BY MR</small></div><div class="sub">${sub}</div></header>`}
function foot(){return `<footer class="foot">UNIKO FILAS · BY MR</footer>`}
