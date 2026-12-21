"""Readiness is metadata only; it never turns incomplete registration into a run."""
import json
from pathlib import Path
from app.research_screen import DISCLAIMER

CONFIG_PATH=Path(__file__).resolve().parents[1]/'config'/'research.json'

def load_config():
    return json.loads(CONFIG_PATH.read_text())

def registration_blockers(config):
    blockers=[]
    if not isinstance(config.get('n_trials_declared'),int) or isinstance(config.get('n_trials_declared'),bool) or config['n_trials_declared']<1:
        blockers.append('N_TRIALS_UNREGISTERED')
    blockers.extend('PROMOTION_UNSET:'+key for key,value in config['promotion'].items() if value is None)
    return blockers

def require_registration(config):
    blockers=registration_blockers(config)
    if blockers:raise ValueError(','.join(blockers))

def readiness():
    config=load_config()
    return {'disclaimer':DISCLAIMER,'version':config['version'],'status':'M0_BLOCKED',
        'target_universe':config['universe'],'asof':None,'as_of_ts':None,'data_source':None,'arm':'A',
        'candidate_rows':[], 'formal_run_enabled':False,
        'blockers':['VERIFIED_SP500_MEMBERSHIP_REQUIRED','RAW_ADJUSTED_SIP_HISTORY_REQUIRED',
                    'PRIVATE_ACCESS_REQUIRED',*registration_blockers(config)],
        'signal':config['signal'],'risk':config['risk'],
        'costs_bps_oneway':config['costs_bps_oneway'],'horizons':config['horizons']}
