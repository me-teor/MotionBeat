import sys
sys.path.insert(0, 'algorithms/tools')
from coordinate_config import load_coordinate_config
from recording_session import load_session

c, cf = load_coordinate_config('algorithms/data/config/coord_minus1_unverified_example.json')
ce = [f for f in cf if f.severity == 'ERROR']
print(f'coord_minus1_unverified_example: {len(ce)} errors, sha256={c.config_sha256[:16]}...')

c2, cf2 = load_coordinate_config('algorithms/data/config/coord_plus1_reference.json')
ce2 = [f for f in cf2 if f.severity == 'ERROR']
print(f'coord_plus1_reference: {len(ce2)} errors, h_sign={c2.horizontal_sign}')

s, sf = load_session('algorithms/data/sessions/imu_20261018_100000_example.json')
se = [f for f in sf if f.severity == 'ERROR']
print(f'recording_session_example: {len(se)} errors, recording_id={s.recording_id}')
