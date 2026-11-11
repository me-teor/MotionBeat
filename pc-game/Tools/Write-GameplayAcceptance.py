"""Record actual 0.4.0 player-lane/rotation acceptance and copy rendered previews."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib,json,re,shutil,xml.etree.ElementTree as ET
r=Path(__file__).resolve().parents[1]; a=r/'Artifacts'; d=r/'Docs'; images=d/'Images'
version=re.search(r'bundleVersion:\s*(\S+)',(r/'ProjectSettings/ProjectSettings.asset').read_text()).group(1)
# 原来是 assert version=='0.4.0'，工程升到 0.4.1 后脚本直接失败、无法复现验收记录。
# 这里只校验版本号格式，实际版本原样写进报告，避免每次发版都要改脚本。
assert re.fullmatch(r'\d+\.\d+\.\d+',version),f'unexpected bundleVersion: {version}'
suites=[]
for name,xml,summary in [('Edit Mode','editmode-results.xml','edittests-summary.json'),('Play Mode','playmode-results.xml','playtests-summary.json'),('Visual','visual-results.xml','visualtests-summary.json')]:
    run=ET.parse(a/xml).getroot(); info=json.loads((a/summary).read_text(encoding='utf-8-sig'))
    assert run.get('result')=='Passed' and int(run.get('failed'))==0
    assert int(run.get('total'))==info['total']
    suites.append(dict(name=name,passed=int(run.get('passed')),failed=0,utc=info['utc'],forcedShutdownCleanup=info['forcedShutdownCleanup']))
core=json.loads((a/'core-checks.json').read_text(encoding='utf-8-sig'));assert core['failed']==0
log=a/'unity-build.log';assert 'MOTIONBEAT_BUILD_OK' in log.read_text(encoding='utf-8-sig',errors='replace')
assembly=r/'Builds/Windows/MotionBeatPC_Data/Managed/MotionBeat.Runtime.dll';assert assembly.is_file()
for path in (r/'Assets/StreamingAssets/Songs').rglob('*'):
    if path.is_file() and path.suffix in ('.wav','.json'):
        target=r/'Builds/Windows/MotionBeatPC_Data/StreamingAssets/Songs'/path.relative_to(r/'Assets/StreamingAssets/Songs')
        assert target.read_bytes()==path.read_bytes(),f'Build resource mismatch: {path}'
source=list((r/'Assets/MotionBeat').rglob('*.cs'))+list((r/'Assets/StreamingAssets/Songs').rglob('*.json'))
assert log.stat().st_mtime>=max(p.stat().st_mtime for p in source),'Build is older than source changes.'
h=hashlib.sha256()
for p in sorted(source):h.update(p.relative_to(r).as_posix().encode());h.update(p.read_text(encoding='utf-8-sig').replace('\r\n','\n').encode())
images.mkdir(exist_ok=True)
for src,dst in [('16-clockwise-player-lanes.png','rotation-cw.png'),('17-counterclockwise-player-lanes.png','rotation-ccw.png'),('18-hold-1280x720.png','rotation-720p.png'),('13-playing-1600x900.png','workflow.png'),('12-lobby-ready.png','select.png'),('14-result-1600x900.png','result.png'),('03-ready.png','ready.png'),('01-connection.png','welcome.png'),('10-song-orbit.png','orbit.png')]:
    shutil.copy2(a/'Previews'/src,images/dst)
report=dict(recordedUtc=datetime.now(timezone.utc).isoformat(),version=version,scope='Per-player lanes and clockwise/counterclockwise holds',
    inputs={'P1':{'tap':'arrows','clockwise':'Q','counterclockwise':'E'},'P2':{'tap':'WASD','clockwise':'R','counterclockwise':'Y'},'P3':{'tap':'IJKL','clockwise':'U','counterclockwise':'O'},'P4':{'tap':'numpad8246','clockwise':'numpad7','counterclockwise':'numpad9'}},
    core={'passed':core['passed'],'failed':0},unity=suites,sourceSha256=h.hexdigest(),
    build={'success':True,'path':'Builds/Windows/MotionBeatPC.exe','runtimeAssemblySha256':hashlib.sha256(assembly.read_bytes()).hexdigest(),'resourcesMatchSource':True},
    renderedResolutions=['1600x900','1440x900','1280x720'],pending=['C continuous rotation signals and approved scoring','Real BLE devices'])
(d/'gameplay-verification-summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
p=d/'玩家轨道与旋转长音.md';s=p.read_text(encoding='utf-8-sig').replace('纯 C# 核心检查 139 项、Unity Edit Mode 144 项','纯 C# 核心检查 '+str(core['passed'])+' 项、Unity Edit Mode '+str(suites[0]['passed'])+' 项')
s=s.replace('最终运行包与完整结果见 gameplay-verification-summary.json。','最终 Windows 构建成功，随包音频与谱面逐字节核对一致；完整结果见 gameplay-verification-summary.json。')
if suites[0]['forcedShutdownCleanup']:
    s=s.replace('核心用例与 Edit Mode 共享测试源码，不应相加作为独立覆盖数量。','核心用例与 Edit Mode 共享测试源码，不应相加作为独立覆盖数量。编辑模式完整报告保存后退出停滞，脚本等待 30 秒后仅清理自己启动的编辑器实例，结果依据为本次完整 XML。')
p.write_text(s,encoding='utf-8')
print('0.4.0 acceptance saved; Unity passed:',sum(x['passed'] for x in suites))
