"""Run every real thirty-minute scenario, retaining child failures and evidence."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from process_control import terminate_owned_tree

ROOT=Path(__file__).resolve().parent.parent
SCENARIOS=[('awake-180',180,'idle',0),('sleep-180',180,'sleep',2),
           ('hidden-180',180,'hidden',4),('awake-260',260,'idle',1),('awake-400',400,'idle',3)]


def main():
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if os.environ.get('QT_QPA_PLATFORM')=='offscreen':parser.error('Requires an actual desktop')
    args.output.mkdir(parents=True,exist_ok=True)
    tasks=[];results=[]
    def start(name,height,scenario,slot):
        path=args.output/(name+'.jsonl');log=(args.output/(name+'.log')).open('wb')
        proc=subprocess.Popen([sys.executable,'-u',str(ROOT/'tools/perf_scenario.py'),
                               '--duration','1800','--height',str(height),'--scenario',scenario,
                               '--slot',str(slot),'--output',str(path)],cwd=ROOT,stdout=log,stderr=log)
        task=dict(name=name,proc=proc,log=log,path=path,started=time.monotonic())
        tasks.append(task)
        return task
    def complete(task):
        code=task['proc'].wait(timeout=2100)
        task['log'].close()
        result=dict(name=task['name'],pid=task['proc'].pid,exit_code=code,
                    seconds=time.monotonic()-task['started'],output=str(task['path']))
        results.append(result)
        (args.output/'results.json').write_text(json.dumps(dict(parallel=False,scenarios=results),indent=2),encoding='utf-8')
        print(json.dumps(result),flush=True)
        if code!=0:
            raise RuntimeError('Required scenario failed; fix it before continuing: '+task['name'])
    try:
        for spec in SCENARIOS:complete(start(*spec))
    except BaseException:
        for task in tasks:
            if task['proc'].poll() is None:terminate_owned_tree(task['proc'])
            task['log'].close()
        raise
    return int(any(row['exit_code']!=0 for row in results))


if __name__=='__main__':
    sys.exit(main())
