/**
 * Feature2 creative plan -> Feature7 editing advisory constraints.
 *
 * Input is the server-side output of Feature2
 * `ai_agents.feature2_creative_plan.to_feature7_review_inputs(plan)`.
 * It narrows Feature7's existing review-only advisories (gap-cut preview and
 * owned cutaway cues) to the plan's editing rules:
 *   - each word-timed pause removal is capped at `max_silence_trim_ms`,
 *     centred in the pause so both sides keep padding, and a removal that
 *     would cross a planned voiceover segment (scene) boundary is dropped;
 *   - the plan's caption cues and B-roll windows are re-timed onto the
 *     trimmed timeline so burned-in captions stay in sync (a cue squeezed
 *     under 200 ms is flagged for human review, never deleted);
 *   - a B-roll cue is kept only when it starts inside a planned B-roll window,
 *     at most one per window, shortened to the window, and forced to `inset`
 *     with original audio so narration and burned-in captions stay intact.
 *
 * Output stays advisory: never approved, never Feature4-executable, no network,
 * model or credit side effects. Plan times are on the rendered reel timeline,
 * so this applies only to footage whose timeline the plan describes (a Feature4
 * render of the same plan); footage shorter than the plan is refused.
 */
import {EditValidationError} from './autobroll_semantics.mjs';

const need=(ok,msg)=>{if(!ok)throw new EditValidationError(msg);};
const SHA=/^[a-f0-9]{64}$/;
const ID=/^[A-Za-z0-9_-]{1,100}$/;
const KEYS=['broll_windows','campaign_id','caption_cues','creative_plan_sha256','day_id',
  'expected_script','max_silence_trim_ms','preserve_captions','preserve_voiceover',
  'shop_id','voiceover_segments'];
const int=(x,min,max)=>Number.isInteger(x)&&x>=min&&x<=max;
const sameKeys=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&
  JSON.stringify(Object.keys(o).sort())===JSON.stringify([...keys].sort());

function orderedSpans(list,max,label,extra=()=>true){
  need(Array.isArray(list)&&list.length<=max,`Invalid Feature2 ${label}`);
  let prev=0;
  for(const s of list){
    need(s&&int(s.start_ms,0,600000)&&int(s.end_ms,1,600000)&&s.end_ms>s.start_ms&&
      s.start_ms>=prev&&extra(s),`Invalid or overlapping Feature2 ${label}`);
    prev=s.end_ms;
  }
}

export function validateFeature2ReviewInputs(inputs,{shop_id,campaign_id}={}){
  need(sameKeys(inputs,KEYS),'Feature2 review inputs must match to_feature7_review_inputs');
  need(typeof shop_id==='string'&&shop_id.length>0&&inputs.shop_id===shop_id&&
    typeof campaign_id==='string'&&campaign_id.length>0&&inputs.campaign_id===campaign_id,
    'Feature2 plan belongs to another shop or campaign');
  need(typeof inputs.day_id==='string'&&inputs.day_id.length>0&&inputs.day_id.length<=100&&
    typeof inputs.creative_plan_sha256==='string'&&SHA.test(inputs.creative_plan_sha256)&&
    typeof inputs.expected_script==='string'&&inputs.expected_script.trim().length>0&&
    inputs.expected_script.length<=4000,'Invalid Feature2 plan identity or script');
  need(inputs.preserve_voiceover===true&&inputs.preserve_captions===true,
    'Feature2 plan must preserve voiceover and captions');
  need(int(inputs.max_silence_trim_ms,0,5000),'Invalid Feature2 max_silence_trim_ms');
  orderedSpans(inputs.voiceover_segments,40,'voiceover segments',
    s=>typeof s.text==='string'&&s.text.length>0&&s.text.length<=1000);
  orderedSpans(inputs.caption_cues,200,'caption cues',
    c=>typeof c.text==='string'&&c.text.length>0&&c.text.length<=200);
  need(Array.isArray(inputs.broll_windows)&&inputs.broll_windows.length<=12,
    'Invalid Feature2 B-roll windows');
  let prev=-1;
  for(const w of inputs.broll_windows){
    need(w&&int(w.at_ms,0,600000)&&int(w.max_duration_ms,1,10000)&&w.at_ms>prev&&
      typeof w.reason==='string'&&w.reason.length<=200,
      'Invalid or unordered Feature2 B-roll window');
    prev=w.at_ms+w.max_duration_ms-1;
  }
  return inputs;
}

const overlaps=(a0,a1,b0,b1)=>a0<b1&&b0<a1;

