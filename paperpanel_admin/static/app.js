"use strict";
const $ = id => document.getElementById(id);
const app = {session: "", tab:"dashboard", status:null, profileData:null, scheduleData:null, alarms:null,
             generation:0, busy:false, connectionError:null, timer:null};
try { app.session=sessionStorage.getItem("paperpanel-admin-session")||""; } catch (_) {}
function node(tag, attrs={}, ...children) {
  const x=document.createElement(tag);
  for(const [key,value] of Object.entries(attrs)){
    if(value===undefined||value===null||value===false)continue;
    if(key==="class")x.className=value;
    else if(key==="click")x.addEventListener("click",value);
    else if(key==="submit")x.addEventListener("submit",value);
    else if(key==="change")x.addEventListener("change",value);
    else if(key==="text")x.textContent=value;
    else if(key==="value")x.value=value;
    else if(key==="checked"||key==="disabled"||key==="required")x[key]=!!value;
    else x.setAttribute(key,value===true?"":String(value));
  }
  for(const child of children.flat(Infinity))if(child!==null&&child!==undefined&&child!==false)x.append(child instanceof Node?child:document.createTextNode(String(child)));
  return x;
}
const el=(tag,cls,...kids)=>node(tag,{class:cls},...kids);
const button=(label,fn,cls="",disabled=false)=>node("button",{type:"button",class:cls,click:fn,disabled},label);
const pill=(label,cls="neutral")=>el("span","pill "+cls,label);
const card=(...kids)=>el("article","card",...kids);
const row=(...kids)=>el("div","line",...kids);
const label=(title,field)=>el("label","",title,field);
const input=(name,value="",properties={})=>node("input",{name,value,...properties});
const check=(name,title,checked=false)=>el("label","check",node("input",{type:"checkbox",name,checked}),title);
function select(name,choices,value){
  const n=node("select",{name});
  for(const [v,title] of choices)n.append(node("option",{value:v},title));
  n.value=value;return n;
}
function form(fn,...kids){
  return node("form",{submit:async e=>{
    e.preventDefault();
    if(app.busy)return;
    const data=new FormData(e.currentTarget);
    const submit=e.submitter;
    if(submit)submit.disabled=true;
    try{await fn(data,e.currentTarget);}catch(err){notice(err.message,"error");}finally{if(submit)submit.disabled=false;}
  }},kids);
}
const submit=(text="Opslaan")=>node("button",{type:"submit",class:"primary"},text);
function notice(message,type=""){
  const n=$("notice");n.hidden=!message;n.textContent=message||"";n.className="notice "+type;
}
function connection(label,type){$("connection").textContent=label;$("connection").className="pill "+type;}
function remember(session){
  app.session=session;
  try {if(session)sessionStorage.setItem("paperpanel-admin-session",session);else sessionStorage.removeItem("paperpanel-admin-session");}catch(_){}
}
async function request(path,body,allowLogin=false){
  const headers={"X-PaperPanel-Admin":"1","Accept":"application/json"};
  if(app.session)headers["X-PaperPanel-Session"]=app.session;
  if(body!==undefined)headers["Content-Type"]="application/json";
  const response=await fetch("./api/"+path,{method:body===undefined?"GET":"POST",headers,cache:"no-store",credentials:"same-origin",redirect:"error",...(body===undefined?{}:{body:JSON.stringify(body)})});
  let result;
  try{result=await response.json();}catch(_){throw new Error("Onverwacht antwoord van PaperPanel.");}
  if(!response.ok){
    if(response.status===401&&!allowLogin)lockLocal("Sessie verlopen. Ontgrendel opnieuw.");
    const err=new Error(result.error||("HTTP "+response.status));err.code=response.status;throw err;
  }
  return result;
}
function lockLocal(message="Vul het afzonderlijke beheerderswachtwoord uit de appconfiguratie in."){
  app.generation++;remember("");clearInterval(app.timer);app.timer=null;
  app.status=app.profileData=app.scheduleData=app.alarms=null;
  $("application").hidden=true;$("login").hidden=false;$("login-form").hidden=false;
  $("lock").hidden=true;$("display-link").hidden=true;$("display-link").removeAttribute("href");
  $("setup-message").textContent=message;
  $("page").replaceChildren();notice("");connection("Vergrendeld","neutral");
}
async function unlock(){
  const info=await request("info");
  $("app-version").textContent=info.version||"0.1.2";
  const address=new URL(info.music_url);
  if(address.protocol==="http:"||address.protocol==="https:"){$("display-link").href=address.href;$("display-link").hidden=false;}
  $("login").hidden=true;$("application").hidden=false;$("lock").hidden=false;
  connection("Manager verbinden…","neutral");
  await showTab("dashboard");
  clearInterval(app.timer);app.timer=setInterval(async ()=>{
    if(app.tab==="dashboard"&&!app.busy&&!$("application").hidden&&!document.hidden)await refreshStatus(false);
  },5000);
}
async function boot(){
  try{
    const setup=await request("setup");$("app-version").textContent=setup.version;
    if(app.session){try{await unlock();return;}catch(err){lockLocal(err.message);}}
    else lockLocal();
  }catch(err){
    $("login-form").hidden=true;$("setup-message").textContent=err.message;
    connection("Configuratie nodig","warn");
  }
}
$("login-form").addEventListener("submit",async e=>{
  e.preventDefault();const password=e.currentTarget.elements.password;const submit=e.submitter;
  submit.disabled=true;
  try{
    const result=await request("login",{password:password.value},true);password.value="";
    remember(result.session);await unlock();
  }catch(err){$("setup-message").textContent=err.message;}finally{password.value="";submit.disabled=false;}
});
$("lock").addEventListener("click",async()=>{try{await request("logout",{});}catch(_){}finally{lockLocal();}});
$("navigation").addEventListener("click",e=>{const target=e.target.closest("button[data-tab]");if(target)showTab(target.dataset.tab);});
function intro(title,description,refresh){
 return el("div","page-intro",el("div","section-heading",el("div","",el("h2","",title),el("p","muted",description)),refresh?button("Vernieuwen",refresh,"quiet"):null));
}
function loading(){return card(el("div","empty","Gegevens laden…"));}
function renderError(err){return card(el("h3","","Kan gegevens niet laden"),el("p","muted wrap",err.message),button("Opnieuw",()=>showTab(app.tab),"quiet"));}
async function showTab(tab){
  if(app.busy)return;
  app.tab=tab;const generation=++app.generation;notice("");
  for(const btn of $("navigation").querySelectorAll("button")){if(btn.dataset.tab===tab)btn.setAttribute("aria-current","page");else btn.removeAttribute("aria-current");}
  const page=$("page");page.replaceChildren(loading());
  try{
    if(tab==="dashboard"){
      const data=await request("status");if(generation!==app.generation)return;
      app.status=data;setConnection(data);page.replaceChildren(renderDashboard(data));
    }else if(tab==="profiles"){
      const data=await request("profiles");
      if(generation!==app.generation)return;
      try{data.entities=(await request("entities")).entities||[];}catch(err){data.entityError=err.message;data.entities=[];}
      if(generation!==app.generation)return;app.profileData=data;page.replaceChildren(renderProfiles(data));
    }else if(tab==="quiet"||tab==="sources"){
      const data=await request("schedules");if(generation!==app.generation)return;app.scheduleData=data;
      page.replaceChildren(tab==="quiet"?renderQuiet(data):renderSources(data));
    }else if(tab==="alarms"){
      const [alarms,profiles]=await Promise.all([request("alarms"),request("profiles")]);
      if(generation!==app.generation)return;app.alarms=alarms;page.replaceChildren(renderAlarms(alarms,profiles));
    }
  }catch(err){
    if(generation!==app.generation||$("application").hidden)return;
    if(tab==="dashboard")connection("Manager offline","bad");
    if(tab==="alarms"&&err.code===404)page.replaceChildren(intro("Wekkers","Overzicht van opgeslagen wekkers."),card(el("h3","","Manager 0.1.3 vereist"),el("p","muted","Werk Manager op de NUC bij om dit alleen-lezen overzicht te gebruiken. Wekkers instellen kan op de bestaande muziekinterface."),displayLink()));
    else page.replaceChildren(renderError(err));
  }
}
function setConnection(s){connection(s.healthy?"Music online":"Manager online",s.healthy?"good":"warn");}
async function refreshStatus(notify=false){
  const generation=app.generation;
  try{
    const data=await request("status");if(generation!==app.generation||app.tab!=="dashboard"||app.busy||$("application").hidden)return;
    app.status=data;setConnection(data);$("page").replaceChildren(renderDashboard(data));
    if(notify)notice("Status bijgewerkt.");
  }catch(err){if(generation===app.generation){connection("Manager offline","bad");if(notify)notice(err.message,"error");}}
}
function metric(title,value,badge){return el("article","card metric",el("p","",title),el("div","value",value||"Onbekend"),badge);}
function versionNewer(a,b){if(!/^\d+\.\d+\.\d+$/.test(a||"")||!/^\d+\.\d+\.\d+$/.test(b||""))return false;const x=a.split(".").map(Number),y=b.split(".").map(Number);for(let i=0;i<3;i++){if(x[i]!==y[i])return x[i]>y[i];}return false;}
function renderDashboard(s){
  const running=s.job&&s.job.state==="running", newer=versionNewer(s.latest_version,s.installed_version);
  const state=s.healthy?"Actief":s.service==="active"?"Niet bereikbaar":s.service==="inactive"?"Gestopt":s.service||"Onbekend";
  const ops=el("div","actions",button("Start",()=>operation("start"),"",running||s.service==="active"),
    button("Herstart",()=>operation("restart"),"",running),button("Stop",()=>operation("stop"),"danger",running||s.service!=="active"));
  const events=(s.events||[]).slice();
  return el("div","",intro("Overzicht","Beheer de muziekserver en controleer de status.",()=>refreshStatus(true)),
    el("div","metric-grid",metric("Muziekserver",state,pill(s.healthy?"Online":"Niet online",s.healthy?"good":"warn")),
      metric("Music-versie",s.installed_version,newer?pill("Update beschikbaar","warn"):pill(s.latest_version?"Up-to-date":"Niet gecontroleerd")),
      metric("Manager-versie",s.manager_version,pill("TLS-verbinding","good"))),
    el("div","two-col",
      el("div","stack",
        card(el("div","section-heading",el("h3","","Service"),running?pill("Bezig","warn"):null),ops,
          el("p","small muted","Stop/herstart beïnvloedt bediening en geplande wekkers. Doe dit niet terwijl een wekker actief is.")),
        card(el("div","section-heading",el("h3","","Software-update"),pill(s.release_error?"Controle mislukt":newer?"Nieuwe versie":s.latest_version?"Actueel":"Onbekend",s.release_error||newer?"warn":"neutral")),
          el("div","item",el("div","",el("p","","Geïnstalleerd"),el("strong","",s.installed_version||"–")),el("div","",el("p","","Nieuwste versie"),el("strong","",s.latest_version||"–"))),
          s.release_error?el("p","small muted",s.release_error):null,
          el("div","actions",button("Zoek updates",()=>operation("check"),"",running),button("Installeer "+(newer?s.latest_version:"update"),()=>operation("update",s.latest_version),"primary",running||!newer)),
          s.release_notes?el("details","",el("summary","","Changelog"),el("pre","",s.release_notes)):null)),
      card(el("div","section-heading",el("h3","","Laatste activiteiten"),s.job?pill(s.job.state||"onbekend",s.job.state==="error"?"bad":s.job.state==="running"?"warn":"neutral"):null),
        s.job?el("p","muted",s.job.action||"Geen taak"," · ",s.job.message||""):null,
        events.length?events.map(ev=>el("div","item",el("div","",el("strong","",ev.action||"Taak"),el("p","small muted",ev.message||"")),pill(ev.state||"–",ev.state==="error"?"bad":ev.state==="success"?"good":"neutral"))):el("p","empty","Nog geen activiteiten."))));
}
async function operation(action,version){
  if(app.busy)return;
  if(["restart","stop","update"].includes(action)&&!window.confirm("Music "+(action==="restart"?"herstarten":action==="stop"?"stoppen":"bijwerken naar "+version)+"? Controleer of er geen wekker actief of bijna gepland is."))return;
  app.busy=true;
  try{await request("action",action==="update"?{action,version}:{action});notice("Opdracht verstuurd. De Manager voert deze uit.");}
  catch(err){notice(err.message,"error");}
  finally{app.busy=false;await refreshStatus(false);}
}
const profileLabels=p=>new Map((p.profiles||[]).map(x=>[x.id,x.name]));
function speakerInput(name,value=""){return input(name,value,{required:true,pattern:"media_player\\.[a-z0-9_]+",placeholder:"media_player.naam"});}
function idInput(name,value=""){return input(name,value,{required:true,pattern:"[a-z0-9][a-z0-9_-]{0,31}",maxlength:32,placeholder:"unieke_id"});}
const pinInput=()=>input("pin","",{type:"password",autocomplete:"new-password",pattern:"[0-9]{4,8}",maxlength:8,inputmode:"numeric",placeholder:"4–8 cijfers"});
const maxVolume=value=>input("max_volume",value,{type:"number",min:0,max:100,step:1,required:true});
async function saveProfile(data){
  if(app.busy)return;app.busy=true;
  try{await request("profiles",data);app.busy=false;await showTab("profiles");notice("Opgeslagen. Herstart Music wanneer er geen wekker actief is om profielwijzigingen toe te passen.","warn");}
  catch(err){notice(data.action==="rebind_spotify"?"HA-koppeling niet bevestigd. Vernieuw de profielen, controleer het account en probeer opnieuw. "+err.message:err.message,"error");}finally{app.busy=false;}
}
function entityChoices(data, spotify){
  const entries=(data.entities||[]).slice();
  entries.sort((a,b)=>Number(spotify?!a.spotify:a.spotify)-Number(spotify?!b.spotify:b.spotify)||a.name.localeCompare(b.name));
  return entries;
}
function entityField(name,data,spotify,exclude=[]){
  const entries=entityChoices(data,spotify).filter(x=>!exclude.includes(x.id)&&(spotify||!x.spotify));
  const options=entries.map(e=>[e.id,e.name+(e.state==="unavailable"?" (niet beschikbaar)":"")+" · "+e.id]);
  const field=select(name,[["",spotify?"Kies Spotify-account":"Kies een speaker"],...options,["manual","Handmatig invullen…"]],"");
  field.required=true;
  const manual=speakerInput(name);
  manual.required=false;manual.disabled=true;manual.hidden=true;
  field.addEventListener("change",()=>{
    const active=field.value==="manual";manual.hidden=!active;manual.disabled=!active;manual.required=active;
    field.name=active?name+"_choice":name;
  });
  return {field,manual,element:el("div","stack",field,manual),value:()=>field.value==="manual"?manual.value:field.value};
}
function outputFields(data,account,defaultName=false,excluded=[]){
  const player=entityField("player",data,false,excluded);
  const connect=select("source_choice",[["","Kies Spotify Connect-speaker"],["manual","Handmatig invullen…"]],"");
  const source=input("spotify_source","",{required:true,maxlength:200,placeholder:"Naam zoals in Spotify"});
  source.disabled=true;source.hidden=true;source.required=false;
  const name=input("name","",{required:true,maxlength:40});
  const help=el("p","small muted","Dit is de apparaatnaam in Spotify Connect, niet de entiteits-ID in HA.");
  function update(){
    const entity=(data.entities||[]).find(x=>x.id===player.value());
    const accountEntity=(data.entities||[]).find(x=>x.id===account());
    const sources=accountEntity?.sources||[];
    const previous=connect.value;
    connect.replaceChildren(node("option",{value:""},"Kies Spotify Connect-speaker"),...sources.map(v=>node("option",{value:v},v)),node("option",{value:"manual"},"Handmatig invullen…"));
    const matches=sources.filter(x=>entity&&x.trim().toLowerCase()===entity.name.trim().toLowerCase());
    connect.value=matches.length===1?matches[0]:sources.includes(previous)?previous:!sources.length?"manual":"";
    syncSource();
    if(defaultName&&entity)name.value=entity.name.slice(0,40);
  }
  function syncSource(){
    const manual=connect.value==="manual";
    source.disabled=!manual;source.hidden=!manual;source.required=manual;
    connect.required=true;
  }
  connect.addEventListener("change",syncSource);
  player.field.addEventListener("change",update);
  player.manual.addEventListener("change",update);
  update();
  return {player,connect,source,name,update,
    value:()=>connect.value==="manual"?source.value:connect.value,
    fields:[label("Fysieke speaker in Home Assistant",player.element),label("Spotify Connect-uitgang",el("div","stack",connect,source)),help]};
}
function spotifyPanel(data,p){
  const profile=p.spotify||{};
  const fallback=(data.profiles||[]).map(x=>x.spotify?.client_id||"").find(Boolean)||"";
  const area=el("div","stack");
  const link=profile.linked?"Opnieuw koppelen":"Spotify koppelen";
  const status=el("p","small muted",profile.linked?(profile.name?"Gekoppeld aan "+profile.name:"Gekoppeld; accountnaam nog niet opgeslagen"):"Web API nog niet gekoppeld");
  function initial(){
    area.replaceChildren(status,form(async f=>{
      const result=await request("spotify",{action:"begin",profile:p.id,client_id:f.get("client_id")});
      const url=new URL(result.url);
      if(url.origin!=="https://accounts.spotify.com"||url.pathname!=="/authorize")throw new Error("Onverwachte Spotify-link.");
      exchange(result.flow,url.href);
    },label("Spotify Client ID",input("client_id",profile.client_id||fallback,{required:true,maxlength:32,pattern:"[a-fA-F0-9]{32}"})),
      el("p","small muted","Gebruik je Spotify Developer-app. De redirect-URI moet geregistreerd zijn:"),
      el("code","","http://127.0.0.1:8766/callback"),
      node("a",{href:"https://developer.spotify.com/dashboard",target:"_blank",rel:"noopener noreferrer"},"Spotify Developer Dashboard"),submit(link)));
  }
  async function cancel(flow){
    try{await request("spotify",{action:"cancel",profile:p.id,flow});}catch(_){}
    initial();
  }
  function exchange(flow,url){
    area.replaceChildren(el("p","","Open Spotify in een nieuw tabblad, log in met het juiste account en geef toestemming."),
      node("a",{href:url,target:"_blank",rel:"noopener noreferrer",class:"spotify-link"},"Open Spotify →"),
      el("p","small muted","Na toestemming wordt 127.0.0.1 geopend. Een verbindingsfout is normaal: kopieer de volledige URL uit de adresbalk en plak die hieronder. Laat dit Admin-tabblad open."),
      form(async f=>{
        try{
          const result=await request("spotify",{action:"exchange",profile:p.id,flow,callback:f.get("callback")});
          confirmAccount(flow,result.account);
        }catch(err){
          notice("Koppeling mislukt. Controleer de redirect-URL, Spotify-toegang en het gekozen account. Start de koppeling opnieuw. "+err.message,"error");
          initial();
        }
      },label("Volledige terugkeer-URL",input("callback","",{required:true,maxlength:4096,autocomplete:"off",placeholder:"http://127.0.0.1:8766/callback?code=…"})),submit("Account controleren")),
      button("Annuleren",()=>cancel(flow)));
  }
  function confirmAccount(flow,account){
    const confirmButton=button("Dit is het juiste account · opslaan",async()=>{
      confirmButton.disabled=true;
      try{
        const result=await request("spotify",{action:"confirm",profile:p.id,flow});
        if(result.error_code==="stop_music"){
          notice("Stop Music eerst via de knop hieronder. Controleer of geen wekker actief of bijna gepland is.","warn");return;
        }
        await showTab("profiles");notice("Spotify-account gekoppeld. Start Music wanneer je klaar bent.");
      }catch(err){notice(err.message,"error");}finally{confirmButton.disabled=false;}
    },"primary");
    area.replaceChildren(el("h3","","Bevestig Spotify-account"),el("p","","Spotify: "+account.name),el("p","small muted","HA-account: "+p.spotify_player+" · profiel: "+p.name),
      el("p","small muted","Controleer dat dit hetzelfde Spotify-account is als in Home Assistant. Stop Music vóór het opslaan om oude tokens niet te overschrijven."),
      button("Stop Music",async()=>{
        if(!confirm("Music stoppen? Controleer of er geen wekker actief of bijna gepland is."))return;
        try{await request("action",{action:"stop"});notice("Stopopdracht verstuurd. Wacht enkele seconden en sla het account op.");}catch(err){notice(err.message,"error");}
      },"danger"),confirmButton,button("Annuleren",()=>cancel(flow)));
  }
  initial();
  return el("details","",el("summary","","Spotify Web API · "+(profile.linked?"gekoppeld":"niet gekoppeld")),area);
}
function spotifyEntityPanel(data,p){
  const entities=Array.isArray(data.entities)?data.entities:[], known=Array.isArray(data.entities)&&!data.entityError;
  const current=known?entities.find(e=>e.id===p.spotify_player):null;
  const missing=known&&!current;
  const status=missing?pill("HA-entiteit ontbreekt","bad"):!known?pill("Niet gecontroleerd","neutral"):["unknown","unavailable"].includes(current.state)?pill("Niet beschikbaar","warn"):pill("HA-entiteit gevonden","good");
  const description=el("div","stack",el("code","wrap",p.spotify_player),el("div","line",status));
  if(!p.spotify_rebind)return el("div","stack",description,el("p","small muted","Music 0.3.7 of nieuwer vereist om de HA-entiteit te wijzigen."));
  if(!known)return el("div","stack",description,el("p","small muted","Vernieuw de HA-entiteiten om de koppeling te wijzigen."));
  const assigned=new Set((data.profiles||[]).map(x=>x.spotify_player));
  const speakers=new Set((data.profiles||[]).flatMap(x=>(x.speakers||[]).map(y=>y.player)));
  const choices=entities.filter(x=>x.spotify&&!assigned.has(x.id)&&!speakers.has(x.id));
  const details=node("details",{open:missing},el("summary","","HA Spotify-entiteit wijzigen"));
  if(!choices.length){
    details.append(el("p","small muted","Geen andere vrije Spotify-entiteiten gevonden in HA. Vernieuw nadat het juiste account in Home Assistant beschikbaar is."));
  }else{
    const field=select("spotify_player",[["","Kies het bestaande Spotify-account"],...choices.map(e=>[e.id,e.name+" · "+e.id+(["unavailable","unknown"].includes(e.state)?" (niet beschikbaar)":"")])],"");
    field.required=true;
    const verified=node("input",{type:"checkbox",name:"confirm_same_account",required:true});
    const sameName=p.spotify?.name?(" ("+p.spotify.name+")"):"";
    details.append(form(async f=>{
      if(!f.has("confirm_same_account")||!choices.some(e=>e.id===f.get("spotify_player"))){
        throw new Error("Kies een geldige HA-entiteit en bevestig hetzelfde Spotify-account.");
      }
      await saveProfile({action:"rebind_spotify",profile:p.id,previous:p.spotify_player,spotify_player:f.get("spotify_player"),confirm_same_account:true});
    },el("p","small muted","Alleen voor een gewijzigde HA-entiteit van hetzelfde Spotify-account. De Web API-koppeling, toegestane speakers en wekkers blijven behouden."),
      label("Nieuwe HA-entiteit",field),el("label","check",verified,"Dit is hetzelfde Spotify-account"+sameName+"."),
      el("p","small muted","Music moet na het opslaan handmatig worden herstart. Er wordt niets automatisch afgespeeld."),
      submit("HA-koppeling herstellen")));
  }
  return el("div","stack",description,details);
}
function renderProfiles(data){
  const profiles=data.profiles||[];
  const items=profiles.map(p=>{
    const edit=form(async f=>saveProfile({action:"edit_profile",profile:p.id,name:f.get("name"),max_volume:Number(f.get("max_volume")),pin:f.get("pin")||"",remove_pin:f.has("remove_pin")}),
      el("div","form-grid",label("Profielnaam",input("name",p.name,{required:true,maxlength:40})),label("Maximaal volume (%)",maxVolume(p.max_volume))),
      label("Nieuwe pincode (optioneel)",pinInput()),check("remove_pin","Bestaande pincode verwijderen"),submit());
    const fields=outputFields(data,()=>p.spotify_player,true,(p.speakers||[]).map(s=>s.player));
    const addSpeaker=form(async f=>saveProfile({action:"add_speaker",profile:p.id,name:fields.name.value,player:fields.player.value(),spotify_source:fields.value()}),
      ...fields.fields,label("Weergavenaam",fields.name),submit("Speaker toevoegen"));
    const accountName=(data.entities||[]).find(e=>e.id===p.spotify_player)?.name||p.spotify?.name||"Spotify-account";
    return card(el("div","section-heading",el("div","",el("h3","",p.name),el("p","small muted",accountName)),pill(p.pin?"PIN actief":"Geen PIN",p.pin?"good":"neutral")),
      el("p","small muted","Maximaal volume · "+p.max_volume+"%"),
      spotifyEntityPanel(data,p),
      spotifyPanel(data,p),el("div","rule"),el("h3","","Toegestane speakers"),
      (p.speakers||[]).map(sp=>el("div","item",el("div","",el("strong","",sp.name),el("p","small muted",sp.player)),sp.id==="default"?pill("Standaard"):button("Verwijderen",()=>{if(confirm("Toegang tot "+sp.name+" verwijderen? Wekkers of broninstellingen kunnen dit blokkeren."))saveProfile({action:"remove_speaker",profile:p.id,id:sp.id});},"danger"))),
      el("details","",el("summary","","Naam, volume en pincode wijzigen"),edit),
      el("details","",el("summary","","Extra speaker toestaan"),addSpeaker));
  });
  const account=entityField("spotify_player",data,true,profiles.map(p=>p.spotify_player));
  const fields=outputFields(data,account.value);
  const profileName=input("name","",{required:true,maxlength:40});
  account.field.addEventListener("change",()=>{
    const match=(data.entities||[]).find(e=>e.id===account.value());
    if(!profileName.value&&match)profileName.value=match.name.replace(/^Spotify\s*/i,"").slice(0,40);
    fields.update();
  });
  account.manual.addEventListener("change",fields.update);
  const add=form(async f=>saveProfile({action:"add_profile",name:profileName.value,spotify_player:account.value(),player:fields.player.value(),spotify_source:fields.value(),max_volume:Number(f.get("max_volume")),pin:f.get("pin")||""}),
    label("Spotify-account in Home Assistant",account.element),label("Profielnaam",profileName),...fields.fields,
    el("div","form-grid",label("Maximaal volume (%)",maxVolume(100)),label("Pincode (optioneel)",pinInput())),submit("Profiel toevoegen"));
  return el("div","",intro("Profielen","Accounts, toegang en volumelimieten per profiel.",()=>showTab("profiles")),
    data.entityError?card(el("p","small muted","HA-entiteiten konden niet worden opgehaald. Handmatig invullen blijft mogelijk. "+data.entityError)):null,
    el("div","two-col",el("div","stack",items.length?items:el("div","empty","Geen profielen.")),
      el("div","stack",card(el("h3","","Nieuw profiel"),el("p","small muted","Kies eerst een bestaand Spotify-account uit HA. Koppel daarna de Web API vanuit het nieuwe profiel."),el("div","rule"),add))));
}
function slots(value){return String(value||"").split(/[\n,]+/).map(x=>x.trim()).filter(Boolean);}
function clone(x){return JSON.parse(JSON.stringify(x));}
async function saveSchedule(change){
  if(app.busy)return;app.busy=true;
  try{
    // Do not knowingly overwrite settings changed by another admin since this page loaded.
    const fresh=await request("schedules");
    if(JSON.stringify(fresh.settings)!==JSON.stringify(app.scheduleData.settings)){app.busy=false;await showTab(app.tab);notice("De instellingen zijn intussen gewijzigd. Controleer de nieuwe gegevens en probeer opnieuw.","warn");return;}
    const next=clone(fresh.settings);change(next);await request("schedules",next);
    app.busy=false;await showTab(app.tab);notice("Instellingen opgeslagen.");
  }catch(err){notice(err.message,"error");}finally{app.busy=false;}
}
function renderQuiet(data){
  const s=data.settings, profiles=data.profiles||[], outputs=data.speakers||[];
  const timezone=form(async f=>saveSchedule(n=>{n.timezone=f.get("timezone");}),label("Tijdzone (IANA)",input("timezone",s.timezone,{required:true,placeholder:"Europe/Amsterdam"})),submit());
  const profileCards=profiles.map(p=>{
    const rule=s.profiles[p.id]||{role:"child",quiet:["20:30-07:00"],override:false};
    return card(el("div","section-heading",el("h3","",p.name),pill(rule.role==="parent"?"Ouder":"Kind")),
      form(async f=>saveSchedule(n=>{n.profiles[p.id]={role:f.get("role"),quiet:slots(f.get("quiet")),override:f.has("override")};}),
        label("Rol",select("role",[["child","Kind"],["parent","Ouder"]],rule.role)),
        label("Stille uren",input("quiet",rule.quiet.join(", "),{placeholder:"20:30-07:00"})),
        check("override","Ouder mag beschermde speakers gebruiken",rule.override),
        el("p","small muted",p.pin?"Override geldt alleen voor ouderprofielen en is opt-in.":"Voor een ouder-override is eerst een pincode nodig."),submit()));
  });
  const speakerCards=outputs.map(([id,name])=>{
    const existing=s.protected_speakers[id]||[];
    return card(el("div","section-heading",el("div","",el("h3","",name),el("code","",id)),pill(existing.length?"Beschermd":"Niet beschermd",existing.length?"good":"neutral")),
      form(async f=>saveSchedule(n=>{if(f.has("enabled"))n.protected_speakers[id]=slots(f.get("quiet"));else delete n.protected_speakers[id];}),
      check("enabled","Bescherm deze speaker",!!existing.length),
      label("Stille uren",input("quiet",existing.join(", ")||"20:30-07:00",{placeholder:"20:30-07:00"})),submit()));
  });
  return el("div","",intro("Stille uren","Per profiel én per fysieke speaker. Meerdere tijdsloten scheiden met komma’s.",()=>showTab("quiet")),
    el("div","two-col",el("div","stack",card(el("h3","","Tijdzone"),timezone),el("h3","","Profielregels"),profileCards),
      el("div","stack",el("h3","","Speakerbescherming"),speakerCards.length?speakerCards:card(el("p","muted","Geen speakers geconfigureerd.")))));
}
const kinds=[["radio","Radio Browser"],["preset","WiiM / Audio Pro preset (TuneIn)"],["local","Lokale media / ambient"],["assistant","Music Assistant / Navidrome"]];
const kindTitle=kind=>new Map(kinds).get(kind)||kind;
const examples={radio:"media-source://radio_browser/<UUID>",preset:"1",local:"media-source://media_source/local/paperpanel/rain.wav",assistant:"media_player.<MA_entiteit>|<provider>://playlist/<ID>"};
function checks(title,name,options,selected){return el("fieldset","fieldset",el("legend","",title),options.map(([id,title])=>el("label","check",node("input",{type:"checkbox",name,value:id,checked:selected.includes(id)}),title)));}
function sourceForm(data,existing){
  const kind=select("kind",kinds,existing?.kind||"radio");
  const content=input("content_id",existing?.content_id||"",{required:true,maxlength:500,placeholder:examples[kind.value]});
  const help=el("p","small muted",examples[kind.value]);
  kind.addEventListener("change",()=>{content.placeholder=examples[kind.value];help.textContent=examples[kind.value];});
  const id=existing?input("id",existing.id,{readonly:true}):idInput("id");
  return form(async f=>{
    const source={id:f.get("id"),title:f.get("title"),kind:f.get("kind"),content_id:f.get("content_id"),profiles:f.getAll("profiles"),speakers:f.getAll("speakers")};
    if(!source.profiles.length||!source.speakers.length){notice("Kies ten minste één profiel en één speaker.","error");return;}
    await saveSchedule(n=>{
      n.sources=n.sources||[];
      if(existing)n.sources=n.sources.map(s=>s.id===source.id?source:s);else n.sources.push(source);
    });
  },el("div","form-grid",label("Bron-ID",id),label("Naam",input("title",existing?.title||"",{required:true,maxlength:80}))),
    label("Type",kind),label("Media-ID of presetnummer",content),help,
    checks("Toegestane profielen","profiles",(data.profiles||[]).map(p=>[p.id,p.name]),existing?.profiles||[]),
    checks("Toegestane fysieke speakers","speakers",data.speakers||[],existing?.speakers||[]),submit(existing?"Wijzigingen opslaan":"Bron toevoegen"));
}
function renderSources(data){
  const sources=data.settings.sources||[], names=profileLabels(data), speakers=new Map(data.speakers||[]);
  const list=sources.map(s=>card(el("div","section-heading",el("h3","",s.title),el("span","source-kind",kindTitle(s.kind))),
    el("code","",s.content_id),el("p","small muted","Profielen: ",s.profiles.map(p=>names.get(p)||p).join(", ")),el("p","small muted","Speakers: ",s.speakers.map(p=>speakers.get(p)||p).join(", ")),
    el("details","",el("summary","","Wijzigen"),sourceForm(data,s)),
    button("Bron verwijderen",()=>{if(confirm("Bron verwijderen? Wekkers die deze bron gebruiken starten daarna niet."))saveSchedule(n=>{n.sources=(n.sources||[]).filter(x=>x.id!==s.id);});},"danger")));
  return el("div","",intro("Mediabronnen","Bepaal welke extra bronnen in de bibliotheek van elk profiel zichtbaar zijn.",()=>showTab("sources")),
    el("div","two-col",el("div","stack",list.length?list:card(el("p","empty","Nog geen extra bronnen."))),
      card(el("h3","","Nieuwe bron"),el("p","small muted","Music Assistant-playlists zijn alleen voor handmatig afspelen. Test radio en lokale audio overdag op de fysieke speaker."),el("div","rule"),sourceForm(data,null))));
}
function displayLink(){
  const url=$("display-link").getAttribute("href");
  return url?node("a",{href:url,target:"_blank",rel:"noopener noreferrer"},"Muziekdisplay openen ↗"):null;
}
function renderAlarms(data,profiles){
  const map=new Map((profiles.profiles||[]).map(p=>[p.id,p]));
  const days=["ma","di","wo","do","vr","za","zo"];
  const items=(data.alarms||[]).map(a=>{
    const profile=map.get(a.profile), sp=(profile?.speakers||[]).find(x=>x.id===a.speaker);
    const when=a.repeat===false?(a.date||"Eenmalig"):"Herhaald · "+(a.days||[]).map(i=>days[i]).filter(Boolean).join(" ");
    return card(el("div","section-heading",el("div","",el("div","big-time",a.time||"–"),el("h3","",a.name||"Wekker")),pill(a.enabled?"Ingeschakeld":"Uit",a.enabled?"good":"neutral")),
      el("p","",when),el("p","small muted",(profile?.name||a.profile)+" · "+(sp?.name||a.speaker)),
      el("div","rule"),el("p","small","Volume "+a.volume+"% · opbouw "+a.ramp+" min · snooze "+a.snooze+" min"),
      a.result?el("p","small muted","Laatste resultaat: ",a.result):null);
  });
  return el("div","",intro("Wekkers","Alle opgeslagen wekkers. Alleen-lezen; actueel afspelen wordt hier niet getoond.",()=>showTab("alarms")),
    card(el("div","section-heading",el("p","small muted","Wekkers maken, wijzigen, snoozen of stoppen doe je voorlopig op de muziekinterface."),displayLink())),
    el("div","two-col",items.length?items:card(el("p","empty","Geen wekkers opgeslagen."))));
}
boot();
