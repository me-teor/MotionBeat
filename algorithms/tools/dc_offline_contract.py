"""C-owned offline contracts, bounded integrity evidence and safe consumers.

No transport, classifier, hardware or A2.1/A2.2 algorithm implementation lives here.
"""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re


def strict_json_loads(text):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError(f'duplicate JSON key: {key}')
            out[key] = value
        return out
    def constant(value):
        raise ValueError(f'non-standard JSON constant: {value}')
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def uint(value, maximum, name):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f'{name}: unsigned integer encoding required (0..{maximum})')
    return value


def finite(value, name):
    try: valid=type(value) in (int,float) and math.isfinite(value)
    except OverflowError:valid=False
    if not valid:
        raise ValueError(f'{name}: finite numeric value required; bool/strings forbidden')
    return value


def axes(values, raw, name):
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError(f'{name}: exactly three axes required')
    result = []
    for value in values:
        if raw:
            if type(value) is not int or not -32768 <= value <= 32767:
                raise ValueError(f'{name}: int16 integer required')
        else:
            finite(value, name)
            if not -3276.8 <= value <= 3276.7:
                raise ValueError(f'{name}: exceeds signed-int16 deci-dps encoding range')
        result.append(value)
    return tuple(result)


def device_identity(value, tcp=False):
    pattern = r'[0-9A-Fa-f]{16}' if tcp else r'[0-9A-Fa-f]{1,16}'
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError('device_id: expected 16 hex characters for TCP, 1..16 legacy experimental hex characters')
    return value.upper()


def validate_scalar_fields(event):
    for name, maxval in [('seq',65535),('boot_id',0xFFFFFFFF),('connection_gen',0xFFFFFFFF),('player_id',65535)]:
        value = getattr(event, name)
        if value is not None:
            uint(value,maxval,name)
    if event.device_ms is not None:
        uint(event.device_ms,0xFFFFFFFFFFFFFFFF,'device_ms')
    for name in ('pc_ms','received_pc_ms','timestamp_pc_ms'):
        value = getattr(event,name)
        if value is not None and finite(value,name) < 0:
            raise ValueError(f'{name}: negative monotonic timestamp')
    tick = event.extra.get('tick_ms')
    if tick is not None:
        uint(tick,0xFFFFFFFF,'tick_ms')
        if event.device_ms is not None and event.device_ms % (1<<32) != tick:
            raise ValueError('tick_ms/device_ms rollover evidence inconsistent')
    if event.range_profile is not None:
        uint(event.range_profile,255,'range_profile')
    if event.sample_hz is not None:
        hz = finite(event.sample_hz,'sample_hz')
        if not 0 < hz <= 65535:
            raise ValueError('sample_hz: outside encoded configuration range')


@dataclass(frozen=True)
class SequenceDecision:
    key: tuple
    seq: int | None
    fingerprint: str
    revision: int
    result: dict


class SequenceAudit:
    """Bounded notification evidence with side-effect-free preview and commit."""
    def __init__(self, window=4096):
        uint(window,65536,'dedup_window')
        if window<1:
            raise ValueError('dedup_window must be positive')
        self.window=window
        self.streams={}
        self.max_entries=0
        self._revision=0

    def preview(self,key,seq,fingerprint):
        result=dict(status='new',wrap=False,missing_observed_notifications=0,
                    gap_assessment='none',full_uplink_audit=False,dedup_window=self.window)
        if seq is None:
            result['status']='missing_seq16'
            return SequenceDecision(key,seq,fingerprint,self._revision,result)
        uint(seq,65535,'seq16')
        state=self.streams.get(key)
        last=state['last'] if state else None
        if last is None:
            serial=0
        else:
            delta=(seq-last)&65535
            if delta==0 or delta>=32768:
                previous=state['seen'].get(seq)
                result['status']=(('duplicate_frame' if previous==fingerprint else 'seq_payload_conflict')
                    if previous is not None else 'out_of_order_or_window_expired')
                return SequenceDecision(key,seq,fingerprint,self._revision,result)
            serial=state['serial']+delta
            result['wrap']=seq<last
            if delta>1:
                result.update(missing_observed_notifications=delta-1,gap_assessment='unknown_control_or_loss')
        result['unwrapped_observed_sequence']=serial
        return SequenceDecision(key,seq,fingerprint,self._revision,result)

    def commit(self,decision):
        if decision.revision!=self._revision or decision.result.get('status')!='new':
            raise ValueError('stale or rejected sequence decision cannot commit')
        if self.preview(decision.key,decision.seq,decision.fingerprint).result!=decision.result:
            raise ValueError('sequence decision changed after preview')
        state=self.streams.setdefault(decision.key,{'last':None,'serial':-1,'seen':OrderedDict()})
        state.update(last=decision.seq,serial=decision.result['unwrapped_observed_sequence'])
        cache=state['seen']
        cache[decision.seq]=decision.fingerprint
        cache.move_to_end(decision.seq)
        while len(cache)>self.window:
            cache.popitem(last=False)
        self.max_entries=max(self.max_entries,len(cache))
        self._revision+=1

    def observe(self,key,seq,fingerprint):
        """Compatibility convenience for already accepted control notifications."""
        decision=self.preview(key,seq,fingerprint)
        if decision.result['status']=='new':
            self.commit(decision)
        return dict(decision.result)

    def retire_device_boot(self,dev,boot):
        keys=[key for key in self.streams if key[0]==dev and key[1]==boot]
        for key in keys:
            del self.streams[key]
        if keys:
            self._revision+=1

    def retire_other_connections(self,dev,gen):
        keys=[key for key in self.streams if key[0]==dev and key[2]!=gen]
        for key in keys:
            del self.streams[key]
        if keys:
            self._revision+=1


