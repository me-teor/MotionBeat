"""R1 failure-first safety, scoped calibration and real D/C contract tests."""
import asyncio
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TREE = Path(__file__).resolve().parents[2] if 'algorithms' in str(Path(__file__).resolve()) else Path('D:/VC/MotionBeat_c747_a23')
sys.path[:0] = [str(TREE/'algorithms/tools'), str(TREE/'pc-bridge')]
from dc_offline_adapter import OfflineImuAdapter, AdapterError, OfflineRecordReader
from startup_warmup_filter import StartupWarmupConfig

NINE = ['device_id','sequence','timestamp_ms','ax_g','ay_g','az_g','gx_dps','gy_dps','gz_dps']
DEV = 'AABBCCDDEEFF0011'

def imu(i=0, boot=1, bias=1.0, dev=DEV, gen=1):
    return dict(event_type='imu_sample', timestamp_pc_ms=i*20, device_id=dev,
                seq=i%65536, device_ms=i*20, connection_gen=gen, boot_id=boot,
                acc_mg=[0,0,1000], gyro_deci_dps=[int(bias*10),0,0])

def recording(boot=1,bias=1.0,dev=DEV,gen=1,n=180,stationary=True):
    events=[dict(event_type='hello',device_id=dev,timestamp_pc_ms=0,boot_id=boot,connection_gen=gen),
            dict(event_type='config',device_id=dev,timestamp_pc_ms=0,connection_gen=gen,
                 sample_hz=50,range_profile=0,confirmed=True)]
    samples=[imu(i,boot,bias,dev,gen) for i in range(n)]
    if not stationary:
        for e in samples:e['acc_mg']=[500,500,500];e['gyro_deci_dps']=[300,0,0]
    return events+samples

