from pathlib import Path
import argparse
import kairo_r43.benchmark as base
from kairo_r43.benchmark import run
from kairo_r68.backend import GraphWorkflow
base.FileWorkflow=GraphWorkflow
if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('--policy',required=True); p.add_argument('--output',type=Path,required=True); p.add_argument('--data-dir',default='datasets/r70'); a=p.parse_args(); run(Path.cwd(),a.output,a.policy,a.data_dir)
