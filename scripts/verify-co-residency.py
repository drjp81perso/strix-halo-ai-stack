#!/usr/bin/env python3
"""Read-only preflight by default; tiny synthetic inference requires explicit maintenance approval."""
import argparse,datetime,importlib.util,json,time
from pathlib import Path

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--diagnostic-script',type=Path,default=Path(__file__).resolve().with_name('cache-diagnostic.py'));p.add_argument('--base',required=True);p.add_argument('--main-model',required=True);p.add_argument('--helper-model',required=True);p.add_argument('--output',required=True,type=Path);p.add_argument('--allow-inference',action='store_true');p.add_argument('--confirm-maintenance',action='store_true');p.add_argument('--minimum-main-context',type=int,default=1048576);a=p.parse_args()
 spec=importlib.util.spec_from_file_location('diag',a.diagnostic_script);d=importlib.util.module_from_spec(spec);spec.loader.exec_module(d);env=d.environment();c=d.Client(a.base,env.get('CACHE_DIAG_TOKEN') or env.get('AI_API_KEY',''),60)
 ids=d.catalog_ids(c.call('/v1/models'));large=d.verified_model_id(a.main_model,ids);small=d.verified_model_id(a.helper_model,ids)
 if large==small:raise ValueError('Main and helper must resolve to distinct model IDs')
 if a.minimum_main_context<1:raise ValueError('Protected context minimum must be positive')
 r={'started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'main_model':large,'helper_model':small,'inference_performed':False,'configuration_changed':False,'requests':[],'residency_samples':[],'limitations':['A cmd/proxy hash does not prove unchanged process PID. Collect model PID/start-time trace for final acceptance.','This test uses a small synthetic prefix; representative long-context retention still requires a separate capacity-checked test.']}
 def save():d.atomic_json(a.output,r)
 def resident(label):
  rows=d.running_models(c);r['residency_samples'].append({'label':label,'models':list(rows)});save()
  if not {large,small}<=set(rows):raise RuntimeError('Both models must already be resident; refusing to load, swap, or evict')
  return rows
 try:
  resident('preflight')
  snapshots={model:d.snapshot(c,model,True) for model in [large,small]};r['initial_snapshots']=snapshots
  for model,snap in snapshots.items():
   if any(x.get('is_processing') for x in snap['slots']):raise RuntimeError('A model is busy; defer the co-residency test')
   if not snap['slots'] or any(not isinstance(x.get('n_ctx'),int) for x in snap['slots']):raise RuntimeError('Measured slot capacity unavailable')
  if min(x['n_ctx'] for x in snapshots[large]['slots'])<a.minimum_main_context:raise RuntimeError('Main model context has shrunk below the protected minimum')
  if max(x['n_ctx'] for x in snapshots[small]['slots'])>65536:raise RuntimeError('Helper slot still exceeds the candidate 64K budget')
  if not a.allow_inference:r['status']='read-only-preflight-passed';save();print(json.dumps(r));return 0
  if not a.confirm_maintenance:raise RuntimeError('Synthetic requests overwrite slot context; confirm a maintenance window')
  prefix='alpha beta gamma delta epsilon zeta eta theta\n'*512
  msgs=[{'role':'system','content':'Synthetic co-residency control '+str(time.time_ns())+'. Reply briefly.'},{'role':'user','content':prefix+'Reply READY.'}]
  base={'model':large,'temperature':0,'max_tokens':32,'stream':False,'chat_template_kwargs':{'enable_thinking':False}}
  def send(label,body):
   resident('before-'+label);res=c.call('/v1/chat/completions',body,'co-residency-'+label);r['inference_performed']=True;r['requests'].append(d.response_summary(res,body,label,'co-residency-'+label));save();resident('after-'+label)
   if res['status']!=200:raise RuntimeError('Synthetic request failed: HTTP '+str(res['status']))
   return res['data']
  data=send('main-cold',dict(base,messages=msgs));text=(data.get('choices') or [{}])[0].get('message',{}).get('content')
  if not text:raise RuntimeError('No final text for the synthetic control')
  follow=dict(base,messages=msgs+[{'role':'assistant','content':text},{'role':'user','content':'Confirm again.'}]);send('main-warm',follow)
  for i in range(3):
   send('helper-'+str(i),dict(base,model=small,max_tokens=16,messages=[{'role':'user','content':'Reply OK.'}]))
   send('main-after-helper-'+str(i),follow)
  controls=[x for x in r['requests'] if x['label']=='main-warm' or x['label'].startswith('main-after-helper')]
  if any(x.get('reuse_ratio') is None or x['reuse_ratio']<.95 for x in controls):raise RuntimeError('Main prefix reuse failed acceptance after helper activity')
  final={m:d.snapshot(c,m,True) for m in [large,small]};r['final_snapshots']=final
  if min(x['n_ctx'] for x in final[large]['slots'])<a.minimum_main_context:raise RuntimeError('Main context capacity changed')
  r['status']='small-prefix-co-residency-passed'
 except Exception as exc:
  r['status']='blocked-or-inconclusive';r['error']=type(exc).__name__;r['reason']=str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Transport failed; check endpoint and credentials'
 r['finished_at']=datetime.datetime.now(datetime.timezone.utc).isoformat();save();print(json.dumps({k:r.get(k) for k in ['status','reason','inference_performed','configuration_changed']}));return 0 if r['status'].endswith('passed') else 2
if __name__=='__main__':raise SystemExit(main())
