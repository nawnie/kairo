"""Private evaluator and metered child-process host."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from kairo_r11.benchmark import write
from kairo_r11.reference import execute
from kairo_r12.benchmark import sha
from kairo_r15.benchmark import oracle
from kairo_r18.benchmark import run_policy
from .client import raw


class Host:
    def __init__(self, target, protocol):
        self.target = target; self.protocol = protocol; self.events = []
        self.queries = self.symbols = self.steps = self.resets = 0
        self.state = None

    def handle(self, request):
        op = request['op']; bounds = self.protocol['macro']
        if op == 'query':
            assert self.steps == 0 and self.resets == 0
            word = request['word']; assert isinstance(word,list)
            assert all(a in self.target['alphabet'] for a in word)
            assert len(word) <= bounds['word_limit'] and self.queries < bounds['query_budget']
            assert self.symbols + len(word) <= bounds['symbol_budget']
            response = {'outputs':list(execute(self.target,word))}
            self.queries += 1; self.symbols += len(word)
        elif op == 'restart':
            assert self.resets == 0
            self.state = self.target['initial']; self.resets += 1; response = {'reset':True}
        elif op == 'step':
            assert self.state is not None and self.steps < self.protocol['action_budget']
            assert request['action'] in self.target['alphabet']
            self.state, output = self.target['transitions'][self.state][request['action']]
            self.steps += 1; response = {'output':output}
        else: raise ValueError(op)
        self.events.append({'request':request,'response':response})
        return response


def run_macro(root,out,target,goal,protocol,artifact,policy):
    out.mkdir(parents=True,exist_ok=False)
    boot = {'alphabet':target['alphabet'],'goal':goal,'protocol':protocol,'macro':artifact,'policy':policy}
    # Lineage remains in saved bootstrap for audit but names/hashes are unnecessary
    # for the learner. Transmit only the learned macro and schema to the child.
    boot['macro'] = {k:artifact[k] for k in ('schema','macro','representation_grammar_supplied','global_world_model')}
    host = Host(target,protocol); result = None
    with tempfile.TemporaryDirectory(prefix='kairo_r19_agent_') as directory:
        working = Path(directory); copied = []
        for package,names in {'kairo_r19':['__init__.py','client.py'],
                              'kairo_r15':['__init__.py','planner.py']}.items():
            (working/package).mkdir()
            for name in names:
                shutil.copyfile(root/package/name,working/package/name); copied.append(package+'/'+name)
        env = {**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}; env.pop('PYTHONPATH',None)
        with (out/'CHILD_STDERR.log').open('w') as err:
            process = subprocess.Popen([sys.executable,'-m','kairo_r19.client'],cwd=working,env=env,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                process.stdin.write(json.dumps(boot)+'\n'); process.stdin.flush()
                for line in process.stdout:
                    request = json.loads(line)
                    if request['op']=='result': result=request['result']; break
                    process.stdin.write(json.dumps(host.handle(request))+'\n'); process.stdin.flush()
                process.stdin.close(); code=process.wait()
            finally:
                if process.poll() is None: process.terminate(); process.wait()
                process.stdout.close()
                if not process.stdin.closed: process.stdin.close()
        assert result is not None and code==0
    assert result['queries']==host.queries and result['input_symbols']==host.symbols
    write(out/'BOOTSTRAP.json',boot); write(out/'RESULT.json',result); write(out/'EVENTS.json',host.events)
    write(out/'BOUNDARY.json',{'copied_files':copied,'private_files_copied':[],
        'teacher_equivalence_calls':0,'scope':'code/input separation, not OS confinement','child_exitcode':code})
    macro=artifact['macro']; profile={str(k):list(execute(target,raw(macro,k)))[-len(macro['suffix']):] == macro['suffix_outputs']
        for k in range(protocol['macro']['profile_limit']+1)}
    hypothesis=result['hypothesis']; errors=[]
    if hypothesis['status']=='conditional_monotonic':
        for k,value in profile.items():
            prediction=hypothesis['threshold'] is None or int(k)<hypothesis['threshold']
            if prediction != value: errors.append(int(k))
    optimum=oracle(target,goal)
    evaluation={'feasible':optimum is not None,'optimal_actions':optimum,'raw_profile':profile,
        'conditional_profile_errors':errors,'global_model_claim':False}
    write(out/'EVALUATION.json',evaluation)
    summary={'policy':policy,'status':result['status'],'feasible':optimum is not None,
        'fresh_queries':host.queries,'fresh_input_symbols':host.symbols,'execution_actions':host.steps,
        'query_resets':host.queries,'task_resets':host.resets,'execution_restarts':0,
        'profile_status':hypothesis['status'],'threshold':hypothesis['threshold'],
        'wrong_conditional_profile':bool(errors),'intervention_refuted':any(v['kind']=='interrupted' and not v['accepted'] for v in result['validations'])}
    write(out/'SUMMARY.json',summary); return summary


def run(root,out,case_id):
    data=root/'datasets/r19'; frozen=json.loads((data/'FREEZE.json').read_text())
    assert all(sha(data/name)==digest for name,digest in frozen['files'].items())
    assert sha(root/'R19_PROTOCOL.md')==frozen['protocol_sha256']
    assert sha(root/'kairo_r19/environment.py')==frozen['environment_sha256']
    extraction=json.loads((data/'EXTRACTION_RECEIPT.json').read_text())
    assert sha(data/'MACRO.json')==extraction['macro_sha256'] and sha(root/'kairo_r19/extract.py')==extraction['extractor_sha256']
    world=next(w for w in json.loads((data/'private_worlds.json').read_text()) if w['id']==case_id)
    goal=json.loads((data/'GOAL.json').read_text()); protocol=json.loads((data/'PROTOCOL.json').read_text())
    artifact=json.loads((data/'MACRO.json').read_text()); retained=json.loads((data/'INITIAL_LEARNING.json').read_text())
    rows=[run_macro(root,out/policy,world['model'],goal,protocol,artifact,policy) for policy in ('adaptive_macro','sweep_macro')]
    reference=run_policy(root,out/'model_feedback',[world],[{'id':'task_01','phase':0,'goal':goal}],protocol,'feedback',retained,19101)
    result=json.loads((out/'model_feedback/RESULT.json').read_text())
    row={'policy':'model_feedback','status':result['episodes'][0]['status'],'feasible':reference['feasible_tasks']==1,
        'fresh_queries':reference['end_to_end_queries']-reference['initial_queries_charged'],
        'fresh_input_symbols':reference['end_to_end_input_symbols']-reference['initial_symbols_charged'],
        'execution_actions':reference['execution_actions'],
        'task_resets':reference['task_resets'],'execution_restarts':reference['execution_restarts'],
        'acquisitions':reference['acquisitions'],'nonexact_acquired_models':reference['nonexact_acquired_models'],
        'feedback_rejections':reference['feedback_rejections']}
    row['query_resets']=row['fresh_queries']; rows.append(row)
    write(out/'SUMMARY.json',{'case':case_id,'goal_achieved':False,'policies':rows,
        'historical_costs':json.loads((data/'HISTORICAL_COSTS.json').read_text()),
        'historical_accounting':'Charge once per nine-case presentation, not once per target; R18 internal summary only charges artifact-local cost.'})
    print(json.dumps({'case':case_id,'policies':rows}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--case',required=True); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(Path.cwd(),args.output,args.case)
