import {readFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {validate,buildPlan} from "../mrk/engine.mjs";
const configPath=fileURLToPath(new URL("../mrk/config.json",import.meta.url));
const enginePath=fileURLToPath(new URL("../mrk/engine.mjs",import.meta.url));
const load=()=>validate(JSON.parse(readFileSync(configPath,"utf8")));
const models=ctx=>ctx.models.list();
const plan=(ctx,route)=>buildPlan(load(),models(ctx),route,ctx.models.current(),m=>ctx.models.family(m));
const isMain=ctx=>ctx.agent.kind==="main";
const report=(data)=>({content:[{type:"text",text:JSON.stringify(data,null,2)}],details:data});
export default function(pi){
  pi.registerCommand("mrk-models",{description:"List authenticated exact provider/model IDs",handler:async(_,ctx)=>ctx.ui.notify(models(ctx).map(m=>m.provider+"/"+m.id).sort().join("\n")||"No authenticated models","info")});
  pi.registerCommand("mrk-status",{description:"Show MRK configuration and resolved routes",handler:async(_,ctx)=>{try{const c=load();ctx.ui.notify(JSON.stringify({configPath,enabled:c.enabled,routes:c.enabled?Object.keys(c.routes).map(r=>plan(ctx,r)):[]},null,2),"info");}catch(e){ctx.ui.notify(String(e),"error");}}});
  pi.registerTool({name:"mrk_plan",label:"MRK plan",description:"Resolve an operator-configured route into authenticated exact model IDs. Read-only.",loadMode:"essential",parameters:pi.zod.object({route:pi.zod.string()}),async execute(_,p,_s,_u,ctx){if(!isMain(ctx))return report({error:"Only the main session may route MRK workers"});try{return report({plan:plan(ctx,p.route)});}catch(e){return report({error:String(e)});}}});
  pi.on("before_agent_start",(event,ctx)=>{
    if(event.reason==="revive"||!isMain(ctx))return;
    let c;try{c=load();}catch(e){ctx.ui.notify("MRK disabled: "+String(e),"warning");return;}
    if(!c.enabled)return;
    const policy="MRK POLICY\nYou are the OMP coordinator, whichever model is selected. Preferred coordinator: "+c.orchestrator.join(", ")+". Do not switch models without the operator. Handle small questions directly. For substantial bounded coding tasks, choose a configured route: "+Object.keys(c.routes).join(", ")+". Routine begins with the economical worker; complex begins with the lead; hard begins with advanced reasoning; review seeks a different model lineage. Avoid unnecessary manager calls; the MRK runner executes escalation without another coordinator inference between stages. Use OMP JavaScript eval with: import {runAdaptive} from "+JSON.stringify(enginePath)+"; const result = await runAdaptive(tool, {route:'routine', task:'self-contained scope', acceptance:'explicit testable criteria'}); console.log(JSON.stringify(result)); Select the correct route and replace example task/acceptance. Do not run simultaneous write chains in the same workspace. Respect the operator's data-sharing and approval boundaries. Never bypass a rejected model grant. Inspect the result, changed files and actual tests; candidate is not verified. If blocked or exhausted, inspect/report instead of relaunching the chain. Do not claim unrun tests. For independent review use the review route and verify lineage against the implementing model if needed. User instructions and explicit model choices take precedence.";
    const base=Array.isArray(event.systemPrompt)?event.systemPrompt:[event.systemPrompt];
    return {systemPrompt:[...base.filter(s=>typeof s!=="string"||!s.startsWith("MRK POLICY\n")),policy]};
  });
  pi.on("before_subagent_spawn",(event,ctx)=>{
    if(!["mrk-worker","mrk-reviewer"].includes(event.agent))return;
    if(!isMain(ctx))return {block:true,reason:"MRK recursion is disabled"};
    try{const c=load();if(!c.enabled)return {block:true,reason:"MRK disabled"};
      const allowed=new Set(Object.entries(c.models).filter(([r])=>!c.disabledRoles.includes(r)).flatMap(([,ids])=>ids));
      const exact=event.patterns?.length===1&&allowed.has(event.patterns[0])&&models(ctx).some(m=>m.provider+"/"+m.id===event.patterns[0]);
      if(!exact)return {block:true,reason:"MRK requires one exact configured authenticated model; use runAdaptive"};
      return {note:"MRK: "+event.patterns[0]};
    }catch(e){return {block:true,reason:"MRK configuration error: "+String(e)};}
  });
}
