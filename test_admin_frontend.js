/* Lightweight DOM rendering smoke tests; no HA, browser or speaker required. */
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
class DomNode{
  constructor(tag,text=""){this.tag=tag;this.text=text;this.children=[];this.attrs={};this.handlers={};this.className="";this.value="";}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;this.text="";}
  setAttribute(k,v){this.attrs[k]=v;}
  getAttribute(k){return this.attrs[k]||null;}
  addEventListener(k,v){this.handlers[k]=v;}
  get textContent(){return this.text+this.children.map(x=>typeof x==="string"?x:x.textContent).join("");}
  set textContent(s){this.text=String(s);this.children=[];}
  all(tag){return [this,...this.children.flatMap(x=>x.all?x.all(tag):[])].filter(x=>x.tag===tag);}
}
const ids={};
const doc={createElement:t=>new DomNode(t), createTextNode:t=>new DomNode("#text",t),getElementById:id=>ids[id]||(ids[id]=new DomNode("div"))};
const ctx=vm.createContext({document:doc,Node:DomNode,URL,console,sessionStorage:{getItem:()=>""},window:{confirm:()=>false},setInterval:()=>0,clearInterval:()=>{},Map,JSON});
const source=fs.readFileSync("paperpanel_admin/static/app.js","utf8").replace(/\bboot\(\);\s*$/,"");
vm.runInContext(source,ctx);
const state={healthy:true,service:"active",installed_version:"0.3.3",latest_version:"0.3.4",manager_version:"0.1.3",job:{state:"success",message:"Completed"},events:[{action:"check",state:"success",message:"Klaar"}],release_notes:"<script>no HTML execution</script>"};
const dashboard=ctx.renderDashboard(state);
assert(dashboard.textContent.includes("Update beschikbaar"));
assert(dashboard.textContent.includes("0.3.3"));
assert(dashboard.textContent.includes("<script>no HTML execution</script>"));
assert.equal(dashboard.all("script").length,0);
assert(!ctx.versionNewer("0.3.2","0.3.3"));
assert(ctx.versionNewer("0.10.0","0.9.9"));
assert(!ctx.versionNewer("main","0.3.3"));
const profiles={profiles:[{id:"default",name:"Familie",pin:false,spotify_player:"media_player.spotify",max_volume:60,speakers:[{id:"default",name:"Kinderkamer",player:"media_player.room"}]}]};
const profileUi=ctx.renderProfiles(profiles);
assert(profileUi.textContent.includes("Familie"));
assert(profileUi.textContent.includes("60%"));
assert(profileUi.textContent.includes("Spotify Web API"));
assert(!profileUi.textContent.includes("Unieke profiel-ID"));
assert(!profileUi.textContent.includes("Unieke speaker-ID"));
assert(profileUi.textContent.includes("media_player.room"));
const schedules={profiles:[{id:"default",name:"Familie",pin:false}],speakers:[["media_player.room","Kinderkamer"]],settings:{timezone:"Europe/Amsterdam",profiles:{default:{role:"child",quiet:["20:30-07:00"],override:false}},protected_speakers:{"media_player.room":["20:30-07:00"]},sources:[{id:"rain",title:"Regen",kind:"local",content_id:"media-source://media_source/local/rain.wav",profiles:["default"],speakers:["media_player.room"]}]}};
const quiet=ctx.renderQuiet(schedules);
assert(quiet.textContent.includes("Speakerbescherming"));
assert(quiet.textContent.includes("Beschermd"));
assert.deepEqual(Array.from(ctx.slots("20:30-07:00, 13:00-14:00")),["20:30-07:00","13:00-14:00"]);
const sources=ctx.renderSources(schedules);
assert(sources.textContent.includes("Regen"));
assert(sources.textContent.includes("Lokale media"));
const alarms=ctx.renderAlarms({alarms:[{name:"Wekker",profile:"default",speaker:"default",time:"10:00",repeat:false,date:"2026-12-24",volume:60,ramp:10,snooze:10,enabled:true}]},profiles);
assert(alarms.textContent.includes("10:00"));
assert(alarms.textContent.includes("2026-12-24"));
assert(alarms.textContent.includes("Kinderkamer"));
assert(alarms.textContent.includes("Alleen-lezen"));
console.log("Admin DOM rendering smoke tests passed.");
