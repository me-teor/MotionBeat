"""Permanent F1 regressions: graph, semantics and rejected-event state isolation."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from algorithms.tests.test_dc_offline_adapter_r1 import recording,imu,DEV
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from dc_offline_adapter import OfflineImuAdapter
from dc_offline_contract import load_completed_run,consume_compensation,SequenceAudit

FIXTURES=Path(__file__).resolve().parent/'fixtures'

class F1Base(unittest.TestCase):
    def setUp(self):
        directory=os.environ.get('MOTIONBEAT_F1_TMP')
        if directory:Path(directory).mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(prefix='motionbeat-f1-',dir=directory)
        self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.counter=0

    def adapt(self,events=None,**kwargs):
        self.counter+=1;p=self.root/f'input-{self.counter}.jsonl'
        raw=(''.join(json.dumps(e,allow_nan=False)+'\n' for e in (recording() if events is None else events))).encode()
        p.write_bytes(raw)
        r=OfflineImuAdapter(**kwargs).adapt(p,self.root/'runs')
        self.assertEqual(p.read_bytes(),raw)
        return r

    def r3_fixture(self,name):
        # Same input objects as the independent R3 reproductions, without a
        # dependency on one developer's historical evidence directory.
        dev='1020304050607080'
        def controls(boot=40,gen=3):
            return [dict(event_type='hello',device_id=dev,boot_id=boot,connection_gen=gen,timestamp_pc_ms=900000),
                dict(event_type='config',device_id=dev,connection_gen=gen,timestamp_pc_ms=900000,
                    sample_hz=100,range_profile=0,mode='RAW_IMU',confirmed=True)]
        def sample(i=0,boot=40,gen=3,start=10000,seqstart=0,bias=(13,-7,2)):
            return dict(event_type='imu_sample',device_id=dev,boot_id=boot,connection_gen=gen,
                timestamp_pc_ms=900000+i*11,received_pc_ms=900001+i*11,device_ms=start+i*10,
                seq=(seqstart+i)%65536,acc_mg=[120,-160,980],gyro_deci_dps=list(bias))
        if name=='b-degraded-boot-reuse.jsonl':
            high=0x80000037
            return (controls(high)+[sample(i,boot=high) for i in range(160)]+
                controls(high,4)+[sample(i,boot=high,gen=4,start=50000,seqstart=300,bias=(28,0,0)) for i in range(160)])
        events=controls()+[sample(i) for i in range(160)]
        if name=='time-sequence-poison.jsonl':
            bad=sample(1000,start=0);bad.update(device_ms=1,seq=10000)
        elif name=='unknown_hello.jsonl':
            bad=dict(event_type='hello',device_id=dev,boot_id=999,timestamp_pc_ms=999999)
        elif name=='missing_seq_new_boot.jsonl':
            bad=sample(boot=999);bad.pop('seq')
        else:raise ValueError('unknown saved reproduction name')
        return events+[bad]+[sample(i,start=11600,seqstart=160) for i in range(10)]

    def manifest(self,r):return json.loads((Path(r.run_dir)/'manifest.json').read_text(encoding='utf-8'))

    def clone(self,r):
        self.counter+=1;run=self.root/f'copy-{self.counter}'/Path(r.run_dir).name
        shutil.copytree(r.run_dir,run)
        return run,json.loads((run/'manifest.json').read_text(encoding='utf-8'))

    def save_manifest(self,run,m):(run/'manifest.json').write_text(json.dumps(m,allow_nan=False),encoding='utf-8')

    def session(self,run,m):
        a=next(a for a in m['artifacts'] if a['type']=='recording_session')
        return a,json.loads((run/a['path']).read_text(encoding='utf-8'))

    def save_session(self,run,a,s):
        p=run/a['path'];p.write_text(json.dumps(s,allow_nan=False),encoding='utf-8')
        a.update(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size)

    def reject_both(self,run,segment='segment-000001'):
        with self.assertRaises(ValueError):load_completed_run(run)
        with self.assertRaises(ValueError):consume_compensation(run,segment)

class SessionGraphTests(F1Base):
    def test_missing_session_declaration_and_file_rejected_by_both(self):
        r=self.adapt();run,m=self.clone(r);a,_=self.session(run,m)
        m['artifacts'].remove(a);(run/a['path']).unlink();self.save_manifest(run,m);self.reject_both(run)

    def test_missing_other_segment_session_blocks_whole_run(self):
        r=self.adapt(recording()+recording(boot=2,gen=2));run,m=self.clone(r)
        a=[a for a in m['artifacts'] if a['type']=='recording_session'][1]
        m['artifacts'].remove(a);(run/a['path']).unlink();self.save_manifest(run,m);self.reject_both(run)

    def test_duplicate_session_at_extra_path_rejected(self):
        r=self.adapt();run,m=self.clone(r);a,s=self.session(run,m)
        b=dict(a,path='sessions/duplicate/recording_session.json');p=run/b['path'];p.parent.mkdir();p.write_bytes((run/a['path']).read_bytes())
        m['artifacts'].append(b);self.save_manifest(run,m);self.reject_both(run)

    def test_extra_unlisted_physical_session_rejected(self):
        r=self.adapt();run,m=self.clone(r);a,_=self.session(run,m)
        p=run/'sessions/unlisted/recording_session.json';p.parent.mkdir();p.write_bytes((run/a['path']).read_bytes())
        self.reject_both(run)

    def test_duplicate_segment_ids_rejected(self):
        r=self.adapt();run,m=self.clone(r);m['segments'].append(copy.deepcopy(m['segments'][0]))
        self.save_manifest(run,m);self.reject_both(run)

    def test_extra_unowned_session_rejected(self):
        r=self.adapt();run,m=self.clone(r);a,s=self.session(run,m)
        s['data_provenance']['adapter']['segment_id']='segment-999999'
        self.save_session(run,a,s);self.save_manifest(run,m);self.reject_both(run)

    def test_noncanonical_session_path_rejected(self):
        r=self.adapt();run,m=self.clone(r);a,_=self.session(run,m)
        p=run/'elsewhere.json';p.write_bytes((run/a['path']).read_bytes());(run/a['path']).unlink();a['path']='elsewhere.json'
        self.save_manifest(run,m);self.reject_both(run)

    def test_missing_session_validation_rejected(self):
        r=self.adapt();run,m=self.clone(r);m['session_validation']=[];self.save_manifest(run,m);self.reject_both(run)

    def test_duplicate_session_validation_rejected(self):
        r=self.adapt();run,m=self.clone(r);m['session_validation']*=2;self.save_manifest(run,m);self.reject_both(run)

    def test_extra_session_validation_rejected(self):
        r=self.adapt();run,m=self.clone(r);v=dict(m['session_validation'][0],segment_id='segment-999999')
        m['session_validation'].append(v);self.save_manifest(run,m);self.reject_both(run)

    def test_actual_schema_error_cannot_be_claimed_success(self):
        r=self.adapt([imu(i) for i in range(30)]);run,m=self.clone(r)
        m['session_validation'][0].update(errors=[],status='schema_valid_with_unknown_hardware')
        self.save_manifest(run,m);self.reject_both(run)

    def test_honest_unknown_schema_diagnostic_is_loadable_not_compensated(self):
        r=self.adapt([imu(i) for i in range(30)]);m=load_completed_run(r.run_dir)
        self.assertTrue(m['session_validation'][0]['errors'])
        with self.assertRaises(ValueError):consume_compensation(r.run_dir,'segment-000001')

    def test_valid_successful_session_still_consumes(self):
        r=self.adapt();self.assertEqual(load_completed_run(r.run_dir)['run_id'],r.run_id)
        self.assertTrue(consume_compensation(r.run_dir,'segment-000001').is_file())

    def test_validation_path_must_be_canonical(self):
        r=self.adapt();run,m=self.clone(r);m['session_validation'][0]['path']='foreign.json'
        self.save_manifest(run,m);self.reject_both(run)

class SessionSemanticTests(F1Base):
    def test_boolean_cannot_alias_integer_context_bindings(self):
        for path,value in [(('boot_id',),True),(('connection_gen',),True),
                           (('config_epoch',),True),(('configuration','range_profile'),False)]:
            with self.subTest(path=path):
                r=self.adapt();run,m=self.clone(r);a,s=self.session(run,m)
                node=s['data_provenance']['adapter']['segment']
                for key in path[:-1]:node=node[key]
                node[path[-1]]=value
                self.save_session(run,a,s);self.save_manifest(run,m);self.reject_both(run)

    def test_manifest_classification_must_agree(self):
        r=self.adapt();run,m=self.clone(r);m['input']['source_classification']='unknown'
        self.save_manifest(run,m);self.reject_both(run)
    def test_manifest_format_version_must_agree(self):
        r=self.adapt();run,m=self.clone(r);m['input']['format_version']=2;self.save_manifest(run,m);self.reject_both(run)
    def test_manifest_source_format_must_agree(self):
        r=self.adapt();run,m=self.clone(r);m['input']['source_format']='d_tcp_v1';self.save_manifest(run,m);self.reject_both(run)
    def test_manifest_original_sha_must_match_original_bytes(self):
        r=self.adapt();run,m=self.clone(r);m['input']['sha256']='f'*64;self.save_manifest(run,m);self.reject_both(run)
    def test_missing_binding_data_artifact_cannot_weaken_validation(self):
        r=self.adapt();run,m=self.clone(r);a,s=self.session(run,m)
        s['data_provenance']['adapter']['artifacts']=[];self.save_session(run,a,s);self.save_manifest(run,m);self.reject_both(run)
    def test_unknown_hardware_fields_remain_empty(self):
        r=self.adapt();m=self.manifest(r);_,s=self.session(Path(r.run_dir),m)
        for key in ('firmware_version','wearing_pose','ground_truth_file'):self.assertEqual(s[key],'')
        self.assertEqual(s['synchronization_method'],'unknown')
        self.assertFalse(s['data_provenance']['adapter']['synchronization_error_known'])
        self.assertTrue(consume_compensation(r.run_dir,'segment-000001').is_file())

def semantic_test(path,value):
    def test(self):
        r=self.adapt();run,m=self.clone(r);a,s=self.session(run,m);node=s
        for key in path[:-1]:node=node[key]
        node[path[-1]]=value
        self.save_session(run,a,s);self.save_manifest(run,m);self.reject_both(run)
    return test

SEMANTICS={
    'recording_id':(('recording_id',),'foreign'),
    'session_id':(('session_id',),'foreign/segment-000001'),
    'device_id':(('device_id',),2),
    'raw_imu_file':(('raw_imu_file',),'foreign.jsonl'),
    'accel_unit':(('accel_unit',),'mg'),
    'gyro_unit':(('gyro_unit',),'rad/s'),
    'sample_rate_hz':(('sample_rate_hz',),777),
    'timestamp_domain':(('timestamp_domain',),'host_utc'),
    'recording_start_ms':(('recording_start_ms',),1),
    'recording_end_ms':(('recording_end_ms',),999999),
    'schema_version':(('schema_version',),'999'),
    'run_id':(('data_provenance','adapter','run_id'),'foreign'),
    'input_sha':(('data_provenance','adapter','input_sha256'),'f'*64),
    'source_format':(('data_provenance','adapter','source_format'),'d_tcp_v1'),
    'format_version':(('data_provenance','adapter','format_version'),2),
    'source_classification':(('data_provenance','adapter','source_classification'),'unknown'),
    'producer_adapter_version':(('data_provenance','adapter','adapter_version'),'unrelated-producer'),
    'segment_boot':(('data_provenance','adapter','segment','boot_id'),999),
    'segment_configuration':(('data_provenance','adapter','segment','configuration','sample_hz'),777),
}
for name,(path,value) in SEMANTICS.items():setattr(SessionSemanticTests,'test_tampered_'+name,semantic_test(path,value))

class ArtifactLengthTests(F1Base):pass
def length_test(value,missing=False):
    def test(self):
        r=self.adapt();run,m=self.clone(r);a,_=self.session(run,m)
        if missing:a.pop('bytes')
        else:a['bytes']=value
        self.save_manifest(run,m);self.reject_both(run)
    return test
for name,value in [('negative',-1),('bool',True),('string','100'),('fraction',1.5),('null',None),('mismatch',0)]:
    setattr(ArtifactLengthTests,'test_bytes_'+name,length_test(value))
ArtifactLengthTests.test_bytes_missing=length_test(None,True)

class EventTransactionTests(F1Base):
    def test_rejected_new_boot_does_not_claim_verified_association(self):
        bad=imu(0,boot=999);bad.pop('seq')
        r=self.adapt(recording(n=30)+[bad]+[imu(i) for i in range(30,40)])
        side=next(s for s in r.sample_provenance if s['boot_id']==999)
        self.assertFalse(side['boot_association_verified'])
        self.assertEqual(side['boot_reliability']['status'],'unknown')
        self.assertEqual(r.session_contexts[DEV].boot_id,1)

    def tcp_fixture(self):
        events=[dict(v=1,kind='event',name='bridge.hello',data=dict(simulated=True,server_ms=0)),
            dict(v=1,kind='event',name='device.ready',data=dict(device_id=DEV,boot_id=40,connection_gen=3)),
            dict(v=1,kind='request',id='cfg',method='device.configure',params=dict(device_id=DEV,sample_hz=50,range_profile=0,mode='RAW_IMU')),
            dict(v=1,kind='response',id='cfg',stage='result',ok=True,result=dict(configured=True))]
        for i in range(40):
            events.append(dict(v=1,kind='event',name='imu.sample',data=dict(device_id=DEV,connection_gen=3,seq=i,
                device_ms=i*20,pc_ms=i*20+100,received_pc_ms=i*20+101,acc_mg=[0,0,1000],gyro_dps=[1,0,0])))
        return events

    def test_device_ready_without_generation_cannot_change_current_boot(self):
        e=self.tcp_fixture();e.insert(34,dict(v=1,kind='event',name='device.ready',data=dict(device_id=DEV,boot_id=999)))
        r=self.adapt(e,input_format='d_tcp_v1')
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(r.session_contexts[DEV].boot_id,40)

    def test_unknown_tcp_metadata_has_no_lifecycle_authority(self):
        e=self.tcp_fixture();e.insert(34,dict(v=1,kind='event',name='unknown.device.metadata',data=dict(device_id=DEV,boot_id=999,connection_gen=4)))
        r=self.adapt(e,input_format='d_tcp_v1')
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(r.session_contexts[DEV].connection_gen,3)

    def test_future_status_and_ack_cannot_establish_a_new_boot(self):
        for kind in ('status','ack'):
            with self.subTest(kind=kind):
                e=recording(n=30)+[dict(event_type=kind,device_id=DEV,boot_id=999,connection_gen=2,seq=500,timestamp_pc_ms=10)]+[imu(i) for i in range(30,40)]
                r=self.adapt(e)
                self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)

    def test_missing_generation_reconnect_cannot_change_current_state(self):
        e=recording(n=30)+[dict(event_type='reconnect',device_id=DEV,boot_id=999,timestamp_pc_ms=10)]+[imu(i) for i in range(30,40)]
        r=self.adapt(e)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)

    def test_rejected_sequence_decision_cannot_commit(self):
        a=SequenceAudit(4);key=('device',1,1);a.observe(key,10,'original')
        rejected=a.preview(key,10,'different')
        with self.assertRaises(ValueError):a.commit(rejected)
        self.assertEqual(a.streams[key]['last'],10)
        self.assertEqual(a.streams[key]['seen'][10],'original')

    def test_r3_regressive_sequence_does_not_poison_next_ten(self):
        r=self.adapt(self.r3_fixture('time-sequence-poison.jsonl'))
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(len(r.filtered_df),150)
        self.assertEqual(r.sample_provenance[-1]['segment_id'],r.sample_provenance[0]['segment_id'])

    def test_r3_unknown_hello_does_not_retire_current_boot(self):
        r=self.adapt(self.r3_fixture('unknown_hello.jsonl'))
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(r.session_contexts['1020304050607080'].boot_id,40)

    def test_r3_missing_sequence_new_boot_does_not_retire(self):
        r=self.adapt(self.r3_fixture('missing_seq_new_boot.jsonl'))
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertTrue(any(e['reason']=='missing_seq16' for e in r.event_diagnostics))

    def test_new_boot_without_device_time_cannot_retire_current(self):
        events=recording(n=30);bad=imu(0,boot=999);bad.pop('device_ms');events.append(bad)
        events += [imu(i) for i in range(30,40)]
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)

    def test_regressive_new_generation_cannot_promote_current_generation(self):
        events=recording(n=30)+[imu(0,gen=2)]+[imu(i) for i in range(30,40)]
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(r.session_contexts[DEV].connection_gen,1)

    def test_rejected_time_before_wrap_does_not_hide_real_wrap(self):
        events=recording(n=30)
        for i,e in enumerate(events[2:]):e['seq']=65506+i
        bad=imu(0);bad['seq']=10000;events.append(bad)
        for i in range(10):
            e=imu(i+30);e['seq']=i;events.append(e)
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertTrue(r.sample_provenance[-10]['sequence_diagnostics']['wrap'])

    def test_rejected_duplicate_and_reordered_middle_frames_recover(self):
        events=recording(n=30);events += [dict(events[5]),dict(events[6],gyro_deci_dps=[99,0,0]),imu(0)]
        events += [imu(i) for i in range(30,40)]
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)
        self.assertEqual(len(r.filtered_df),20)

    def test_multidevice_poison_and_old_connection_are_isolated(self):
        other='0000000000000002';a=recording(n=40);b=recording(dev=other,n=40)
        events=a[:2]+b[:2]
        for x,y in zip(a[2:],b[2:]):events += [x,y]
        bad=imu(0);bad['seq']=10000;events += [bad,dict(imu(0),connection_gen=0)]
        for i in range(40,50):events += [imu(i),imu(i,dev=other)]
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-20:]],['passed']*20)

    def test_valid_imu_can_discover_new_boot_without_hello(self):
        events=recording(n=30)+[imu(i,boot=2,gen=2) for i in range(30)]
        events += [recording(boot=2,gen=2)[1]]+[imu(i,boot=2,gen=2) for i in range(30,180)]
        r=self.adapt(events)
        rows=[s for s in r.sample_provenance if s['boot_id']==2]
        self.assertEqual(sum(s['filter_reason']=='warmup_filtered' for s in rows),20)
        self.assertTrue(any(s['calibration_status']=='success' for s in r.segments if s['boot_id']==2))

    def test_sequence_preview_has_no_side_effect_and_commit_is_explicit(self):
        a=SequenceAudit(4);key=('device',1,1);decision=a.preview(key,65535,'a')
        self.assertEqual(a.streams,{})
        a.commit(decision)
        preview=a.preview(key,10000,'bad')
        self.assertEqual(a.streams[key]['last'],65535)
        wrap=a.preview(key,0,'b');self.assertTrue(wrap.result['wrap']);a.commit(wrap)
        with self.assertRaises(ValueError):a.commit(preview)
        self.assertEqual(a.streams[key]['last'],0)

class BootReliabilityTests(F1Base):
    def test_r3_b_degraded_reuse_is_diagnostic_only(self):
        r=self.adapt(self.r3_fixture('b-degraded-boot-reuse.jsonl'))
        self.assertTrue(all(not s['trusted'] for s in r.segments))
        self.assertIsNone(r.compensated_df)
        self.assertTrue(all(not s['allow_preprocessing'] for s in r.sample_provenance))
        self.assertTrue(all(s['boot_warmup_valid_imu_count']==0 for s in r.sample_provenance))
        self.assertEqual(set(r.standard_df.boot_id),{0x80000037})

    def test_actual_d_tcp_degraded_boot_is_untrusted(self):
        messages=json.loads((FIXTURES/'dc_offline_r3_simulated_tcp_degraded.json').read_text(encoding='utf-8'))['messages']
        r=self.adapt(messages,input_format='d_tcp_v1')
        bad=[s for s in r.segments if s['boot_id']==0x80000037]
        self.assertTrue(bad);self.assertTrue(all(not s['trusted'] for s in bad))
        self.assertTrue(all(s['boot_reliability']['status']=='unreliable' for s in bad))

    def test_unreliable_new_control_does_not_retire_reliable_boot(self):
        events=recording(n=30)+[dict(recording(boot=0x80000037,gen=2)[0])]+[imu(i) for i in range(30,40)]
        r=self.adapt(events)
        self.assertEqual([s['filter_reason'] for s in r.sample_provenance[-10:]],['passed']*10)

    def test_explicit_b_semantics_on_synthetic_source(self):
        r=self.adapt(recording(boot=0x80000037),boot_id_contract='motionbeat_b_v1')
        self.assertIsNone(r.compensated_df)
        self.assertTrue(all(s['boot_reliability']['status']=='unreliable' for s in r.segments))

    def test_opaque_high_bit_is_unknown_not_b_marker(self):
        r=self.adapt(recording(boot=0x80000037),boot_id_contract='opaque')
        self.assertIsNone(r.compensated_df)
        self.assertTrue(all(s['boot_reliability']['status']=='unknown' for s in r.segments))
        self.assertTrue(all('nvds_write' not in s['boot_reliability']['reason'] for s in r.segments))

    def test_explicit_unique_opaque_contract_does_not_interpret_high_bit(self):
        e=recording(boot=0x80000037)+recording(boot=0x80000037,gen=2)
        for x in e[182:]:
            if x.get('event_type')=='imu_sample':x['device_ms']+=3600;x['seq']+=180
        r=self.adapt(e,boot_id_contract='opaque_unique')
        self.assertEqual(sum(s['filter_reason']=='warmup_filtered' for s in r.sample_provenance),20)
        self.assertTrue(all(s['calibration_status']=='success' for s in r.segments))

    def test_reliable_b_same_boot_reconnect_does_not_rewarm(self):
        e=recording()+recording(gen=2)
        for x in e[182:]:
            if x.get('event_type')=='imu_sample':x['device_ms']+=3600;x['seq']+=180
        r=self.adapt(e,boot_id_contract='motionbeat_b_v1')
        self.assertEqual(sum(s['filter_reason']=='warmup_filtered' for s in r.sample_provenance),20)

    def test_reliable_b_boot_change_rewarms(self):
        r=self.adapt(recording()+recording(boot=2,gen=2),boot_id_contract='motionbeat_b_v1')
        self.assertEqual(sum(s['filter_reason']=='warmup_filtered' for s in r.sample_provenance),40)
        self.assertEqual([s['calibration_status'] for s in r.segments],['success','success'])

    def test_missing_boot_remains_unknown(self):
        e=[imu(i) for i in range(40)]
        for x in e:x.pop('boot_id')
        r=self.adapt(e)
        self.assertTrue(r.standard_df.boot_id.isna().all());self.assertIsNone(r.compensated_df)

    def test_unmarked_nvds_read_failure_is_explicitly_not_detectable(self):
        r=self.adapt();m=self.manifest(r)
        self.assertFalse(m['processing']['boot_reliability_limits']['nvds_read_failure_without_marker_detectable'])
        self.assertFalse(m['processing']['boot_reliability_limits']['hardware_boot_uniqueness_verified'])

if __name__=='__main__':unittest.main(verbosity=2)
