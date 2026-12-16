let view='graph', graph, camera, folded=new Set(), moved=new Map();
function resetGraph(){
 focusId=null;page=0;folded.clear(); moved.clear(); graph=null;
}
for(const tab of el('tabs').children)tab.onclick=()=>{
 resetGraph();view=tab.dataset.view;el('kind').value='';el('query').value='';draw();
};
el('theme').onclick=()=>{
 el('theme').textContent=document.body.classList.toggle('dark')?'☀':'☾';
 draw();
};
el('full').onclick=()=>document.fullscreenElement?document.exitFullscreen():el('tools').closest('article').requestFullscreen();
document.onfullscreenchange=()=>{el('full').textContent=document.fullscreenElement?'Exit full screen':'Full screen';fit()};
el('reset').onclick=()=>{folded.clear();moved.clear();draw()};
el('plus').onclick=()=>zoom(1.25);
el('minus').onclick=()=>zoom(.8);
el('fit').onclick=()=>fit();
el('png').onclick=()=>exportGraph('png');
el('xml').onclick=()=>exportGraph('drawio');

function topology(){
 const nodes=data.rows.map((r,i)=>({...r,id:i+2,ref:r.refs||{},parents:[],depth:0}));
 const index=new Map(), edges=[], seen=new Set();
 const put=(k,n)=>{if(k)index.set(k,n)};
 const names=new Map(),ips=new Map(),networkParents=new Map(),routes=new Map();
 for(const v of data.networks){
  names.set(v.id,v.name);
  for(const s of v.subnets){
   names.set(s.id,s.name);networkParents.set(s.id,v.id);routes.set(s.id,s.target);
   for(const n of s.nodes){
    names.set(n.id,n.name);networkParents.set(n.id,s.id);
    if(n.ip)ips.set(n.ip,ips.has(n.ip)?null:n.id);
   }
  }
 }
 for(const n of nodes){
  const {kind:k,name,links:l}=n;
  n.label=name;
  for(const alias of [name,...(n.ref.aliases||[]),...(['ALB','SNS'].includes(k)?l.slice(0,1):[])]){
   put('resource:'+k+':'+alias,n);
  }
  if(['VPC','Subnet','EC2','NAT','Internet gateway','Transit gateway'].includes(k)){
   put(name,n);n.label=names.get(name)||name;
  }
  if(['ALB','NLB','Gateway LB','Target group','ECS'].includes(k))put(l[0],n);
  if(n.ref.dns)put('dns:'+n.ref.dns,n);
  if(['Aurora','RDS cluster'].includes(k))put('db:'+name,n);
  if(k==='Auto Scaling')put('asg:'+name,n);
  if(k==='EKS')put('eks:'+name,n);
  if(k==='S3')put('bucket:'+name,n);
 }
 function edge(a,b,why,inferred=false){
  if(!a||!b||a===b)return;
  const key=[a.id,b.id,why].join('/');
  if(seen.has(key))return;
  seen.add(key);edges.push({a,b,why,inferred});
  if(why==='Membership')b.parents.push(a);
 }
 for(const n of nodes){
  const {kind:k,links:l,ref:r}=n;
  for(const [kind,key,why] of r.connections||[]){
   if(key)edge(index.get('resource:'+kind+':'+key),n,why);
  }
  const refs=(['Subnet','EC2','NAT'].includes(k)?[networkParents.get(n.name)]:l).map(x=>index.get(x)).filter(Boolean);
  const subnets=refs.filter(x=>x.kind==='Subnet');
  if(['Subnet','Internet gateway','EC2','NAT','ALB','NLB','Gateway LB','RDS','Lambda','ElastiCache','ECS service','Auto Scaling','Target group'].includes(k)){
   const containers=k!=="Subnet"&&subnets.length?subnets:refs.filter(x=>x.kind==='VPC');
   for(const parent of containers)edge(parent,n,'Membership');
  }
  if(k==='Subnet')edge(n,index.get(routes.get(n.name)),'IPv4 default route');
  if(k==='Target group'){
   for(const b of refs)if(['ALB','NLB','Gateway LB'].includes(b.kind)&&!r.targets?.includes(b.links[0]))edge(b,n,'Load balancer');
   for(const id of r.targets||[]){
    if(r.targetType==='ip')edge(n,index.get(ips.get(id)),'IP match',true);
    else edge(n,index.get(id),'Registered target');
   }
  }
  if(['ECS service','Fargate task','Auto Scaling'].includes(k)){
   for(const x of refs){
    if(x.kind==='ECS')edge(x,n,'Cluster');
    if(x.kind==='Target group')edge(x,n,'Target group');
    if(x.kind==='EC2')edge(n,x,'Auto Scaling instance');
   }
  }
  if(k==='EKS')edge(index.get(r.vpc),n,'Membership');
  if(k==='EKS node group'){
   edge(index.get('eks:'+r.cluster),n,'Managed node group');
   for(const asg of r.asgs||[])edge(n,index.get('asg:'+asg),'Auto Scaling group');
   for(const subnet of r.subnets||[])edge(index.get(subnet),n,'Membership');
  }
  if(k==='EKS Fargate profile')edge(index.get('eks:'+l[0]),n,'Profile');
  if(k==='RDS'&&r.cluster)edge(index.get('db:'+r.cluster),n,'DB cluster');
  if(['VPC peering','TGW attachment'].includes(k))for(const x of refs)edge(x,n,k);
  if(k==='CloudFront')for(const host of r.origins||[]){
   const bucket=host?.match(/^(.+)\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com$/i);
   edge(n,index.get('dns:'+host)||(bucket&&index.get('bucket:'+bucket[1])),'Origin DNS match',true);
  }
 }
 const hidden=n=>n.parents.length&&n.parents.every(p=>folded.has(p.id)||hidden(p));
 const visible=nodes.filter(n=>!hidden(n));
 const keep=new Set(visible);
 return {nodes:visible,edges:edges.filter(e=>keep.has(e.a)&&keep.has(e.b))};
}

