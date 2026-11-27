import json,sys
from .experiment import run
if __name__=='__main__': print(json.dumps(run(),sort_keys=True))