export function constrainAdvisoriesToFeature2Plan({review_inputs,shop_id,campaign_id,
  source_duration_ms,gap_preview=null,cutaway_cues=[]}={}){
  const plan=validateFeature2ReviewInputs(review_inputs,{shop_id,campaign_id});
  const lastEnd=Math.max(0,...plan.voiceover_segments.map(s=>s.end_ms),
    ...plan.caption_cues.map(c=>c.end_ms),
    ...plan.broll_windows.map(w=>w.at_ms));
  need(int(source_duration_ms,500,600000)&&source_duration_ms>=lastEnd,
    'Footage timeline is shorter than the Feature2 plan it claims to follow');
  need(gap_preview===null||(gap_preview?.version==='feature7_silence_preview_v1'&&
    gap_preview.source_duration_ms===source_duration_ms&&
    Array.isArray(gap_preview.removable_gap_candidates)),
    'Gap preview does not describe this footage');
  need(Array.isArray(cutaway_cues)&&cutaway_cues.length<=12,'Invalid cutaway cues');

  const gaps=[],dropped_gaps=[];
  for(const g of gap_preview?.removable_gap_candidates??[]){
    need(g&&int(g.source_start_ms,0,source_duration_ms)&&
      int(g.source_end_ms,1,source_duration_ms)&&g.source_end_ms>g.source_start_ms,
      'Invalid gap candidate');
    const span0=g.source_end_ms-g.source_start_ms;
    const rm0=Math.min(span0,plan.max_silence_trim_ms);
    const st0=g.source_start_ms+Math.floor((span0-rm0)/2);
    if(rm0>0&&plan.voiceover_segments.some(s=>(s.start_ms>st0&&s.start_ms<st0+rm0)||
      (s.end_ms>st0&&s.end_ms<st0+rm0))){
      dropped_gaps.push({source_start_ms:g.source_start_ms,source_end_ms:g.source_end_ms,
        reason:'crosses_planned_scene_boundary'});
      continue;
    }
    const span=g.source_end_ms-g.source_start_ms;
    const remove=Math.min(span,plan.max_silence_trim_ms);
    if(remove<=0){
      dropped_gaps.push({source_start_ms:g.source_start_ms,source_end_ms:g.source_end_ms,
        reason:'plan_disallows_silence_trim'});
      continue;
    }
    const start=g.source_start_ms+Math.floor((span-remove)/2);
    gaps.push({source_start_ms:start,source_end_ms:start+remove,proposed_remove_ms:remove,
      pause_start_ms:g.source_start_ms,pause_end_ms:g.source_end_ms,
      capped_by_plan:remove<span,reason:'word_timing_pause_within_plan_limit',
      preserve_original_audio:true,requires_human_review:true,feature4_executable:false});
  }

  const cues=[],dropped_cues=[],usedWindows=new Set();
  for(const c of cutaway_cues){
    need(c&&typeof c.asset_id==='string'&&ID.test(c.asset_id)&&
      int(c.source_start_ms,0,source_duration_ms)&&int(c.source_end_ms,1,source_duration_ms)&&
      c.source_end_ms>c.source_start_ms&&c.output_executable_by_feature4===false,
      'Invalid or executable cutaway cue');
    const wi=plan.broll_windows.findIndex(w=>c.source_start_ms>=w.at_ms&&
      c.source_start_ms<w.at_ms+w.max_duration_ms);
    if(wi<0||usedWindows.has(wi)){
      dropped_cues.push({asset_id:c.asset_id,source_start_ms:c.source_start_ms,
        reason:wi<0?'outside_planned_broll_window':'planned_window_already_used'});
      continue;
    }
    usedWindows.add(wi);
    const w=plan.broll_windows[wi];
    const end=Math.min(c.source_end_ms,w.at_ms+w.max_duration_ms,source_duration_ms);
    cues.push({asset_id:c.asset_id,source_start_ms:c.source_start_ms,source_end_ms:end,
      broll_window_index:wi,mode:'inset',preserve_original_audio:true,
      preserve_captions:true,reason:'approved_asset_in_planned_broll_window',
      human_review_required:true,output_executable_by_feature4:false});
  }

  gaps.sort((a,b)=>a.source_start_ms-b.source_start_ms);
  for(let i=1;i<gaps.length;i++)need(gaps[i].source_start_ms>=gaps[i-1].source_end_ms,
    'Overlapping gap candidates');
  const remap=t=>{let out=t;for(const g of gaps){
    if(t>=g.source_end_ms)out-=g.proposed_remove_ms;
    else if(t>g.source_start_ms)out-=t-g.source_start_ms;}return out;};
  const retimed_caption_cues=plan.caption_cues.map((c,i)=>{
    const start_ms=remap(c.start_ms),end_ms=remap(c.end_ms);
    return {cue_index:i,start_ms,end_ms,text:c.text,needs_review:end_ms-start_ms<200};
  });
  const retimed_broll_windows=plan.broll_windows.map((w,i)=>({window_index:i,
    at_ms:remap(w.at_ms),max_duration_ms:remap(w.at_ms+w.max_duration_ms)-remap(w.at_ms)}));
  const removed=gaps.reduce((a,g)=>a+g.proposed_remove_ms,0);

  return Object.freeze({
    version:'feature7_feature2_plan_constraints_v1',
    shop_id,campaign_id,creative_plan_sha256:plan.creative_plan_sha256,
    max_silence_trim_ms:plan.max_silence_trim_ms,
    gap_cut_advisory:gaps,dropped_gap_candidates:dropped_gaps,
    cutaway_advisory:cues,dropped_cutaway_cues:dropped_cues,
    retimed_caption_cues,retimed_broll_windows,
    total_proposed_remove_ms:removed,trimmed_duration_ms:source_duration_ms-removed,
    caption_cues_preserved:retimed_caption_cues.length,
    advisory_only:true,approved:false,feature4_executable:false,
    human_review_required:true,network_calls:0,model_calls:0
  });
}