BOOT_ID_CONTRACTS={'motionbeat_b_v1','opaque','opaque_unique'}
BOOT_RELIABILITY_LIMITS={
    'nvds_read_failure_without_marker_detectable':False,
    'hardware_boot_uniqueness_verified':False,
}


def boot_identity(boot,contract,associated=True):
    """Numeric legality and declared identity reliability are distinct contracts."""
    if contract not in BOOT_ID_CONTRACTS:
        raise ValueError('unknown boot identity contract')
    status,reason='unknown','missing_boot_id'
    if boot is not None:
        uint(boot,0xFFFFFFFF,'boot_id')
        if contract=='motionbeat_b_v1' and boot&0x80000000:
            status,reason='unreliable','b_nvds_write_failure_marker'
        elif contract=='opaque':
            reason='opaque_identity_uniqueness_unverified'
        elif not associated:
            reason='unbound_lifecycle_context'
        elif contract=='opaque_unique':
            status,reason='reliable','declared_unique_opaque_software_contract'
        else:
            status,reason='reliable','declared_b_counter_no_failure_marker'
    return dict(status=status,contract=contract,reason=reason,hardware_verified=False)



def fingerprint(event, acc=None, gyro=None):
    data=[event.event_type,event.device_ms,event.extra.get('tick_ms'),acc,gyro]
    return hashlib.sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()


def sync_quality(summary, received_pc_ms, max_age_ms=30000):
    if not isinstance(summary,dict) or not summary:
        return 'unknown'
    if summary.get('quality')!='GOOD':return 'degraded'
    try:
        measured=finite(summary['measured_pc_ms'],'measured_pc_ms')
        rtt=finite(summary['rtt_ms'],'rtt_ms')
        finite(summary['offset_ms'],'offset_ms')
        now=finite(received_pc_ms,'received_pc_ms')
    except (KeyError,ValueError):return 'insufficient_evidence'
    if rtt<0 or rtt>100 or now<measured:return 'invalid_estimate'
    if now-measured>max_age_ms:return 'stale'
    return 'good_estimate'


def collection_software_contract(source_format):
    """Current recording contracts do not attest a D collector release version.

    The existing RecordingSession Schema uses an empty string plus a WARNING
    for unknown collection software. This is separate from A2.3's producer.
    """
    if source_format not in ('d_tcp_v1','experimental_jsonl_v1'):
        raise ValueError('unsupported collection software source contract')
    return dict(contract_version='A2.3-collection-software-v1',status='unknown',
                version='',source='not_provided_by_input_contract')


