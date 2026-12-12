"""One self-contained HTML page of the graph, plus the agent's path through it (docs/DESIGN.md §2.6).
Data is embedded as JSON; the page loads vis-network from unpkg. Output belongs under out/ (gitignored)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .groupings import compute
from .store import Store


def collect(db_path: str) -> dict:
    s = Store(db_path)   # read through the Store so merged dossiers resolve
    q = lambda sql, *a: [dict(r) for r in s.db.execute(sql, a)]  # noqa: E731
    ents = {e["id"]: e for e in q("SELECT id, kind, name, ids, status FROM entities WHERE status!='merged'")}
    grp = {r["entity_id"]: r["group_id"] for r in q("SELECT entity_id, group_id FROM groupings")}
    if not grp and ents:   # groupings not computed yet
        compute(s)
        grp = {r["entity_id"]: r["group_id"] for r in q("SELECT entity_id, group_id FROM groupings")}
    src = {r["id"]: r for r in q("SELECT id, source, url FROM sources")}
    facts: dict[str, list] = {i: [] for i in ents}
    linked: dict[str, list] = {i: [] for i in ents}
    edges: dict[tuple, dict] = {}
    deg: dict[str, set] = {i: set() for i in ents}
    for f in q("SELECT * FROM facts WHERE superseded_by IS NULL ORDER BY id"):
        a, b = f["subject_id"], f["object_id"]
        if a not in ents or (b and b not in ents):
            continue
        item = {"t": f["text"], "p": f["predicate"], "since": f["valid_from"],
                "v": json.loads(f["value"]) if f["value"] is not None else None,
                "src": [{"s": src[x]["source"], "u": src[x]["url"]} for x in json.loads(f["source_ids"]) if x in src]}
        if b:
            item["to"] = {"id": b, "name": ents[b]["name"]}
            linked[b].append({"id": a, "name": ents[a]["name"], "p": f["predicate"], "t": f["text"]})
            deg[a].add(b)
            deg[b].add(a)
            edges.setdefault((min(a, b), max(a, b), f["predicate"]), {"from": a, "to": b, "p": f["predicate"], "t": f["text"]})
        facts[a].append(item)
    order = {g: n for n, (g, _) in enumerate(sorted(
        ((g, sum(1 for x in grp.values() if x == g)) for g in set(grp.values())), key=lambda x: -x[1]))}
    nodes = [{"id": i, "name": e["name"], "kind": e["kind"], "status": e["status"], "ids": json.loads(e["ids"]),
              "g": order.get(grp.get(i), 0), "deg": len(deg[i])} for i, e in ents.items()]
    tasks = q("SELECT rowid AS n, id, question FROM tasks ORDER BY rowid DESC")
    reads = q("SELECT rowid AS n, task_id, dossier_id, reason, at FROM reads ORDER BY rowid")
    return {"nodes": nodes, "edges": list(edges.values()), "facts": facts, "linked": linked, "tasks": tasks,
            "reads": [r for r in reads if r["dossier_id"] in ents], "stats": s.counts()}


def export(db_path: str, out_path: str) -> None:
    data = json.dumps(collect(db_path)).replace("</", "<\\/")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.replace("__DATA__", data))


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>AIM knowledge graph</title>
<script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
<style>
*{box-sizing:border-box}body{margin:0;background:#0f1419;color:#e6e9ee;font:15px/1.4 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;display:flex;flex-direction:column;height:100vh}
header{padding:10px 16px;background:#161c24;border-bottom:1px solid #2a3340;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
h1{font-size:18px;margin:0}#stats{color:#8fa1b3}
input,select,button{background:#1d2630;color:#e6e9ee;border:1px solid #33414f;border-radius:6px;padding:6px 10px;font-size:14px}
button{cursor:pointer}button:hover{background:#27323f}label{color:#8fa1b3;font-size:13px}
main{flex:1;display:flex;min-height:0}#net{flex:1;min-width:0}
#side{width:400px;background:#161c24;border-left:1px solid #2a3340;overflow:auto;padding:14px 16px}
h2{font-size:17px;margin:0 0 4px}h3{font-size:13px;color:#8fa1b3;text-transform:uppercase;letter-spacing:.05em;margin:14px 0 6px}
.k{color:#8fa1b3;font-size:13px}ul{margin:0;padding:0;list-style:none}li{padding:5px 0;border-bottom:1px solid #222b36}
a{color:#6cb6ff;text-decoration:none}a:hover{text-decoration:underline}.nav{cursor:pointer;color:#6cb6ff}
.step{cursor:pointer}.step.on{background:#2a2410}.num{display:inline-block;min-width:22px;height:22px;border-radius:11px;background:#ffc53d;color:#111;text-align:center;font-weight:700;font-size:13px;margin-right:6px}
.why{color:#b8c4d0;font-style:italic;font-size:13px}.src{font-size:12px}
</style></head><body>
<header><h1>AIM knowledge graph</h1><span id="stats"></span>
<input id="q" list="names" placeholder="Search a name..." size="22"><datalist id="names"></datalist>
<label><input type="checkbox" id="works"> show works</label>
<label>Agent path <select id="task"></select></label><button id="replay">Replay</button></header>
<main><div id="net"></div><div id="side"><div id="path"></div><div id="doss"><p class="k">Click a node to open its dossier.</p></div></div></main>
<script>
const D=__DATA__;
const PAL=["#4cc9f0","#f72585","#7bd88f","#f9a03f","#b388ff","#ffd166","#06d6a0","#ef476f","#118ab2","#e5989b","#a7c957","#90e0ef"];
const $=id=>document.getElementById(id), byId={}; D.nodes.forEach(n=>byId[n.id]=n);
const esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const S=D.stats; $("stats").textContent=`${S.dossiers} dossiers · ${S.facts} facts · ${S.links} links · ${S.researched} researched`;
D.nodes.forEach(n=>{const o=document.createElement("option");o.value=n.name;$("names").appendChild(o)});
const GAP="#f7c948";
function base(n){
  if(n.kind==="org")return{shape:"box",size:16,color:{background:"#3a4350",border:"#8fa1b3"},font:{color:"#e6e9ee",size:14},label:n.name,borderWidth:1};
  if(n.kind==="work")return{shape:"diamond",size:8,color:{background:"#555",border:"#777"},font:{color:"#999",size:11},label:n.name.slice(0,40),borderWidth:1};
  const c=PAL[n.g%PAL.length],r=n.status==="researched";
  return{shape:"dot",size:(r?14:6)+Math.sqrt(n.deg)*(r?3:1.5),color:r?{background:c,border:"#fff"}:{background:c+"55",border:c+"88"},
    font:{color:r?"#f2f5f8":"#7d8a98",size:r?16:12,strokeWidth:3,strokeColor:"#0f1419"},label:n.name,borderWidth:r?2:1};
}
const nodes=new vis.DataSet(D.nodes.map(n=>({id:n.id,hidden:n.kind==="work",...base(n)})));
const eid=(e,i)=>"e"+i;
const edges=new vis.DataSet(D.edges.map((e,i)=>({id:eid(e,i),from:e.from,to:e.to,title:e.p+": "+e.t,color:{color:"#3a4756",highlight:"#9ecbff"},width:1,smooth:false,
  hidden:byId[e.from].kind==="work"||byId[e.to].kind==="work",_w:byId[e.from].kind==="work"||byId[e.to].kind==="work"})));
const net=new vis.Network($("net"),{nodes,edges},{physics:{barnesHut:{gravitationalConstant:-6000,springLength:130,springConstant:0.03,damping:0.5,avoidOverlap:0.2},
  stabilization:{iterations:400,fit:true}},interaction:{hover:true,tooltipDelay:120,navigationButtons:false},nodes:{scaling:{label:{enabled:false}}}});
net.once("stabilizationIterationsDone",()=>{net.setOptions({physics:false});net.fit()});
$("works").onchange=()=>{const on=$("works").checked;
  nodes.update(D.nodes.filter(n=>n.kind==="work").map(n=>({id:n.id,hidden:!on})));
  edges.update(edges.get().filter(e=>e._w).map(e=>({id:e.id,hidden:!on})))};
// ---- dossier panel
function show(id){const n=byId[id];if(!n)return;
  let h=`<h2>${esc(n.name)}</h2><div class="k">${esc(n.kind)} · ${esc(n.status)}</div>`;
  const ids=Object.entries(n.ids||{}).map(([k,v])=>k==="openalex"?`<a href="https://openalex.org/${esc(v)}" target="_blank">openalex ${esc(v)}</a>`:k==="orcid"?`<a href="https://orcid.org/${esc(v)}" target="_blank">orcid ${esc(v)}</a>`:`${esc(k)} ${esc(v)}`);
  if(ids.length)h+=`<div class="k">${ids.join(" · ")}</div>`;
  h+="<h3>Facts</h3><ul>"+(D.facts[id]||[]).map(f=>`<li>${esc(f.t)}${f.v!=null?": "+esc(f.v):""}${f.since?` <span class="k">(${esc(f.since)})</span>`:""}${f.to?` → <span class="nav" data-go="${esc(f.to.id)}">${esc(f.to.name)}</span>`:""}
    <div class="src">${f.src.map(s=>`<a href="${esc(s.u)}" target="_blank">${esc(s.s)}</a>`).join(" · ")}</div></li>`).join("")+"</ul>";
  const l=D.linked[id]||[];
  if(l.length)h+="<h3>Linked from</h3><ul>"+l.map(x=>`<li><span class="nav" data-go="${esc(x.id)}">${esc(x.name)}</span> <span class="k">${esc(x.p)}</span></li>`).join("")+"</ul>";
  $("doss").innerHTML=h}
document.addEventListener("click",e=>{const g=e.target.dataset&&e.target.dataset.go;if(g)go(g)});
function go(id){if(!byId[id])return;if(byId[id].kind==="work")$("works").click();net.selectNodes([id]);net.focus(id,{scale:1.1,animation:{duration:600}});show(id)}
net.on("click",p=>{if(p.nodes.length)show(p.nodes[0])});
$("q").onchange=()=>{const v=$("q").value.trim().toLowerCase();if(!v)return;
  const m=D.nodes.find(n=>n.name.toLowerCase()===v)||D.nodes.find(n=>n.name.toLowerCase().includes(v));if(m)go(m.id)};
// ---- agent path
let cur=[],ov=[],badges={};
const tasks=D.tasks;$("task").innerHTML='<option value="">(none)</option>'+tasks.map(t=>`<option value="${esc(t.id)}">${esc(t.question.slice(0,70))}</option>`).join("");
function clearPath(){nodes.update(D.nodes.map(n=>({id:n.id,...base(n),label:base(n).label})));
  edges.update(edges.get().filter(e=>!String(e.id).startsWith("ov")).map(e=>({id:e.id,color:{color:"#3a4756",highlight:"#9ecbff"},width:1,dashes:false})));
  edges.remove(ov);ov=[];badges={};net.redraw()}
function path(taskId,upto){clearPath();cur=D.reads.filter(r=>r.task_id===taskId);
  const t=tasks.find(t=>t.id===taskId);const k=upto==null?cur.length:upto;const vis=cur.slice(0,k);
  let h=t?`<h3>Agent path</h3><div><b>${esc(t.question)}</b></div><ul>`:"";
  cur.forEach((r,i)=>{h+=`<li class="step ${i===k-1?"on":""}" data-i="${i}" style="${i>=k?"opacity:.35":""}"><span class="num">${i+1}</span><span class="nav" data-go="${esc(r.dossier_id)}">${esc(byId[r.dossier_id].name)}</span><div class="why">${esc(r.reason)}</div></li>`});
  $("path").innerHTML=h+(t?"</ul><hr style='border-color:#2a3340'>":"");
  if(!vis.length)return;
  const inP=new Set(vis.map(r=>r.dossier_id));vis.forEach((r,i)=>(badges[r.dossier_id]=badges[r.dossier_id]||[]).push(i+1));
  nodes.update(D.nodes.map(n=>{const b=base(n);return inP.has(n.id)?{id:n.id,...b,color:{background:GAP,border:"#fff"},size:Math.max(b.size,22),borderWidth:4,font:{...b.font,color:"#fff",size:20,strokeWidth:4,strokeColor:"#0f1419"},label:b.label}
    :{id:n.id,color:{background:"#222a33",border:"#2a3340"},font:{color:"#4a5563",size:10,strokeWidth:0}}}));
  edges.update(edges.get().filter(e=>!String(e.id).startsWith("ov")).map(e=>({id:e.id,color:{color:"#1d252e"}})));
  for(let i=1;i<vis.length;i++){const a=vis[i-1].dossier_id,b=vis[i].dossier_id;if(a===b)continue;
    const ex=edges.get().find(e=>(e.from===a&&e.to===b)||(e.from===b&&e.to===a));
    if(ex)edges.update({id:ex.id,color:{color:GAP},width:5,hidden:false});
    else{const id="ov"+i;ov.push(id);edges.add({id,from:a,to:b,dashes:[8,6],width:3,color:{color:GAP},arrows:"to",smooth:{type:"curvedCW",roundness:0.2},title:"agent hop"})}}
  net.redraw()}
net.on("afterDrawing",ctx=>{const ids=Object.keys(badges);if(!ids.length)return;const pos=net.getPositions(ids);
  ids.forEach(id=>{const p=pos[id],r=nodes.get(id).size||20;ctx.beginPath();ctx.arc(p.x+r*0.8,p.y-r*0.8,13,0,6.3);ctx.fillStyle="#e63946";ctx.fill();ctx.lineWidth=2;ctx.strokeStyle="#fff";ctx.stroke();
    ctx.fillStyle="#fff";ctx.font="bold 15px sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(badges[id].join(","),p.x+r*0.8,p.y-r*0.8)})});
$("path").addEventListener("click",e=>{const li=e.target.closest(".step");if(li&&!e.target.dataset.go)go(cur[+li.dataset.i].dossier_id)});
$("task").onchange=()=>{stop();const v=$("task").value;if(v)path(v);else{$("path").innerHTML="";clearPath()}};
let timer=null;function stop(){clearInterval(timer);timer=null}
$("replay").onclick=()=>{const v=$("task").value;if(!v)return;stop();path(v,0);let i=0;
  timer=setInterval(()=>{i++;if(i>cur.length){stop();return}path(v,i);net.focus(cur[i-1].dossier_id,{scale:1.0,animation:{duration:700}});show(cur[i-1].dossier_id)},1100)};
if(tasks.length){$("task").value=tasks[0].id;path(tasks[0].id)}
</script></body></html>"""
