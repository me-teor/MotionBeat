"""Permanent R4-Fix1 regressions for collection vs adapter version domains."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from algorithms.tests.test_dc_offline_adapter_r1 import recording,DEV
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from dc_offline_adapter import OfflineImuAdapter,PARAM_VERSION
from dc_offline_contract import load_completed_run,consume_compensation
from recording_session import load_session

UNKNOWN=dict(contract_version='A2.3-collection-software-v1',status='unknown',version='',source='not_provided_by_input_contract')

class CollectionVersionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='motionbeat-r4-fix1-',dir=os.environ.get('MOTIONBEAT_F1_TMP'))
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.counter=0

    def make_run(self,events=None,**kwargs):
        self.counter+=1;p=self.root/f'raw-{self.counter}.jsonl'
        raw=(''.join(json.dumps(e)+'\n' for e in (recording() if events is None else events))).encode()
        p.write_bytes(raw);r=OfflineImuAdapter(**kwargs).adapt(p,self.root/'runs')
        self.assertEqual(p.read_bytes(),raw)
        return r

    def clone(self,r):
        self.counter+=1;p=self.root/f'copy-{self.counter}'/r.run_id;shutil.copytree(r.run_dir,p)
        return p,json.loads((p/'manifest.json').read_text(encoding='utf-8'))

    def session(self,run,m,index=0):
        a=[a for a in m['artifacts'] if a['type']=='recording_session'][index]
        return a,json.loads((run/a['path']).read_text(encoding='utf-8'))

    def save_session(self,run,m,a,s):
        p=run/a['path'];p.write_text(json.dumps(s,allow_nan=False),encoding='utf-8')
        a.update(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size)
        self.save_manifest(run,m)

    def save_manifest(self,run,m):(run/'manifest.json').write_text(json.dumps(m,allow_nan=False),encoding='utf-8')

    def reject_both(self,run):
        with self.assertRaises(ValueError):load_completed_run(run)
        with self.assertRaises(ValueError):consume_compensation(run,'segment-000001')

    def test_t1_rehashed_top_version_tamper_rejected(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['collection_software_version']='foreign-r4-collector'
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_adapter_version_cannot_impersonate_unknown_collector(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['collection_software_version']=PARAM_VERSION
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_t2_session_collection_source_disagrees_with_manifest(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['data_provenance']['adapter']['collection_software']=dict(UNKNOWN,version='d-bridge-9')
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_t3_adapter_producer_provenance_disagrees(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['data_provenance']['adapter']['adapter_version']='wrong-adapter'
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_manifest_adapter_producer_disagrees(self):
        r=self.make_run();run,m=self.clone(r);m['processing']['adapter_version']='wrong-adapter'
        self.save_manifest(run,m);self.reject_both(run)

    def test_missing_adapter_producer_is_not_defaulted(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['data_provenance']['adapter'].pop('adapter_version',None)
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_empty_top_cannot_accompany_claimed_known_manifest(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        s['collection_software_version']='';m['input']['collection_software']=dict(UNKNOWN,status='known',version='d-bridge-9')
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_matching_fake_known_claims_have_no_authority_in_input_format(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        fake=dict(UNKNOWN,status='known',version='d-bridge-9',source='bridge.hello')
        m['input']['collection_software']=fake;s['data_provenance']['adapter']['collection_software']=fake
        s['collection_software_version']='d-bridge-9'
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_t5_unknown_source_diagnostic_loads_without_compensation(self):
        r=self.make_run(source_classification='unknown');m=load_completed_run(r.run_dir)
        self.assertEqual(m['input']['collection_software'],UNKNOWN)
        self.assertTrue(all(not s['trusted'] for s in m['segments']))
        with self.assertRaises(ValueError):consume_compensation(r.run_dir,'segment-000001')

    def test_t5_unknown_collector_warns_without_faking_hardware(self):
        r=self.make_run();run=Path(r.run_dir);m=load_completed_run(run);a,s=self.session(run,m)
        loaded,findings=load_session(str(run/a['path']))
        self.assertEqual(loaded.collection_software_version,'')
        self.assertTrue(any(f.check=='collection_software_version' and f.severity=='WARNING' for f in findings))
        self.assertFalse(any(f.severity=='ERROR' for f in findings))
        self.assertEqual(s['firmware_version'],'');self.assertEqual(s['ground_truth_file'],'')
        self.assertEqual(s['data_provenance']['adapter']['hardware_evidence'],'EXTERNAL_BLOCKED')
        self.assertFalse(s['data_provenance']['adapter']['segment']['boot_reliability']['hardware_verified'])
        self.assertTrue(consume_compensation(run,'segment-000001').is_file())

    def test_t6_normal_new_run_preserves_three_version_domains(self):
        r=self.make_run();run=Path(r.run_dir);m=load_completed_run(run);_,s=self.session(run,m)
        self.assertEqual(s['collection_software_version'],'')
        self.assertEqual(m['input']['collection_software'],UNKNOWN)
        self.assertEqual(s['data_provenance']['adapter']['collection_software'],UNKNOWN)
        self.assertEqual(r.param_version,PARAM_VERSION)
        self.assertEqual(m['processing']['adapter_version'],r.param_version)
        self.assertEqual(s['data_provenance']['adapter']['adapter_version'],r.param_version)
        self.assertTrue(consume_compensation(run,'segment-000001').is_file())

    def test_t7_nontarget_session_version_blocks_entire_run(self):
        r=self.make_run(recording()+recording(boot=2,gen=2));run,m=self.clone(r);a,s=self.session(run,m,1)
        self.assertTrue(consume_compensation(r.run_dir,'segment-000001').is_file())
        s['collection_software_version']='foreign-nontarget'
        self.save_session(run,m,a,s);self.reject_both(run)

    def test_t7_nontarget_missing_version_blocks_entire_run(self):
        r=self.make_run(recording()+recording(boot=2,gen=2));run,m=self.clone(r);a,s=self.session(run,m,1)
        s.pop('collection_software_version');self.save_session(run,m,a,s);self.reject_both(run)

    def test_tcp_version_and_untrusted_extension_are_not_collection_release(self):
        messages=[dict(v=1,kind='event',name='bridge.hello',data=dict(simulated=True,server_ms=0,collection_software_version='untrusted-release')),
            dict(v=1,kind='event',name='imu.sample',data=dict(device_id=DEV,connection_gen=1,seq=42,device_ms=123,
                pc_ms=300,received_pc_ms=301,acc_mg=[0,0,1000],gyro_dps=[1,0,0]))]
        r=self.make_run(messages,input_format='d_tcp_v1');m=load_completed_run(r.run_dir)
        _,s=self.session(Path(r.run_dir),m)
        self.assertEqual(m['input']['collection_software'],UNKNOWN)
        self.assertEqual(s['collection_software_version'],'');self.assertIsNone(r.compensated_df)

    def test_manifest_collection_contract_types_and_missing_fields(self):
        variants=[None,True,1,'unknown',{},dict(UNKNOWN,version=None),dict(UNKNOWN,version=True),
            dict(UNKNOWN,version=1),dict(UNKNOWN,version='unknown'),dict(UNKNOWN,status='known'),dict(UNKNOWN,source='made-up'),dict(UNKNOWN,contract_version=1)]
        for i,value in enumerate([*variants,'ABSENT']):
            with self.subTest(value=value):
                r=self.make_run();run,m=self.clone(r)
                if value=='ABSENT':m['input'].pop('collection_software',None)
                else:m['input']['collection_software']=value
                self.save_manifest(run,m);self.reject_both(run)

    def test_provenance_collection_contract_types_and_missing_fields(self):
        for value in (None,True,1,'unknown',{},dict(UNKNOWN,version='different'),'ABSENT'):
            with self.subTest(value=value):
                r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
                if value=='ABSENT':s['data_provenance']['adapter'].pop('collection_software',None)
                else:s['data_provenance']['adapter']['collection_software']=value
                self.save_session(run,m,a,s);self.reject_both(run)


def invalid_top(value,missing=False):
    def test(self):
        r=self.make_run();run,m=self.clone(r);a,s=self.session(run,m)
        if missing:s.pop('collection_software_version',None)
        else:s['collection_software_version']=value
        self.save_session(run,m,a,s);self.reject_both(run)
    return test

for name,value in [('null',None),('bool_true',True),('bool_false',False),('number',1),('float',1.2),('literal_unknown','unknown'),('whitespace',' '),('illegal_string','invalid\nversion')]:
    setattr(CollectionVersionTests,'test_t4_top_'+name,invalid_top(value))
CollectionVersionTests.test_t4_top_missing=invalid_top(None,True)

if __name__=='__main__':unittest.main(verbosity=2)