class R1Base(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def write(self, events, name='input.jsonl'):
        p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(''.join(json.dumps(e)+'\n' for e in events),encoding='utf-8')
        return p

    def run_adapter(self,events=None,**kwargs):
        p=self.write(recording() if events is None else events)
        return OfflineImuAdapter(**kwargs).adapt(p,self.root/'outputs')

    def manifest(self,result):
        return json.loads((Path(result.run_dir)/'manifest.json').read_text(encoding='utf-8'))

class RunSafetyTests(R1Base):
    def test_raw_filename_standard_csv_and_input_under_output_are_preserved(self):
        p=self.write(recording(), 'outputs/standard_imu.csv');before=p.read_bytes()
        result=OfflineImuAdapter().adapt(p,p.parent)
        self.assertEqual(p.read_bytes(),before)
        self.assertNotEqual(Path(result.run_dir),p.parent)
        self.assertTrue((Path(result.run_dir)/'manifest.json').is_file())

    def test_existing_output_root_and_target_are_not_overwritten(self):
        root=self.root/'outputs';root.mkdir()
        sentinel=root/'standard_imu.csv';sentinel.write_bytes(b'preserve existing')
        result=self.run_adapter()
        self.assertEqual(sentinel.read_bytes(),b'preserve existing')
        self.assertNotEqual(Path(result.run_dir),root)

    def test_same_run_id_is_exclusively_reserved(self):
        p=self.write(recording());adapter=OfflineImuAdapter()
        result=adapter.adapt(p,self.root/'outputs',run_id='reserved')
        before=(Path(result.run_dir)/'manifest.json').read_bytes()
        with self.assertRaises(AdapterError):adapter.adapt(p,self.root/'outputs',run_id='reserved')
        self.assertEqual((Path(result.run_dir)/'manifest.json').read_bytes(),before)

    def test_occupied_run_directory_is_not_modified(self):
        target=self.root/'outputs'/'occupied';target.mkdir(parents=True)
        sentinel=target/'standard_imu.csv';sentinel.write_bytes(b'owned elsewhere')
        with self.assertRaises(AdapterError):
            OfflineImuAdapter().adapt(self.write(recording()),target.parent,run_id='occupied')
        self.assertEqual(sentinel.read_bytes(),b'owned elsewhere')
        self.assertFalse((target/'manifest.json').exists())

    def test_equivalent_input_target_via_hardlink_is_rejected(self):
        p=self.write(recording());run=self.root/'outputs'/'same';run.mkdir(parents=True)
        os.link(p,run/'standard_imu.csv');before=p.read_bytes()
        with self.assertRaises(AdapterError):
            OfflineImuAdapter().adapt(p,run.parent,run_id='same')
        self.assertEqual(p.read_bytes(),before)

    def test_case_variant_input_target_is_rejected(self):
        p=self.write(recording(),'outputs/case/STANDARD_IMU.CSV');before=p.read_bytes()
        with self.assertRaises(AdapterError):
            OfflineImuAdapter().adapt(p,self.root/'outputs',run_id='case')
        self.assertEqual(p.read_bytes(),before)

    def test_symbolic_equivalent_input_target_is_rejected(self):
        p=self.write(recording(),'real/link/standard_imu.csv')
        alias=self.root/'alias'
        if os.name=='nt':
            # Directory junctions exercise real Windows reparse-point resolution
            # without requiring the unavailable SeCreateSymbolicLinkPrivilege.
            process=subprocess.run(['cmd','/c','mklink','/J',str(alias),str(self.root/'real')],capture_output=True,text=True)
            self.assertEqual(process.returncode,0,process.stdout+process.stderr)
        else:
            os.symlink(self.root/'real',alias,target_is_directory=True)
        with self.assertRaisesRegex(AdapterError,'raw input'):
            OfflineImuAdapter().adapt(p,alias,run_id='link')
        self.assertTrue(p.exists())

    def test_mid_publication_failure_leaves_no_completed_manifest(self):
        p=self.write(recording());original=OfflineImuAdapter._publish_bytes
        calls=[]
        def interrupted(run,name,data,source):
            if calls:raise OSError('injected second-artifact failure')
            original(run,name,data,source);calls.append(name)
        with patch.object(OfflineImuAdapter,'_publish_bytes',side_effect=interrupted):
            with self.assertRaises(OSError):OfflineImuAdapter().adapt(p,self.root/'outputs')
        self.assertEqual(calls,['standard_imu.csv'])
        self.assertTrue(list((self.root/'outputs').rglob('standard_imu.csv')))
        self.assertFalse(list((self.root/'outputs').rglob('manifest.json')))

    def test_target_occupied_during_publication_is_preserved(self):
        p=self.write(recording());original=OfflineImuAdapter._publish_bytes
        target=self.root/'outputs'/'race'/'standard_imu.csv'
        def occupied(run,name,data,source):
            target.write_bytes(b'other task')
            return original(run,name,data,source)
        with patch.object(OfflineImuAdapter,'_publish_bytes',side_effect=occupied):
            with self.assertRaises(FileExistsError):
                OfflineImuAdapter().adapt(p,self.root/'outputs',run_id='race')
        self.assertEqual(target.read_bytes(),b'other task')
        self.assertFalse((target.parent/'manifest.json').exists())

    def test_write_failure_publishes_no_manifest(self):
        p=self.write(recording());before=p.read_bytes()
        with patch('pandas.DataFrame.to_csv',side_effect=OSError('injected disk failure')):
            with self.assertRaises((AdapterError,OSError)):
                OfflineImuAdapter().adapt(p,self.root/'outputs')
        self.assertFalse(list((self.root/'outputs').rglob('manifest.json')))
        self.assertEqual(p.read_bytes(),before)

    def test_input_changed_during_write_aborts_manifest(self):
        p=self.write(recording());original=__import__('pandas').DataFrame.to_csv
        def changed(df,*args,**kwargs):
            p.write_bytes(p.read_bytes()+b'\n')
            return original(df,*args,**kwargs)
        with patch('pandas.DataFrame.to_csv',changed):
            with self.assertRaises(AdapterError):OfflineImuAdapter().adapt(p,self.root/'outputs')
        self.assertFalse(list((self.root/'outputs').rglob('manifest.json')))

    def test_repeated_input_has_unique_run_ids_and_same_hashes(self):
        p=self.write(recording());adapter=OfflineImuAdapter()
        a=adapter.adapt(p,self.root/'outputs');b=adapter.adapt(p,self.root/'outputs')
        self.assertNotEqual(a.run_id,b.run_id)
        self.assertEqual(a.raw_record_sha256,b.raw_record_sha256)
        self.assertEqual((Path(a.run_dir)/'standard_imu.csv').read_bytes(),(Path(b.run_dir)/'standard_imu.csv').read_bytes())

    def test_manifest_has_only_current_files_and_actual_byte_hashes(self):
        r=self.run_adapter();m=self.manifest(r)
        self.assertEqual(m['run_id'],r.run_id)
        self.assertEqual(m['input']['sha256'],r.raw_record_sha256)
        self.assertEqual(m['input']['format_version'],1)
        self.assertFalse(m['processing']['skip_bias'])
        self.assertEqual(m['status'],'completed')
        self.assertEqual(m['validation_scope'],'offline_software_only')
        self.assertTrue(m['artifacts'])
        for a in m['artifacts']:
            path=Path(r.run_dir)/a['path']
            self.assertTrue(path.is_file())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),a['sha256'])
            self.assertTrue(a['type'])

    def test_failed_calibration_run_does_not_reuse_success_artifacts(self):
        good=self.run_adapter();old=(Path(good.run_dir)/'compensated_imu.csv').read_bytes()
        failed=self.run_adapter(recording(stationary=False))
        self.assertNotEqual(good.run_dir,failed.run_dir)
        self.assertFalse((Path(failed.run_dir)/'compensated_imu.csv').exists())
        self.assertEqual((Path(good.run_dir)/'compensated_imu.csv').read_bytes(),old)
        m=self.manifest(failed)
        self.assertFalse(any(a['type']=='compensated_imu' for a in m['artifacts']))
        self.assertTrue(all(s['calibration_status']!='success' for s in m['segments']))
        self.assertTrue(all(s['reason'] for s in m['segments']))