def publish_sessions(result, run_dir, artifacts, publish, warmup_config):
    """Use the existing extensible data_provenance field, without changing Schema."""
    from recording_session import RecordingSession,load_session,validate_session
    validations=[]
    # No self-hash cycles: Session binds prior data artifacts; Manifest hashes Session.
    data_artifacts=[dict(a) for a in artifacts]
    collection=collection_software_contract(result.source_format)
    for seg in result.segments:
        rows=[r for r in result.sample_provenance if r['segment_id']==seg['segment_id']]
        rate=(seg.get('configuration') or {}).get('sample_hz',0)
        timestamps=[r['sampling_timestamp_ms'] for r in rows]
        session=RecordingSession(
            recording_id='record-'+result.raw_record_sha256[:20],
            session_id=result.run_id+'/'+seg['segment_id'],device_id=seg['device_id'],
            sample_rate_hz=rate,accel_unit='g',gyro_unit='dps',wearing_pose='',
            timestamp_domain='sensor_local' if seg['time_domain']=='device_unwrapped' else 'host_local',
            synchronization_method='unknown',synchronization_error_ms=0.0,
            coordinate_config={},firmware_version='',collection_software_version=collection['version'],
            raw_imu_file='events.jsonl',ground_truth_file='',
            recording_start_ms=min(timestamps) if timestamps else 0,
            recording_end_ms=max(timestamps) if timestamps and max(timestamps)>min(timestamps) else 0,
            data_provenance={'adapter':dict(run_id=result.run_id,segment_id=seg['segment_id'],
                input_sha256=result.raw_record_sha256,source_format=result.source_format,format_version=1,
                boot_id_contract=result.boot_id_contract,adapter_version=result.param_version,
                collection_software=collection,
                source_classification=result.source_classification,validation_scope='offline_software_only',
                device_mappings={k:dict(original_id=v.original_id,alias=v.alias) for k,v in result.device_mappings.items()},
                segment=seg,warmup_config=warmup_config.to_dict(),artifacts=data_artifacts,
                synchronization_error_known=False,legacy_sync_error_default_is_not_measurement=True,
                hardware_evidence='EXTERNAL_BLOCKED',ground_truth_provided=False)})
        expected=session.to_dict()
        path=f"sessions/{seg['segment_id']}/recording_session.json"
        publish(path,(json.dumps(expected,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode(),'recording_session')
        loaded,findings=load_session(str(run_dir/path))
        if loaded.to_dict()!=expected:
            raise ValueError('Session round-trip lost fields')
        # Explicit second validation call verifies the reconstructed object contract.
        second=validate_session(loaded)
        errors=[f.check for f in second if f.severity=='ERROR']
        validations.append(dict(segment_id=seg['segment_id'],path=path,roundtrip_equal=True,
            errors=errors,warnings=[f.check for f in findings if f.severity=='WARNING'],
            status='schema_valid_with_unknown_hardware' if not errors else 'diagnostic_schema_blocked'))
    return validations


def _same_json(left,right):
    # Preserve JSON types: Python equality otherwise aliases true with 1.
    return json.dumps(left,sort_keys=True,allow_nan=False,separators=(',',':')) == json.dumps(right,sort_keys=True,allow_nan=False,separators=(',',':'))


def _object(value,name):
    if not isinstance(value,dict):
        raise ValueError(f'{name}: object required')
    return value


def _array(value,name):
    if not isinstance(value,list):
        raise ValueError(f'{name}: array required')
    return value


def _json_object(raw,name):
    try:
        return _object(strict_json_loads(raw.decode('utf-8')),name)
    except (ValueError,UnicodeError) as exc:
        raise ValueError(f'invalid {name}') from exc


def _artifact_bytes(run,manifest):
    index,contents,resolved,identities={},{},set(),set()
    for artifact in _array(manifest.get('artifacts'),'artifacts'):
        _object(artifact,'artifact')
        name=artifact.get('path')
        if not isinstance(name,str) or not name or '\\' in name or ':' in name:
            raise ValueError('artifact path must be a canonical relative path')
        relative=Path(name)
        path=(run/relative).resolve()
        if (relative.is_absolute() or '..' in relative.parts or relative.as_posix()!=name
                or not path.is_relative_to(run) or name in index):
            raise ValueError('artifact path escape, duplicate or noncanonical path')
        size=artifact.get('bytes')
        if type(size) is not int or size<0:
            raise ValueError('artifact bytes must be a nonnegative integer')
        if not isinstance(artifact.get('type'),str) or not artifact['type']:
            raise ValueError('artifact type required')
        try:
            stat=path.stat()
            raw=path.read_bytes()
        except OSError as exc:
            raise ValueError('missing or unreadable artifact') from exc
        identity=(stat.st_dev,stat.st_ino)
        if str(path).casefold() in resolved or identity in identities:
            raise ValueError('artifact paths alias the same file')
        resolved.add(str(path).casefold());identities.add(identity)
        if len(raw)!=size:
            raise ValueError('artifact bytes length mismatch')
        if hashlib.sha256(raw).hexdigest()!=artifact.get('sha256'):
            raise ValueError('artifact SHA-256 mismatch')
        index[name]=artifact;contents[name]=raw
    if not index:
        raise ValueError('empty artifact manifest')
    return index,contents


def _segment_rows(contents,segments,source_format):
    rows={key:[] for key in segments}
    try:
        text=contents['samples.jsonl'].decode('utf-8')
        seen=set()
        for line in text.splitlines():
            if not line.strip():continue
            row=_object(strict_json_loads(line),'sample provenance')
            ident=row.get('row_id');segment=segments.get(row.get('segment_id'))
            if type(ident) is not int or ident<=0 or ident in seen or segment is None:
                raise ValueError('invalid sample/segment association')
            seen.add(ident)
            for key in ('device_id','original_device_id','boot_id','connection_gen','config_epoch','time_domain','calibration_status'):
                if not _same_json(row.get(key),segment.get(key)):
                    raise ValueError(f'sample {key} disagrees with segment')
            if row.get('calibration_result_id')!=segment['segment_id'] or row.get('source_format')!=source_format:
                raise ValueError('sample source/result binding mismatch')
            uint(row.get('sampling_timestamp_ms'),0xFFFFFFFFFFFFFFFF,'sampling_timestamp_ms')
            rows[segment['segment_id']].append(row)
    except (KeyError,UnicodeError,TypeError) as exc:
        raise ValueError('missing or invalid sample provenance') from exc
    if seen!=set(range(1,len(seen)+1)):
        raise ValueError('noncontiguous sample row identities')
    return rows


def _csv_times(raw,segment,rows):
    import csv
    import io
    columns=['device_id','sequence','timestamp_ms','ax_g','ay_g','az_g','gx_dps','gy_dps','gz_dps']
    try:
        reader=csv.DictReader(io.StringIO(raw.decode('utf-8')))
        if reader.fieldnames!=columns:
            raise ValueError('segment CSV is not the strict nine-column contract')
        data=list(reader)
        if len(data)!=len(rows):
            raise ValueError('segment CSV/provenance row count mismatch')
        timestamps=[]
        for i,(csvrow,side) in enumerate(zip(data,rows)):
            if (set(csvrow)!=set(columns) or int(csvrow['device_id'])!=segment['device_id']
                    or int(csvrow['sequence'])!=i or int(csvrow['timestamp_ms'])!=side['sampling_timestamp_ms']):
                raise ValueError('segment CSV identity/time disagrees with provenance')
            for name in columns[3:]:finite(float(csvrow[name]),name)
            timestamps.append(int(csvrow['timestamp_ms']))
        return timestamps
    except (UnicodeError,TypeError,KeyError,OverflowError) as exc:
        raise ValueError('invalid segment CSV') from exc


def _check_session(session,manifest,segment,rows,timestamps,index,contract):
    from recording_session import SCHEMA_VERSION
    provenance=_object(session.data_provenance,'data_provenance')
    binding=_object(provenance.get('adapter'),'adapter provenance')
    source=manifest['input'];sid=segment['segment_id']
    expected_binding=dict(run_id=manifest['run_id'],segment_id=sid,input_sha256=source['sha256'],
        source_format=source['source_format'],format_version=source['format_version'],
        source_classification=source['source_classification'],validation_scope=manifest['validation_scope'],segment=segment,
        adapter_version=manifest['processing']['adapter_version'],collection_software=source['collection_software'])
    for key,value in expected_binding.items():
        if not _same_json(binding.get(key),value):
            raise ValueError(f'Session {key} source/scope mismatch')
    if 'boot_id_contract' in binding and binding['boot_id_contract']!=contract:
        raise ValueError('Session boot identity contract mismatch')
    if not _same_json(binding.get('warmup_config'),manifest['processing'].get('warmup_config')):
        raise ValueError('Session warmup configuration mismatch')
    bound=_array(binding.get('artifacts'),'bound artifacts')
    expected_artifacts={name:a for name,a in index.items() if a['type']!='recording_session'}
    actual={a.get('path'):a for a in bound if isinstance(a,dict)}
    if len(actual)!=len(bound) or not _same_json(actual,expected_artifacts):
        raise ValueError('Session/Manifest complete artifact binding mismatch')
    rate=(segment.get('configuration') or {}).get('sample_hz',0)
    domain='sensor_local' if segment['time_domain']=='device_unwrapped' else 'host_local'
    expected=dict(schema_version=SCHEMA_VERSION,recording_id='record-'+source['sha256'][:20],
        session_id=manifest['run_id']+'/'+sid,device_id=segment['device_id'],raw_imu_file='events.jsonl',
        accel_unit='g',gyro_unit='dps',sample_rate_hz=rate,timestamp_domain=domain,
        collection_software_version=source['collection_software']['version'],
        recording_start_ms=min(timestamps) if timestamps else 0,
        recording_end_ms=max(timestamps) if timestamps and max(timestamps)>min(timestamps) else 0)
    for key,value in expected.items():
        actual=getattr(session,key)
        if actual!=value:
            raise ValueError(f'Session top-level {key} disagrees with Run data')
    if type(session.device_id) is not int or any(type(getattr(session,k)) is not int for k in ('recording_start_ms','recording_end_ms')):
        raise ValueError('Session integer identity/time fields have invalid types')
    finite(session.sample_rate_hz,'Session sample_rate_hz')
    if binding.get('synchronization_error_known') is not False or binding.get('hardware_evidence')!='EXTERNAL_BLOCKED':
        raise ValueError('unsupported Session hardware/synchronization claim')
    if session.synchronization_method!='unknown' or session.synchronization_error_ms!=0:
        raise ValueError('Session cannot invent precision beyond offline evidence')
    if binding.get('device_mappings') is None:
        raise ValueError('missing Session device mapping')
    mapping=binding['device_mappings'].get(segment['original_device_id'])
    if not _same_json(mapping,dict(original_id=segment['original_device_id'],alias=segment['device_id'])):
        raise ValueError('Session device alias mapping mismatch')
    association=segment.get('boot_association_verified',True)
    if type(association) is not bool:
        raise ValueError('invalid boot association flag')
    reliability=boot_identity(segment.get('boot_id'),contract,association)
    if 'boot_reliability' in segment and segment['boot_reliability']!=reliability:
        raise ValueError('segment boot reliability declaration disagrees with source contract')
    if segment.get('trusted') and (reliability['status']!='reliable' or segment.get('connection_gen') is None):
        raise ValueError('trusted segment lacks reliable boot/connection identity')


def _verified_run(run_dir,expected_run_id=None):
    from recording_session import RecordingSession,validate_session
    run=Path(run_dir).resolve()
    try:
        manifest=_json_object((run/'manifest.json').read_bytes(),'Run manifest')
    except OSError as exc:
        raise ValueError('incomplete Run manifest') from exc
    if manifest.get('schema_version')!='A2.3-R2-manifest-v1':
        raise ValueError('unsupported manifest schema')
    if manifest.get('status')!='completed' or manifest.get('run_id')!=run.name:
        raise ValueError('Run status or identity mismatch')
    if expected_run_id is not None and manifest['run_id']!=expected_run_id:
        raise ValueError('cross-Run consumption forbidden')
    if manifest.get('validation_scope')!='offline_software_only':
        raise ValueError('unsupported validation scope')
    source=_object(manifest.get('input'),'input')
    if (source.get('source_format') not in ('d_tcp_v1','experimental_jsonl_v1')
            or type(source.get('format_version')) is not int or source['format_version']!=1
            or source.get('source_classification') not in ('synthetic','simulated_tcp','unknown')):
        raise ValueError('unsupported input source/format contract')
    if not _same_json(source.get('collection_software'),collection_software_contract(source['source_format'])):
        raise ValueError('missing or unsupported collection software source declaration')
    processing=_object(manifest.get('processing'),'processing')
    if not isinstance(processing.get('adapter_version'),str) or not processing['adapter_version']:
        raise ValueError('missing adapter producer version')
    contract=processing.get('boot_id_contract','motionbeat_b_v1')
    if contract not in BOOT_ID_CONTRACTS:
        raise ValueError('unsupported boot identity contract')
    index,contents=_artifact_bytes(run,manifest)
    for name,kind in [('events.jsonl','original_record_bytes'),('samples.jsonl','sample_provenance'),
                      ('adapter_metadata.json','adapter_metadata'),('standard_imu.csv','standard_imu'),('filtered_imu.csv','filtered_imu')]:
        if name not in index or index[name]['type']!=kind:
            raise ValueError(f'missing canonical {kind} artifact')
    if index['events.jsonl']['sha256']!=source.get('sha256'):
        raise ValueError('original input byte identity mismatch')
    metadata=_json_object(contents['adapter_metadata.json'],'adapter metadata')
    if metadata.get('param_version')!=processing['adapter_version']:
        raise ValueError('Manifest/adapter producer version mismatch')
    if 'boot_id_contract' in metadata and metadata['boot_id_contract']!=contract:
        raise ValueError('Manifest/adapter boot identity contract mismatch')
    for key,value in [('run_id',manifest['run_id']),('source_format',source['source_format']),
                      ('source_classification',source['source_classification']),('raw_record_sha256',source['sha256'])]:
        if metadata.get(key)!=value:
            raise ValueError('Manifest/adapter metadata source mismatch')
    segments={}
    for segment in _array(manifest.get('segments'),'segments'):
        _object(segment,'segment');sid=segment.get('segment_id')
        if not isinstance(sid,str) or not re.fullmatch(r'segment-[0-9]{6}',sid) or sid in segments:
            raise ValueError('invalid or duplicate segment identity')
        uint(segment.get('device_id'),0xFFFFFFFF,'segment device_id')
        if segment['device_id']<1 or type(segment.get('trusted')) is not bool:
            raise ValueError('invalid segment identity/trust')
        segments[sid]=segment
    if not _same_json(metadata.get('segments'),manifest['segments']):
        raise ValueError('Manifest/adapter metadata segments disagree')
    expected={f'sessions/{sid}/recording_session.json':sid for sid in segments}
    declared={name for name,a in index.items() if a['type']=='recording_session'}
    if declared!=set(expected):
        raise ValueError('Session graph is incomplete, noncanonical or has extra Sessions')
    physical={p.relative_to(run).as_posix() for p in (run/'sessions').rglob('*') if p.is_file()}
    if physical!=set(expected):
        raise ValueError('physical Session files do not match the declared graph')
    validations={}
    for validation in _array(manifest.get('session_validation'),'session_validation'):
        _object(validation,'session validation');sid=validation.get('segment_id')
        if validation.get('roundtrip_equal') is not True:
            raise ValueError('Session round-trip validation is not true')
        if sid not in segments or sid in validations:
            raise ValueError('duplicate or unowned Session validation')
        validations[sid]=validation
    if set(validations)!=set(segments):
        raise ValueError('missing Session validation')
    rows=_segment_rows(contents,segments,source['source_format'])
    actual_errors={}
    for name,sid in expected.items():
        segment=segments[sid]
        csvname=f'segments/{sid}/standard_imu.csv'
        if csvname not in contents or index[csvname]['type']!='segment_standard_imu':
            raise ValueError('missing canonical segment CSV')
        timestamps=_csv_times(contents[csvname],segment,rows[sid])
        data=_json_object(contents[name],'RecordingSession')
        if type(data.get('collection_software_version')) is not str:
            raise ValueError('Session collection_software_version must be present as a string')
        try:
            session=RecordingSession.from_dict(data)
            _check_session(session,manifest,segment,rows[sid],timestamps,index,contract)
            findings=validate_session(session)
        except (TypeError,KeyError,AttributeError,OverflowError) as exc:
            raise ValueError('invalid Session fields') from exc
        errors=[f.check for f in findings if f.severity=='ERROR']
        warnings=[f.check for f in findings if f.severity=='WARNING']
        status='diagnostic_schema_blocked' if errors else 'schema_valid_with_unknown_hardware'
        expected_validation=dict(segment_id=sid,path=name,roundtrip_equal=True,errors=errors,warnings=warnings,status=status)
        if validations[sid]!=expected_validation:
            raise ValueError('Session validation ledger disagrees with actual Schema result')
        actual_errors[sid]=errors
    return run,manifest,segments,actual_errors


def load_completed_run(run_dir,expected_run_id=None):
    return _verified_run(run_dir,expected_run_id)[1]


def consume_compensation(run_dir,segment_id):
    run,manifest,segments,errors=_verified_run(run_dir)
    segment=segments.get(segment_id)
    if (not segment or segment.get('calibration_status')!='success' or not segment.get('trusted')
            or errors[segment_id]):
        raise ValueError('segment has no valid trustworthy successful calibration')
    target=f'segments/{segment_id}/compensated_imu.csv'
    if not any(a['path']==target and a['type']=='segment_compensated_imu' for a in manifest['artifacts']):
        raise ValueError('no current scoped compensation artifact')
    return run/target