let focusId=null, page=0;
function navigate(id=null,kind=''){
 focusId=id;page=0;moved.clear();folded.clear();
 el('kind').value=kind;el('query').value='';draw();el('info').parentElement.scrollTop=0;
}
function control(parent,text,callback){
 const b=document.createElement('button');b.textContent=text;b.onclick=callback;parent.append(b);return b;
}
function caption(parent,text,tag='span'){
 const item=document.createElement(tag);item.textContent=text;parent.append(item);return item;
}
function prepare(){
 const all=topology(), list=el('resources'), trail=el('trail');
 list.replaceChildren();trail.replaceChildren();
 const groups=new Map();
 for(const n of all.nodes){
  if(!groups.has(n.kind))groups.set(n.kind,[]);
  groups.get(n.kind).push(n);
 }
 const kind=el('kind').value,q=el('query').value.toLowerCase().trim();
 const results=all.nodes.filter(n=>(!kind||kind===n.kind)&&[n.name,n.kind,...n.links].join(' ').toLowerCase().includes(q));
 const focus=all.nodes.find(n=>n.id===focusId);
 if(['EKS','EKS node group'].includes(focus?.kind||kind))showEks(focus?[focus]:results);
 function entry(n,count,fn){
  const b=control(list,'',fn);
  if(icons[n.kind]){const icon=new Image();icon.src=icons[n.kind];icon.alt='';b.append(icon)}
  caption(b,count?n.kind:n.label);if(count)caption(b,count,'small');
  b.title=count?n.kind:n.name;if(!count&&n===focus)b.className='active';
 }
 if(kind||q){
  const bar=document.createElement('div');bar.className='row';list.append(bar);
  control(bar,'‹ All services',()=>navigate());caption(bar,results.length+' found','small');
  for(const n of results)entry(n,null,()=>navigate(n.id,n.kind));
 }else{
  for(const [k,members] of [...groups].sort(([a],[b])=>a.localeCompare(b)))
   entry(members[0],members.length,()=>navigate(null,k));
 }
 const home=control(trail,'All services',()=>navigate());
 const overview=!focus&&!kind&&!q;
 if(overview){
  home.hidden=true;caption(trail,'Primary connections');caption(trail,'· Select a service to explore individual resources and all direct neighbors.');
 }else{
  caption(trail,'›');caption(trail,focus?.label||kind||'Search results','strong');
 }
 const graph={nodes:[],edges:[],overview};
 if(focus)control(trail,'View '+focus.kind,()=>navigate(null,focus.kind));
 function paginate(items,size){
  const pages=Math.ceil(items.length/size);
  page=Math.max(0,Math.min(page,pages-1));
  if(pages>1){
   caption(trail,(page+1)+' / '+pages).className='push';
   control(trail,'‹ Prev',()=>{page--;moved.clear();draw()}).disabled=!page;
   control(trail,'Next ›',()=>{page++;moved.clear();draw()}).disabled=page===pages-1;
  }
  return items.slice(page*size,(page+1)*size);
 }
 if(focus){
  const links=all.edges.filter(e=>e.a===focus||e.b===focus);
  const peers=new Map();
  for(const e of links){
   const peer=e.a===focus?e.b:e.a;
   if(!peers.has(peer)||!e.inferred)peers.set(peer,e);
  }
  graph.nodes.push(focus);graph.center=focus;
  const visible=paginate([...peers],6);
  for(const [peer,e] of visible){
   graph.nodes.push(peer);graph.edges.push(e);
  }
  if(focus.kind==='EKS node group'){
   const r=focus.ref;
   details({cluster:r.cluster,group:focus.name,AMI:r.ami,'Disk (GiB)':r.disk,
            'Launch template':r.template,'Auto Scaling groups':r.asgs?.join(', '),
            'Subnet IDs':r.subnets?.join(', ')});
  }else resourceDetails(focus);
  el('title').textContent='Resource connections';
  el('counts').textContent=folded.has(focus.id)?'Children collapsed · Select + to expand':focus.kind+' · '+peers.size+(peers.size===1?' direct neighbor':' direct neighbors');
 }else if(overview){
  const index=new Map();
  for(const [k,members] of groups){
   const card={kind:k,label:k,name:k,id:members[0].id,count:members.length};
   index.set(k,card);graph.nodes.push(card);
  }
  const seen=new Set();
  for(const e of [...all.edges].sort((a,b)=>Number(a.inferred)-Number(b.inferred))){
   if(['Membership','IPv4 default route'].includes(e.why))continue;
   const a=index.get(e.a.kind),b=index.get(e.b.kind),key=a.id+'-'+b.id;
   if(a===b||seen.has(key))continue;
   seen.add(key);graph.edges.push({...e,a,b});
  }
  el('title').textContent='Service map';
  el('counts').textContent=all.nodes.length+' resources across '+groups.size+' services · '+data.region;
 }else{
  graph.nodes=paginate(results,16);
  el('title').textContent=kind||'Search results';
  el('counts').textContent=results.length+' resources · Select a card to inspect connections';
 }
 return graph;
}
function layout(){
 const {nodes,edges,center}=graph;
 function place(n,x,y){Object.assign(n,{x,y},moved.get(n.id))}
 if(center){
  const others=nodes.slice(1);
  place(center,0,Math.max(0,(others.length-1)*47));
  others.forEach((n,i)=>place(n,406,i*94));
  return;
 }
 const linked=new Set(edges.flatMap(e=>[e.a,e.b]));
 const independent=nodes.filter(n=>!linked.has(n));
 let y=0;
 if(linked.size){
  // Prefer one primary parent per service in the overview. Keep every
  // relationship available when inspecting individual resources.
  const children=new Map([...linked].map(n=>[n,[]]));
  const parents=new Map();
  graph.edges=edges.filter(({a,b})=>{
   if(parents.has(b))return false;
   for(let p=a;p;p=parents.get(p))if(p===b)return false;
   parents.set(b,a);children.get(a).push(b);return true;
  });
  function depth(n){return 1+Math.max(0,...children.get(n).map(depth))}
  function branch(n,column){
   const next=children.get(n).sort((a,b)=>depth(b)-depth(a));
   const first=y;
   if(!next.length)y+=93;
   for(const child of next)branch(child,column+1);
   place(n,column*246,(first+y-93)/2);
  }
  const roots=[...linked].filter(n=>!parents.has(n)).sort((a,b)=>depth(b)-depth(a));
  for(const root of roots)branch(root,0);
  y-=27;
 }
 if(independent.length&&linked.size){graph.breakY=y+42;y+=76}
 independent.forEach((n,i)=>place(n,(i%4)*246,y+Math.floor(i/4)*94));
}
function svgElement(parent,tag,attrs={},text){
 const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
 for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
 if(text!==undefined)node.textContent=text;
 parent.append(node);return node;
}
function bounds(){
 let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
 for(const n of graph.nodes){
  left=Math.min(left,n.x);right=Math.max(right,n.x+188);
  top=Math.min(top,n.y);bottom=Math.max(bottom,n.y+66);
 }
 if(graph.breakY){left=Math.min(left,0);right=Math.max(right,926);top=Math.min(top,graph.breakY-15);bottom=Math.max(bottom,graph.breakY)}
 return {x:left-25,y:top-25,w:right-left+50,h:bottom-top+50};
}
function position(){
 graph.layer.setAttribute('transform','translate('+camera.x+' '+camera.y+') scale('+camera.scale+')');
}
function fit(){
 if(view!=='graph'||!graph?.nodes.length)return;
 const b=bounds(),w=graph.svg.clientWidth,h=graph.svg.clientHeight;
 const scale=Math.min(w/b.w,h/b.h,1.35);
 camera={scale,x:(w-b.w*scale)/2-b.x*scale,y:(h-b.h*scale)/2-b.y*scale};
 position();
}
function zoom(f,x=graph.svg.clientWidth/2,y=graph.svg.clientHeight/2){
 if(!graph.nodes.length)return;
 const ratio=Math.max(.005,Math.min(5,camera.scale*f))/camera.scale;
 camera.x=x+(camera.x-x)*ratio;camera.y=y+(camera.y-y)*ratio;
 camera.scale*=ratio;position();
}
function updateEdge({a,b,path}){
 if(graph.center&&b===graph.center)[a,b]=[b,a];
 const x=a.x+94,y=a.y+33,u=b.x+94,v=b.y+33,mid=graph.center?x+(u-x)*.34:(x+u)/2;
 path.setAttribute('d','M'+x+' '+y+' H'+mid+' V'+v+' H'+u);
}
function architecture(){
 graph=prepare();layout();
 const {nodes,edges}=graph;
 const dark=document.body.classList.contains('dark');
 el('save').disabled=el('png').disabled=el('xml').disabled=!nodes.length;
 const svg=graph.svg=svgElement(el('canvas'),'svg',{width:'100%',height:'100%','font-family':'Arial, sans-serif'});
 graph.bg=dark?'#142135':'#fafbfe';
 svgElement(svg,'rect',{width:'100%',height:'100%',fill:graph.bg});
 const pattern=svgElement(svgElement(svg,'defs'),'pattern',{id:'dots',width:20,height:20,patternUnits:'userSpaceOnUse'});
 svgElement(pattern,'circle',{cx:1,cy:1,r:.8,fill:dark?'#344663':'#dae0ee'});
 svgElement(svg,'rect',{width:'100%',height:'100%',fill:'url(#dots)'});
 const layer=graph.layer=svgElement(svg,'g');
 if(graph.breakY){
  svgElement(layer,'text',{x:0,y:graph.breakY,fill:dark?'#aec1da':'#687a94','font-size':11,'letter-spacing':1.4,'font-weight':650},'OTHER SERVICES');
  svgElement(layer,'path',{d:'M136 '+(graph.breakY-4)+'h790',stroke:dark?'#445169':'#d8dfed'});
 }
 if(!nodes.length){
  svgElement(layer,'text',{x:22,y:50,fill:'#8698ab'},'No resources found. Check filters or scan results.');return;
 }
 for(const e of edges){
  e.path=svgElement(layer,'path',{stroke:e.inferred?'#d4892e':'#8279dc','stroke-width':1.7,fill:'none','stroke-dasharray':e.inferred?'6 5':'none'});
  svgElement(e.path,'title',{},e.why);updateEdge(e);
  if(graph.center){
   const peer=e.a===graph.center?e.b:e.a;
   e.tag=svgElement(layer,'text',{x:384,y:peer.y+24,'text-anchor':'end','font-size':11,fill:dark?'#acb7db':'#505c84'},e.why);
  }
 }
 let drag;
 for(const n of nodes){
  const g=n.element=svgElement(layer,'g',{class:'node',tabindex:0,role:'button',transform:'translate('+n.x+' '+n.y+')'});
  svgElement(g,'title',{},n.kind+' · '+n.name);
  svgElement(g,'rect',{width:188,height:66,rx:10,fill:dark?'#22354a':'white',stroke:n===graph.center?'#7662e7':dark?'#537087':'#d4dcea','stroke-width':n===graph.center?2:1});
  if(icons[n.kind])svgElement(g,'image',{href:icons[n.kind],width:36,height:36,x:10,y:15});
  const short=(s,len)=>s.length>len?s.slice(0,len-1)+'…':s;
  svgElement(g,'text',{x:54,y:25,fill:dark?'#abbfd7':'#68778e','font-size':12},graph.overview?n.count+(n.count===1?' resource':' resources'):short(n.kind,21));
  svgElement(g,'text',{x:54,y:45,fill:dark?'white':'#19354e','font-weight':600,'font-size':13},short(n.label,16));
  function select(){
   if(graph.overview)navigate(n.count===1?n.id:null,n.kind);
   else if(n!==graph.center)navigate(n.id,n.kind);
   else if(n.kind!=='EKS node group')resourceDetails(n);
  }
  g.onpointerdown=e=>{
   e.stopPropagation();svg.setPointerCapture(e.pointerId);
   drag={n,select,x:e.clientX,y:e.clientY,left:n.x,top:n.y};
  };
  g.onkeydown=e=>{if(e.key==='Enter')select()};
  if(n===graph.center&&['VPC','Subnet'].includes(n.kind)){
   const toggle=svgElement(g,'text',{x:161,y:25,fill:'#129e8b','font-size':22,tabindex:0,role:'button','aria-label':'Toggle '+n.name,style:'cursor:pointer'},folded.has(n.id)?'+':'−');
   toggle.onpointerdown=e=>e.stopPropagation();
   toggle.onclick=()=>{folded.has(n.id)?folded.delete(n.id):folded.add(n.id);draw()};
   toggle.onkeydown=e=>{if(e.key==='Enter'){e.stopPropagation();toggle.onclick()}};
  }
 }
 svg.onpointerdown=e=>{svg.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,left:camera.x,top:camera.y}};
 svg.onpointermove=e=>{
  if(!drag)return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y,n=drag.n;
  if(!drag.moving&&Math.hypot(dx,dy)<4)return;
  drag.moving=true;
  if(!n){camera.x=drag.left+dx;camera.y=drag.top+dy;position();return}
  n.x=drag.left+dx/camera.scale;n.y=drag.top+dy/camera.scale;
  moved.set(n.id,{x:n.x,y:n.y});
  n.element.setAttribute('transform','translate('+n.x+' '+n.y+')');
  for(const edge of edges)if(edge.a===n||edge.b===n){
   updateEdge(edge);
   if(edge.tag&&n!==graph.center){edge.tag.setAttribute('x',n.x-22);edge.tag.setAttribute('y',n.y+24)}
  }
 };
 svg.onlostpointercapture=svg.onpointercancel=()=>drag=null;
 svg.onpointerup=()=>{const d=drag;drag=null;if(d&&!d.moving&&d.select)d.select()};
 svg.onwheel=e=>{e.preventDefault();const r=svg.getBoundingClientRect();zoom(e.deltaY<0?1.12:1/1.12,e.clientX-r.left,e.clientY-r.top)};
 fit();
}
function download(blob,extension){
 const url=URL.createObjectURL(blob),a=document.createElement('a');
 a.download='architecture.'+extension;a.href=url;a.click();
 setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function drawio(b){
 const doc=document.implementation.createDocument(null,'mxfile');
 function add(parent,name,attrs={}){
  const item=doc.createElement(name);
  for(const [key,value] of Object.entries(attrs))item.setAttribute(key,value);
  parent.append(item);return item;
 }
 const diagram=add(doc.documentElement,'diagram',{name:data.region});
 const root=add(add(diagram,'mxGraphModel'),'root');
 add(root,'mxCell',{id:0});add(root,'mxCell',{id:1,parent:0});
 for(const n of graph.nodes){
  const cell=add(root,'mxCell',{id:n.id,parent:1,vertex:1,value:graph.overview?n.kind+' ('+n.count+')':n.kind+'\n'+n.label,
   style:'rounded=1;whiteSpace=wrap;fillColor=#f6fafa;strokeColor=#638393;fontColor=#19354e;'});
  add(cell,'mxGeometry',{x:Math.round(n.x-b.x),y:Math.round(n.y-b.y),width:188,height:66,as:'geometry'});
 }
 graph.edges.forEach((e,i)=>{
  const cell=add(root,'mxCell',{id:'e'+i,parent:1,edge:1,source:e.a.id,target:e.b.id,
   value:e.why,style:'endArrow=none;dashed='+(e.inferred?1:0)+';'});
  add(cell,'mxGeometry',{relative:1,as:'geometry'});
 });
 return new XMLSerializer().serializeToString(doc);
}
async function exportGraph(type){
 const b=bounds();
 if(type==='drawio')return download(new Blob([drawio(b)],{type:'application/xml'}),type);
 const svg=graph.svg.cloneNode(true);
 svg.setAttribute('width',Math.ceil(b.w));svg.setAttribute('height',Math.ceil(b.h));
 svg.querySelector('g').setAttribute('transform','translate('+(-b.x)+' '+(-b.y)+')');
 const blob=new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
 if(type==='svg')return download(blob,type);
 const image=new Image(),url=URL.createObjectURL(blob);
 try{
  image.src=url;await image.decode();
  const canvas=document.createElement('canvas'),scale=Math.min(2,8192/Math.max(b.w,b.h));
  canvas.width=Math.ceil(b.w*scale);canvas.height=Math.ceil(b.h*scale);
  canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
  canvas.toBlob(file=>file?download(file,type):alert('PNG too large. Select fewer resources.'));
 }catch{alert('PNG export failed. Try SVG.')}finally{URL.revokeObjectURL(url)}
}
