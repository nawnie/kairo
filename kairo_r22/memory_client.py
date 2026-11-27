"""R21 behavior unchanged except the injected negative-aware ledger ranking."""
import json
import sys
from kairo_r21 import client as previous
from .evidence import EvidenceLedger


def run(boot,call):
    original=previous.Ledger
    try:
        previous.Ledger=EvidenceLedger
        return previous.run(boot,call)
    finally:previous.Ledger=original


if __name__=='__main__':
    boot=json.loads(sys.stdin.readline())
    def call(request):
        print(json.dumps(request),flush=True);return json.loads(sys.stdin.readline())
    print(json.dumps({'op':'result','result':run(boot,call)}),flush=True)