class CalibrationScopeTests(R1Base):
    def test_unknown_source_is_diagnostic_only(self):
        r=self.run_adapter(source_classification='unknown')
        self.assertIsNone(r.compensated_df)
        self.assertIn('unknown_input_source',self.manifest(r)['segments'][0]['reason'])

    def test_non_raw_sensor_mode_is_not_valid_calibration_configuration(self):
        events=recording();events[1]['mode']='STOPPED'
        r=self.run_adapter(events)
        self.assertIsNone(r.compensated_df)
        self.assertIn('configuration',self.manifest(r)['segments'][0]['reason'])

    def test_same_device_two_boots_never_produce_averaged_bias(self):
        r=self.run_adapter(recording(1,1)+recording(2,2,gen=2))
        segments=[s for s in self.manifest(r)['segments'] if s['calibration_status']=='success']
        self.assertEqual(len(segments),2)
        self.assertEqual([s['boot_id'] for s in segments],[1,2])
        self.assertEqual([s['bias']['bias_dps'][0] for s in segments],[1.0,2.0])
        self.assertTrue(all(abs(float(x))<1e-10 for x in r.compensated_df.gx_dps))

    def test_multiple_devices_have_independent_calibrations(self):
        r=self.run_adapter(recording(dev=DEV,bias=1)+recording(dev='AABBCCDDEEFF0022',bias=2))
        s=[x for x in self.manifest(r)['segments'] if x['calibration_status']=='success']
        self.assertEqual(len(s),2)
        self.assertEqual(len({x['device_id'] for x in s}),2)

    def test_unknown_boot_stays_unknown_and_blocks_calibration(self):
        events=[imu(i) for i in range(180)]
        for e in events:e.pop('boot_id')
        r=self.run_adapter(events)
        self.assertTrue(r.standard_df.boot_id.isna().all())
        self.assertIsNone(r.compensated_df)
        self.assertTrue(all(s['calibration_status']!='success' for s in self.manifest(r)['segments']))

    def test_unconfirmed_configuration_blocks_compensation(self):
        events=recording();events[1].pop('confirmed')
        r=self.run_adapter(events)
        self.assertIsNone(r.compensated_df)
        self.assertIn('configuration',self.manifest(r)['segments'][0]['reason'])

    def test_configuration_change_creates_new_bias_scope(self):
        events=recording()
        later=recording(bias=2);later[1]['range_profile']=1
        for e in later:e['timestamp_pc_ms']+=4000
        for e in later[2:]:e['device_ms']+=4000;e['seq']+=200
        r=self.run_adapter(events+later[1:])
        s=self.manifest(r)['segments']
        self.assertEqual(len(s),2)
        self.assertNotEqual(s[0]['config_epoch'],s[1]['config_epoch'])
        self.assertEqual([x['bias']['bias_dps'][0] for x in s],[1.0,2.0])

    def test_failed_segment_cannot_inherit_other_segment_bias(self):
        r=self.run_adapter(recording(1,1)+recording(2,2,gen=2,stationary=False))
        side=[json.loads(x) for x in (Path(r.run_dir)/'samples.jsonl').read_text().splitlines()]
        second=[x for x in side if x['boot_id']==2]
        self.assertTrue(second)
        self.assertTrue(all(x['calibration_status']!='success' and x['compensated_csv_row'] is None for x in second))

    def test_each_sample_has_scope_result_and_preserves_source(self):
        r=self.run_adapter(recording(1,1)+recording(2,2,gen=2))
        side=[json.loads(x) for x in (Path(r.run_dir)/'samples.jsonl').read_text().splitlines()]
        self.assertEqual(len(side),360)
        self.assertEqual(len({x['row_id'] for x in side}),360)
        segments={x['segment_id'] for x in self.manifest(r)['segments']}
        self.assertTrue(all(x['segment_id'] in segments for x in side))
        self.assertTrue(all('source_line' in x and 'seq_ble' in x and 'raw_message' in x for x in side))

    def test_timestamp_restart_without_new_boot_is_not_one_calibration(self):
        events=recording()+recording()[2:]
        r=self.run_adapter(events)
        self.assertGreaterEqual(len(self.manifest(r)['segments']),2)
        self.assertTrue(all(s['bias'] is None or s['bias']['valid_sample_count']<=160 for s in self.manifest(r)['segments']))

