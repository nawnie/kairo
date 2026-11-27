import os
os.environ["G5_GENERIC_OUT"]="results/g5_generated_generic_stress"
os.environ["G5_GENERIC_RECEIPT"]="verification/AUDIT_G5_GENERATED_GENERIC_STRESS.json"
from g5_generated_generic_audit import main
if __name__=="__main__": main()
