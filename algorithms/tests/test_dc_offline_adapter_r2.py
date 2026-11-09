"""R2 failure-first contracts; subtests do not inflate registered counts."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from algorithms.tests.test_dc_offline_adapter_r1 import R1Base,recording,imu,DEV
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from dc_offline_adapter import OfflineImuAdapter,UnitConverter,DeviceIdMapper,AdapterError

def change_gen(events,gen,offset=0):
    result=[]
    for event in events:
        e=dict(event,connection_gen=gen)
        if e.get('event_type')=='imu_sample':
            e['device_ms']+=offset;e['seq']=(e['seq']+offset//20)%65536
        e['timestamp_pc_ms']+=offset
        result.append(e)
    return result

def control(kind,gen=1,**extra):
    return dict(event_type=kind,device_id=DEV,connection_gen=gen,timestamp_pc_ms=180,**extra)

class LifecycleTests(R1Base):
    def test_stale_disconnect_does_not_close_current_generation(self):
        self.check_stale('disconnect')
    def test_stale_sync_does_not_replace_current_sync(self):
        self.check_stale('device_sync',quality='DEGRADED')
    def test_stale_gap_does_not_split_current_generation(self):
        self.check_stale('data_gap')
    def test_stale_degraded_does_not_degrade_current_generation(self):
        self.check_stale('device_degraded')
    def test_stale_reconnect_does_not_split_current_generation(self):
        self.check_stale('reconnect')
    def check_stale(self,kind,**data):
        events=change_gen(recording(n=40),2)
        baseline=self.run_adapter(events)
        events.insert(22,control(kind,1,**data))
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),len(baseline.filtered_df))
        self.assertEqual(len(r.segments),1)
        self.assertEqual(r.segments[0]['time_sync_quality'],baseline.segments[0]['time_sync_quality'])
        self.assertTrue(any(x['reason']=='stale_connection_gen' for x in r.event_diagnostics))
    def test_unknown_generation_control_is_not_current(self):
        events=recording(n=40);e=control('disconnect');e.pop('connection_gen');events.insert(22,e)
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),20)
        self.assertTrue(any(x['reason']=='missing_connection_gen' for x in r.event_diagnostics))
    def test_eight_then_reconnect_only_twelve_more_warmup(self):
        a=recording(n=8);b=change_gen(recording(n=32),2,160)
        r=self.run_adapter(a+[control('disconnect')]+b)
        self.assertEqual(len(r.filtered_df),20)
        self.assertEqual([x['filter_reason'] for x in r.sample_provenance].count('warmup_filtered'),20)
    def test_completed_warmup_is_not_restarted_after_reconnect(self):
        r=self.run_adapter(recording(n=25)+[control('disconnect')]+change_gen(recording(n=25),2,500))
        self.assertEqual(len(r.filtered_df),30)
    def test_config_boundary_does_not_restart_sensor_boot(self):
        events=recording(n=8);b=change_gen(recording(n=32),1,160);b[1]['range_profile']=1
        r=self.run_adapter(events+b[1:])
        self.assertEqual(len(r.filtered_df),20)
        self.assertEqual(len(r.segments),2)
    def test_time_gap_splits_calibration_not_warmup(self):
        events=recording(n=40)
        for e in events[10:]:e['device_ms']+=1000;e['timestamp_pc_ms']+=1000
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),20)
        self.assertGreaterEqual(len(r.segments),2)
    def test_new_boot_restarts_warmup(self):
        r=self.run_adapter(recording(n=25)+recording(boot=2,gen=2,n=25))
        self.assertEqual(len(r.filtered_df),10)
    def test_retired_boot_late_frame_is_rejected(self):
        events=recording(n=25)+recording(boot=2,gen=2,n=25)+[imu(200,boot=1,gen=3)]
        r=self.run_adapter(events)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'retired_boot')
        self.assertEqual(len(r.filtered_df),10)

class StrictValueTests(R1Base):
    def test_int16_axes_reject_boolean_fraction_string_and_overflow(self):
        for value in (True,1.25,'5',32768,-32769,float('nan'),float('inf')):
            with self.subTest(value=value):
                with self.assertRaises(AdapterError):UnitConverter().convert_imu((value,0,1000),(0,0,0),None)
                with self.assertRaises(AdapterError):UnitConverter().convert_imu((0,0,1000),(value,0,0),None)
    def test_exact_axis_count(self):
        for axes in ([],[0],[0,0],[0,0,0,0],'123'):
            with self.subTest(axes=axes):
                with self.assertRaises(AdapterError):UnitConverter().convert_imu(axes,[0,0,0],None)
                with self.assertRaises(AdapterError):UnitConverter().convert_imu([0,0,1000],None,axes)
    def test_dps_no_rescale_and_reject_invalid_values(self):
        self.assertEqual(UnitConverter().convert_imu([0,0,1000],None,[1.2,-2.3,0])[1],(1.2,-2.3,0))
        for bad in (True,'1.2',float('nan'),float('inf'),4000):
            with self.subTest(bad=bad):
                with self.assertRaises(AdapterError):UnitConverter().convert_imu([0,0,1000],None,[bad,0,0])
    def test_dual_gyro_fields_require_consistency(self):
        self.assertEqual(UnitConverter().convert_imu([0,0,1000],[12,0,0],[1.2,0,0])[1],(1.2,0,0))
        with self.assertRaises(AdapterError):UnitConverter().convert_imu([0,0,1000],[12,0,0],[99,0,0])
    def test_nonstandard_json_constant_and_duplicate_keys_rejected(self):
        for text in ('{"event_type":"imu_sample","x":NaN}','{"x":Infinity}','{"x":1,"x":2}'):
            with self.subTest(text=text):
                p=self.root/'bad.jsonl';p.write_text(text)
                with self.assertRaises(AdapterError):OfflineImuAdapter().adapt(p,self.root/'outputs')
    def test_invalid_jsonl_numeric_row_is_auditable(self):
        events=recording(n=30);events[5]['acc_mg']=[1.5,0,1000]
        r=self.run_adapter(events)
        self.assertEqual(len(r.standard_df),29)
        self.assertTrue(any('int16' in x['reason'] for x in r.event_diagnostics))
    def test_mapper_rejects_nonhex_and_uint32_exhaustion(self):
        for value in ('NOTHEX','',123,True,'A'*18):
            with self.subTest(value=value):
                with self.assertRaises(AdapterError):DeviceIdMapper().map(value)
        mapper=DeviceIdMapper();mapper._next_alias=2**32
        with self.assertRaises(AdapterError):mapper.map(DEV)
    def test_tcp_identity_must_be_sixteen_hex_characters(self):
        msg=dict(v=1,kind='event',name='imu.sample',data=dict(device_id='AB12',connection_gen=1,seq=1,device_ms=20,acc_mg=[0,0,1000],gyro_dps=[0,0,0]))
        with self.assertRaises(AdapterError):self.run_adapter([msg],input_format='d_tcp_v1')
    def test_range_profile_encoding_only(self):
        events=recording();events[1]['range_profile']=256
        r=self.run_adapter(events)
        self.assertIsNone(r.compensated_df)
        self.assertTrue(any('range_profile' in x['reason'] for x in r.event_diagnostics))

class SequenceTimeTests(R1Base):
    def test_wrap_is_not_duplicate(self):
        events=recording(n=4)
        for i,e in enumerate(events[2:]):e['seq']=(65534+i)%65536
        r=self.run_adapter(events,warmup_config=StartupWarmupConfig(warmup_imu_samples=0))
        self.assertEqual(len(r.filtered_df),4)
        self.assertTrue(r.sample_provenance[2]['sequence_diagnostics']['wrap'])
    def test_nonadjacent_duplicate_cannot_enter_calibration(self):
        events=recording(n=30);events.append(dict(events[7]))
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),10)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'duplicate_frame')
    def test_same_seq_different_payload_is_quarantined(self):
        events=recording(n=30);bad=dict(events[7],gyro_deci_dps=[99,0,0]);events.append(bad)
        r=self.run_adapter(events)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'seq_payload_conflict')
        self.assertEqual(len(r.filtered_df),10)
    def test_out_of_order_is_not_valid_sample(self):
        events=recording(n=30);events[-1]['seq']=50000
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),9)
    def test_gap_is_ambiguous_not_proof_of_imu_loss(self):
        events=recording(n=3);events[3]['seq']=4;events[4]['seq']=5
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        d=r.sample_provenance[1]['sequence_diagnostics']
        self.assertEqual(d['gap_assessment'],'unknown_control_or_loss')
        self.assertFalse(d['full_uplink_audit'])
    def test_control_notifications_do_not_advance_imu_ordinal(self):
        events=recording(n=3);events[3]['seq']=2;events[4]['seq']=3
        events.insert(3,control('status',seq=1))
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertEqual(r.standard_df.sequence.tolist(),[0,1,2])
    def test_long_sequence_crosses_wrap_and_cache_eviction(self):
        events=recording(n=65540);events.append(dict(events[2]))
        r=self.run_adapter(events,skip_bias=True,dedup_window=64)
        self.assertEqual(len(r.filtered_df),65520)
        self.assertNotEqual(r.sample_provenance[-1]['filter_reason'],'passed')
        self.assertLessEqual(r.integrity_state['max_sequence_cache_entries'],64)
    def test_same_boot_timestamp_regression_is_quarantined(self):
        events=recording(n=30);events[-1]['device_ms']=0
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),9)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'timestamp_regressive')
    def test_sync_summary_expiry_and_degradation(self):
        events=recording(n=3)
        events.insert(2,control('device_sync',quality='GOOD',offset_ms=0,rtt_ms=2,measured_pc_ms=0))
        for e in events:
            if e['event_type']=='imu_sample':e['received_pc_ms']=40001
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertEqual(r.sample_provenance[-1]['time_sync_quality'],'stale')
    def test_fresh_sync_is_only_an_estimate(self):
        events=recording(n=3)
        events.insert(2,control('device_sync',quality='GOOD',offset_ms=0,rtt_ms=2,measured_pc_ms=0))
        for e in events:
            if e['event_type']=='imu_sample':e['received_pc_ms']=e['device_ms']+10
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertEqual(r.sample_provenance[-1]['time_sync_quality'],'good_estimate')
        self.assertFalse(r.sample_provenance[-1]['precise_hardware_sync_verified'])
    def test_gap_threshold_uses_confirmed_sample_hz(self):
        events=recording(n=8);events[1]['sample_hz']=10
        for i,e in enumerate(events[2:]):e['device_ms']=i*100;e['timestamp_pc_ms']=i*100
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True,gap_factor=5)
        self.assertEqual(len(r.segments),1)
        self.assertEqual(r.sample_provenance[-1]['gap_threshold_ms'],500)
    def test_device_to_pc_domain_change_is_not_precise_sampling(self):
        events=recording(n=30);events[-1].pop('device_ms');events[-1]['pc_ms']=999999
        r=self.run_adapter(events)
        self.assertEqual(r.sample_provenance[-1]['time_domain'],'pc_mapped')
        self.assertIsNone(r.sample_provenance[-1]['compensated_csv_row'])

class SessionConsumerTests(R1Base):
    def contract(self):return importlib.import_module('dc_offline_contract')
    def test_session_actual_roundtrip_and_schema_validation(self):
        from recording_session import load_session
        r=self.run_adapter();m=self.manifest(r)
        sessions=[a for a in m['artifacts'] if a['type']=='recording_session']
        self.assertEqual(len(sessions),1)
        s,findings=load_session(str(Path(r.run_dir)/sessions[0]['path']))
        self.assertFalse([f for f in findings if f.severity=='ERROR'])
        self.assertEqual(s.data_provenance['adapter']['run_id'],r.run_id)
        self.assertEqual(s.firmware_version,'');self.assertEqual(s.ground_truth_file,'')
        self.assertEqual(s.wearing_pose,'');self.assertEqual(s.synchronization_method,'unknown')
    def test_manifest_consumer_verifies_all_hashes(self):
        r=self.run_adapter();consumer=self.contract()
        self.assertEqual(consumer.load_completed_run(r.run_dir)['run_id'],r.run_id)
        with (Path(r.run_dir)/'standard_imu.csv').open('ab') as f:f.write(b'tamper')
        with self.assertRaises(ValueError):consumer.load_completed_run(r.run_dir)
    def test_manifest_consumer_rejects_incomplete_run(self):
        p=self.root/'incomplete';p.mkdir();(p/'compensated_imu.csv').write_text('old')
        with self.assertRaises(ValueError):self.contract().load_completed_run(p)
    def test_consumer_rejects_cross_run_or_path_escape(self):
        r=self.run_adapter();p=Path(r.run_dir)/'manifest.json';m=json.loads(p.read_text())
        m['run_id']='another-run';p.write_text(json.dumps(m))
        with self.assertRaises(ValueError):self.contract().load_completed_run(r.run_dir)
    def test_failed_segment_cannot_be_consumed_as_compensation(self):
        r=self.run_adapter(recording(stationary=False))
        with self.assertRaises(ValueError):self.contract().consume_compensation(r.run_dir,r.segments[0]['segment_id'])
    def test_successful_segment_compensation_consumer(self):
        r=self.run_adapter()
        path=self.contract().consume_compensation(r.run_dir,r.segments[0]['segment_id'])
        self.assertTrue(Path(path).is_file())
    def test_unknown_session_fields_are_not_fabricated(self):
        r=self.run_adapter([imu(i) for i in range(30)])
        m=self.manifest(r)
        self.assertTrue(m['session_validation'])
        self.assertTrue(any(s['errors'] for s in m['session_validation']))
        self.assertIsNone(r.compensated_df)

from startup_warmup_filter import StartupWarmupConfig

class AdditionalEvidenceTests(R1Base):
    def test_unknown_boot_reconnect_does_not_lose_retirement_evidence(self):
        events=recording(n=25)+[control('reconnect',2)]+recording(boot=2,gen=2,n=25)+[imu(200,boot=1,gen=3)]
        r=self.run_adapter(events)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'retired_boot')
        self.assertEqual(len(r.filtered_df),10)
        self.assertEqual(r.integrity_state['active_boot_warmup_states'],1)

    def test_uncorrelated_future_control_cannot_replace_current_generation(self):
        events=recording(n=40);events.insert(22,control('device_sync',3,quality='GOOD'))
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),20)
        self.assertEqual(len(r.segments),1)
        self.assertTrue(any(e['reason']=='unestablished_connection_gen' for e in r.event_diagnostics))

    def test_invalid_current_config_revokes_previous_confirmation(self):
        events=recording(n=180);bad=control('config',sample_hz=50,range_profile=256,confirmed=True)
        events.insert(82,bad)
        r=self.run_adapter(events)
        self.assertEqual(len(r.segments),2)
        self.assertFalse(r.segments[-1]['trusted'])
        self.assertTrue(all(s['compensated_csv_row'] is None for s in r.sample_provenance[80:]))

    def test_generation_unknown_config_cannot_confirm_current_sensor(self):
        events=recording(n=180);events[1].pop('connection_gen')
        r=self.run_adapter(events)
        self.assertIsNone(r.compensated_df)
        self.assertTrue(any(e['reason']=='missing_connection_gen' for e in r.event_diagnostics))

    def test_unsupported_a22_cache_size_rejected_explicitly(self):
        with self.assertRaises(AdapterError):
            OfflineImuAdapter(warmup_config=StartupWarmupConfig(max_seen_seqs=65537))

    def test_a22_cache_eviction_does_not_restart_fixed_n(self):
        r=self.run_adapter(recording(n=50),warmup_config=StartupWarmupConfig(max_seen_seqs=4))
        self.assertEqual(len(r.filtered_df),30)
        self.assertEqual(sum(s['filter_reason']=='warmup_filtered' for s in r.sample_provenance),20)

    def test_old_boot_working_states_are_reclaimed(self):
        events=[]
        for boot in range(1,8):events+=recording(boot=boot,gen=boot,n=25)
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),35)
        self.assertEqual(r.integrity_state['active_boot_warmup_states'],1)
        self.assertEqual(r.integrity_state['active_sequence_streams'],1)

    def test_evicted_old_frame_remains_ambiguous_and_quarantined(self):
        events=recording(n=40);events.append(dict(events[2]))
        r=self.run_adapter(events,dedup_window=4)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'out_of_order_or_window_expired')
        self.assertEqual(len(r.filtered_df),20)

    def test_duplicate_timestamp_is_quarantined(self):
        events=recording(n=30);events[-1]['device_ms']=events[-2]['device_ms']
        r=self.run_adapter(events)
        self.assertEqual(r.sample_provenance[-1]['filter_reason'],'timestamp_duplicate')
        self.assertEqual(len(r.filtered_df),9)

    def test_old_generation_imu_does_not_advance_current_clock(self):
        events=change_gen(recording(n=40),2)
        events.insert(25,imu(500,gen=1))
        r=self.run_adapter(events)
        self.assertEqual(len(r.filtered_df),20)
        self.assertEqual(r.sample_provenance[23]['filter_reason'],'stale_connection_gen')

    def test_sync_degraded_missing_and_large_pc_offset(self):
        events=recording(n=4)
        events.insert(4,control('device_sync',quality='DEGRADED'))
        for e in events:
            if e['event_type']=='imu_sample':e.update(pc_ms=e['device_ms']+1e9,received_pc_ms=e['device_ms']+1e9+100)
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertEqual(r.sample_provenance[0]['time_sync_quality'],'unknown')
        self.assertEqual(r.sample_provenance[-1]['time_sync_quality'],'degraded')
        self.assertEqual(r.standard_df.timestamp_ms.tolist(),[0,20,40,60])
        self.assertTrue(all(not s['precise_hardware_sync_verified'] for s in r.sample_provenance))

    def test_two_devices_have_independent_time_origins(self):
        a=recording();b=recording()
        for e in b:
            e['device_id']='0000000000000002'
            if e['event_type']=='imu_sample':e['device_ms']+=500000
        r=self.run_adapter(a+b)
        self.assertEqual([s['calibration_status'] for s in r.segments],['success','success'])
        self.assertEqual(r.sample_provenance[180]['sampling_timestamp_ms'],500000)
        self.assertEqual(r.sample_provenance[180]['export_time_domain'],'offline_segment_concatenation')

    def test_tick_rollover_evidence_and_contradiction(self):
        events=recording(n=3)
        for i,e in enumerate(events[2:]):e.update(device_ms=(1<<32)-20+i*20,tick_ms=((1<<32)-20+i*20)%(1<<32))
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertEqual(r.sample_provenance[1]['tick_ms'],0)
        events[-1]['tick_ms']=99
        r=self.run_adapter(events,skip_warmup=True,skip_bias=True)
        self.assertTrue(any('rollover evidence inconsistent' in e['reason'] for e in r.event_diagnostics))
        self.assertEqual(len(r.standard_df),2)

    def test_scalar_bool_string_and_huge_int_are_quarantined(self):
        for field,value in [('seq',True),('boot_id','1'),('connection_gen',-1),('device_ms',1.5),('pc_ms',10**400)]:
            with self.subTest(field=field):
                events=recording(n=30);events[5][field]=value
                r=self.run_adapter(events)
                self.assertEqual(len(r.standard_df),29)
                self.assertTrue(any(not e['accepted'] for e in r.event_diagnostics))

    def test_manifest_consumer_rejects_path_escape(self):
        from dc_offline_contract import load_completed_run
        r=self.run_adapter();p=Path(r.run_dir)/'manifest.json';m=self.manifest(r)
        m['artifacts'][0]['path']='../outside.csv';p.write_text(json.dumps(m))
        with self.assertRaises(ValueError):load_completed_run(r.run_dir)

    def test_manifest_failed_status_is_not_completed(self):
        from dc_offline_contract import load_completed_run
        r=self.run_adapter();p=Path(r.run_dir)/'manifest.json';m=self.manifest(r)
        m['status']='failed';p.write_text(json.dumps(m))
        with self.assertRaises(ValueError):load_completed_run(r.run_dir)

    def test_manifest_and_session_artifact_hash_binding_cannot_diverge(self):
        from dc_offline_contract import load_completed_run
        r=self.run_adapter();run=Path(r.run_dir);m=self.manifest(r)
        a=next(a for a in m['artifacts'] if a['path']=='standard_imu.csv')
        target=run/a['path'];target.write_bytes(target.read_bytes()+b'\n')
        a['sha256']=hashlib.sha256(target.read_bytes()).hexdigest()
        (run/'manifest.json').write_text(json.dumps(m))
        with self.assertRaises(ValueError):load_completed_run(run)

    def test_manifest_segment_cannot_change_session_calibration_scope(self):
        from dc_offline_contract import load_completed_run
        r=self.run_adapter();m=self.manifest(r);m['segments'][0]['boot_id']=999
        (Path(r.run_dir)/'manifest.json').write_text(json.dumps(m))
        with self.assertRaises(ValueError):load_completed_run(r.run_dir)

    def test_raw_sha_and_original_bytes_preserved_in_session_consumer(self):
        from dc_offline_contract import load_completed_run
        events=recording();p=self.root/'raw.jsonl'
        raw=('\n'.join(json.dumps(e) for e in events)+'\r\n\n').encode();p.write_bytes(raw)
        r=OfflineImuAdapter().adapt(p,self.root/'out')
        m=load_completed_run(r.run_dir)
        self.assertEqual(p.read_bytes(),raw)
        self.assertEqual((Path(r.run_dir)/'events.jsonl').read_bytes(),raw)
        self.assertEqual(m['input']['sha256'],hashlib.sha256(raw).hexdigest())

    def test_actual_d_tcp_to_current_cpp_and_session_consumer(self):
        import asyncio,subprocess
        from bridge.config import BridgeConfig
        from bridge.ble_scanner import DeviceScanner
        from bridge.device_manager import DeviceManager
        from bridge.simulator import SimulatedRadio
        from bridge.tcp_server import BridgeServer
        from dc_offline_contract import load_completed_run,consume_compensation
        async def exercise():
            cfg=BridgeConfig(tcp_port=0,log_path='',scan_seconds=.01)
            radio=SimulatedRadio(1)
            manager=DeviceManager(cfg,scanner=DeviceScanner(scanner_factory=radio.scanner_factory),client_factory=radio.client_factory)
            server=BridgeServer(cfg,manager=manager,radio=radio);messages=[];counter=0
            try:
                await server.start();rd,wr=await asyncio.open_connection('127.0.0.1',server.port)
                async def read():
                    x=json.loads(await asyncio.wait_for(rd.readline(),5));messages.append(x);return x
                async def request(method,params):
                    nonlocal counter
                    counter+=1;rid=str(counter);request=dict(v=1,kind='request',id=rid,method=method,params=params)
                    wr.write((json.dumps(request)+'\n').encode());await wr.drain()
                    while True:
                        x=await read()
                        if x.get('id')==rid and x.get('stage')=='result':
                            self.assertTrue(x['ok'],x);return x['result']
                await read();await request('controller.attach',dict(controller_id='r2-cross-contract'))
                await request('state.snapshot',dict(revision=0,game=dict(round_id=0,play_epoch=0,state='LOBBY'),players=[]))
                found=await request('scan.start',dict(seconds=.01))
                d=await request('device.connect',dict(discovery_id=found['devices'][0]['discovery_id']))
                await request('state.snapshot',dict(revision=1,game=dict(round_id=1,play_epoch=0,state='PLAYING'),players=[dict(device_id=d['device_id'],player_id=1,joined=True,participation='ACTIVE')]))
                while sum(x.get('name')=='imu.sample' for x in messages)<5:await read()
                wr.close();await wr.wait_closed()
            finally:await server.close()
            return messages
        messages=asyncio.run(exercise())
        r=self.run_adapter(messages,input_format='d_tcp_v1');run=Path(r.run_dir)
        samples=[x['data'] for x in messages if x.get('name')=='imu.sample']
        self.assertEqual(len(r.standard_df),len(samples))
        self.assertEqual(r.standard_df.gy_dps.tolist(),[s['gyro_dps'][1] for s in samples])
        self.assertEqual(load_completed_run(run)['input']['source_format'],'d_tcp_v1')
        self.assertIsNone(r.compensated_df)
        with self.assertRaises(ValueError):consume_compensation(run,r.segments[0]['segment_id'])
        tool=os.environ.get('MOTIONBEAT_REPLAY_TOOL')
        self.assertTrue(tool and Path(tool).is_file(),'current R2 build required')
        p=subprocess.run([tool,'--input',str(run/'standard_imu.csv'),'--output',str(self.root/'replay'),'--data-source','synthetic'],capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)

if __name__=='__main__':unittest.main(verbosity=2)