class TcpAndCsvTests(R1Base):
    def message(self,**data):
        d=dict(device_id='0000000000000001',connection_gen=1,seq=11,device_ms=5047,
               pc_ms=873171188.0,received_pc_ms=873171187.0,player_id=1,
               acc_mg=[381,10,1000],gyro_dps=[0.0,3.0,0.0]);d.update(data)
        return dict(v=1,kind='event',name='imu.sample',data=d)

    def test_real_tcp_envelope_preserves_units_times_and_missing_boot(self):
        r=self.run_adapter([self.message()],input_format='d_tcp_v1')
        self.assertAlmostEqual(r.standard_df.gy_dps.iloc[0],3)
        self.assertAlmostEqual(r.standard_df.ax_g.iloc[0],.381)
        self.assertTrue(r.standard_df.boot_id.isna().all())
        self.assertIsNone(r.compensated_df)
        side=json.loads((Path(r.run_dir)/'samples.jsonl').read_text().splitlines()[0])
        self.assertEqual(side['device_ms'],5047)
        self.assertEqual(side['pc_ms'],873171188.0)
        self.assertEqual(side['received_pc_ms'],873171187.0)
        self.assertEqual(side['raw_message'],self.message())

    def test_bridge_hello_is_not_device_hello(self):
        msgs=[dict(v=1,kind='event',name='bridge.hello',data=dict(simulated=True,server_ms=3)),self.message()]
        r=self.run_adapter(msgs,input_format='d_tcp_v1')
        self.assertEqual(len(r.device_mappings),1)
        self.assertTrue(r.standard_df.boot_id.isna().all())

    def test_missing_seq_and_generation_are_not_filled_with_zero(self):
        msg=self.message();msg['data'].pop('seq');msg['data'].pop('connection_gen')
        r=self.run_adapter([msg],input_format='d_tcp_v1')
        self.assertTrue(r.standard_df.seq_ble.isna().all())
        self.assertTrue(r.standard_df.connection_gen.isna().all())
        self.assertIsNone(r.compensated_df)

    def test_tcp_extensions_cannot_override_authoritative_dps_or_boot_context(self):
        r=self.run_adapter([self.message(gyro_deci_dps=[0,30,0],boot_id=99)],input_format='d_tcp_v1')
        self.assertEqual(list(r.standard_df[['gx_dps','gy_dps','gz_dps']].iloc[0]),[0,3,0])
        self.assertTrue(r.standard_df.boot_id.isna().all())
        bad=self.run_adapter([self.message(gyro_deci_dps=[999,999,999],boot_id=99)],input_format='d_tcp_v1')
        self.assertTrue(bad.standard_df.empty)
        self.assertTrue(any('disagree' in x['reason'] for x in bad.event_diagnostics))

    def test_input_mode_is_explicit_in_manifest_and_mixed_formats_rejected(self):
        r=self.run_adapter([self.message()],input_format='d_tcp_v1')
        self.assertEqual(self.manifest(r)['input']['source_format'],'d_tcp_v1')
        with self.assertRaises(AdapterError):
            self.run_adapter([self.message(),imu(1)],input_format='auto')

    def test_standard_csv_is_exact_nine_columns_in_order(self):
        r=self.run_adapter()
        with (Path(r.run_dir)/'standard_imu.csv').open(newline='') as f:
            rows=list(csv.reader(f))
        self.assertEqual(rows[0],NINE)
        self.assertTrue(all(len(x)==9 for x in rows))
        self.assertTrue(all(0<int(x[0])<=2**32-1 for x in rows[1:]))

    def test_real_replay_tool_reads_standard_csv(self):
        tool=os.environ.get('MOTIONBEAT_REPLAY_TOOL')
        self.assertTrue(tool and Path(tool).is_file(),'fresh MOTIONBEAT_REPLAY_TOOL is required; no skip')
        r=self.run_adapter(recording()+recording(boot=2,gen=2,bias=2))
        p=subprocess.run([tool,'--input',str(Path(r.run_dir)/'standard_imu.csv'),
                          '--output',str(self.root/'replay'),'--data-source','synthetic'],capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)

    def test_actual_d_tcp_producer_messages_are_supported(self):
        from bridge.config import BridgeConfig
        from bridge.ble_scanner import DeviceScanner
        from bridge.device_manager import DeviceManager
        from bridge.simulator import SimulatedRadio
        from bridge.tcp_server import BridgeServer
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
                    counter+=1;rid=str(counter)
                    wr.write((json.dumps(dict(v=1,kind='request',id=rid,method=method,params=params))+'\n').encode());await wr.drain()
                    while True:
                        x=await read()
                        if x.get('id')==rid and x.get('stage')=='result':
                            self.assertTrue(x['ok'],x);return x['result']
                await read();await request('controller.attach',dict(controller_id='r1-cross-contract'))
                await request('state.snapshot',dict(revision=0,game=dict(round_id=0,play_epoch=0,state='LOBBY'),players=[]))
                found=await request('scan.start',dict(seconds=.01))
                d=await request('device.connect',dict(discovery_id=found['devices'][0]['discovery_id']))
                await request('state.snapshot',dict(revision=1,game=dict(round_id=1,play_epoch=0,state='PLAYING'),players=[dict(device_id=d['device_id'],player_id=1,joined=True,participation='ACTIVE')]))
                while not any(x.get('name')=='imu.sample' for x in messages):await read()
                wr.close();await wr.wait_closed()
            finally:await server.close()
            return messages
        messages=asyncio.run(exercise())
        r=self.run_adapter(messages,input_format='d_tcp_v1')
        first=next(x for x in messages if x.get('name')=='imu.sample')['data']
        self.assertEqual(list(r.standard_df[['gx_dps','gy_dps','gz_dps']].iloc[0]),first['gyro_dps'])
        self.assertIsNone(r.compensated_df,'real D TCP has no confirmed sensor configuration recording')

if __name__=='__main__':unittest.main(verbosity=2)
