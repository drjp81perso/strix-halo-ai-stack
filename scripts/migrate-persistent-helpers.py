#!/usr/bin/env python3
"""Generate a private candidate config; never apply, reload, or modify its input."""
from __future__ import annotations
import argparse,copy,hashlib,json,os,shlex,tempfile
from pathlib import Path
import yaml

FLAGS={
 '--ctx-size':(['--ctx-size','-c'],65536),
 '--fit-ctx':(['--fit-ctx'],65536),
 '--parallel':(['--parallel','-np'],1),
 '--cache-ram':(['--cache-ram','-cram'],512),
 '--ctx-checkpoints':(['--ctx-checkpoints','--swa-checkpoints','-ctxcp'],8),
 '--checkpoint-min-step':(['--checkpoint-min-step','-cms'],4096),
}

def command_with_budget(command, context, cache_mib):
    if any(x in command for x in (';', '&&', '||', '|', '$(', '\n')):
        raise ValueError('Review shell-script commands manually; only direct llama-server commands are supported')
    words=shlex.split(command)
    direct = words and Path(words[0]).name == 'llama-server'
    admitted = len(words) > 4 and Path(words[0]).name == 'admit-run' and words[3] == '--' and Path(words[4]).name == 'llama-server'
    if not (direct or admitted):
        raise ValueError('Helper command must directly invoke llama-server, optionally through admit-run')
    flags=copy.deepcopy(FLAGS)
    flags['--ctx-size']=(flags['--ctx-size'][0],context)
    flags['--fit-ctx']=(flags['--fit-ctx'][0],context)
    flags['--cache-ram']=(flags['--cache-ram'][0],cache_mib)
    for flag,(aliases,value) in flags.items():
        output=[];i=0
        while i<len(words):
            if words[i] in aliases:
                if i+1>=len(words):raise ValueError('Missing command option value')
                i+=2
            elif any(words[i].startswith(x+'=') for x in aliases):i+=1
            else:output.append(words[i]);i+=1
        words=output+[flag,str(value)]
    return shlex.join(words)

def migrate(base, helpers, context=65536, cache_mib=512):
    if not isinstance(base,dict) or not isinstance(base.get('models'),dict):raise ValueError('Expected an actual deployed models mapping')
    if not 16384<=context<=131072 or not 64<=cache_mib<=2048:raise ValueError('Helper budgets exceed bounded policy')
    helpers=list(dict.fromkeys(helpers))
    if not helpers or any(x not in base['models'] for x in helpers):raise ValueError('Use exact helper IDs from the actual deployed config')
    result=copy.deepcopy(base)
    router=result.setdefault('routing',{}).setdefault('router',{})
    if router.get('use','group')!='group':raise ValueError('Matrix/custom routing requires a separate migration')
    router['use']='group';settings=router.setdefault('settings',{})
    groups=settings.setdefault('groups',{})
    if not isinstance(groups,dict):raise ValueError('Expected a routing groups mapping')
    if not groups:
        groups['existing-models']={'swap':True,'exclusive':True,'members':[x for x in base['models'] if x not in helpers]}
    assigned={x for g in groups.values() if isinstance(g,dict) for x in g.get('members',[])}
    missing=set(base['models'])-set(helpers)-assigned
    if missing:raise ValueError('Existing nonhelper model routing is ambiguous; missing group assignments: '+', '.join(sorted(missing)))
    name='local-helpers-persistent'
    if name in groups and set(groups[name].get('members',[]))-set(helpers):raise ValueError('Reserved helper group contains other models')
    for g in groups.values():
        if not isinstance(g,dict) or not isinstance(g.get('members',[]),list):raise ValueError('Unsupported existing routing group')
        if 'members' in g:g['members']=[x for x in g['members'] if x not in helpers]
    groups[name]={'persistent':True,'swap':False,'exclusive':False,'members':helpers}
    # Remove groups emptied solely by moving their helper members.
    for key in list(groups):
        if key!=name and groups[key].get('members')==[]:del groups[key]
    before_hashes={};after_hashes={}
    for helper in helpers:
        definition=result['models'][helper]
        if not isinstance(definition,dict) or not isinstance(definition.get('cmd'),str):raise ValueError('Helper definition must contain a command string')
        if definition.get('capabilities') is None:definition['capabilities']={}
        if not isinstance(definition['capabilities'],dict):raise ValueError('Helper capabilities must be a mapping')
        before_hashes[helper]=hashlib.sha256(definition['cmd'].encode()).hexdigest()
        definition['cmd']=command_with_budget(definition['cmd'],context,cache_mib)
        definition['ttl']=0
        definition.setdefault('capabilities',{})['context']=context
        after_hashes[helper]=hashlib.sha256(definition['cmd'].encode()).hexdigest()
    startup=result.setdefault('hooks',{}).setdefault('on_startup',{})
    preload=startup.setdefault('preload',[])
    if not isinstance(preload,list):raise ValueError('Unexpected startup preload format')
    startup['preload']=list(dict.fromkeys(preload+helpers))
    summary={'status':'candidate-only-not-applied','helpers':helpers,'helper_context':context,'helper_ram_cache_mib':cache_mib,
             'helper_output_reserve_recommended':4096,'commands_before_sha256':before_hashes,'commands_after_sha256':after_hashes,
             'nonhelper_model_definitions_preserved':all(result['models'][k]==base['models'][k] for k in base['models'] if k not in helpers),
             'main_admission_thresholds_not_changed':True,'runtime_parser_validation_required':True,
             'safety_notes':['Persistent groups do not prevent OOM, manual unload, or container restart.',
              'VRAM usage is not GTT usage; measure both and preserve admission gates.',
              'Helper preload changes startup memory and GPU demand. Measure jointly before deployment.',
              'Use one helper initially; multiple persistent helpers need a new combined memory budget.']}
    return result,summary

def private_write(path, content):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=path.name+'.',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:stream.write(content)
        os.chmod(name,0o600);os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--helper',required=True,action='append');p.add_argument('--context',type=int,default=65536);p.add_argument('--cache-mib',type=int,default=512);a=p.parse_args()
    if a.base.resolve()==a.output.resolve():p.error('Input and output must differ; never overwrite the live config')
    if a.output.exists():p.error('Candidate output already exists; choose a fresh path')
    original=a.base.read_bytes()
    result,summary=migrate(yaml.safe_load(original),a.helper,a.context,a.cache_mib)
    private_write(a.output,yaml.safe_dump(result,sort_keys=False))
    summary['input_sha256']=hashlib.sha256(original).hexdigest();summary['candidate_sha256']=hashlib.sha256(a.output.read_bytes()).hexdigest()
    private_write(a.output.with_suffix('.migration.json'),json.dumps(summary,indent=2)+'\n')
    assert a.base.read_bytes()==original
    print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
