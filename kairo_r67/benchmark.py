from kairo_r43.benchmark import run
from pathlib import Path
import argparse
from .backend import PipelineWorkflow
import kairo_r43.benchmark as base
base.FileWorkflow=PipelineWorkflow
if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('--policy',required=True); p.add_argument('--output',type=Path,required=True); p.add_argument('--data-dir',default='datasets/r67'); a=p.parse_args(); run(Path.cwd(),a.output,a.policy,a.data_dir)
