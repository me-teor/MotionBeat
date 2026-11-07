"""Archive actual UI screenshots and fresh runtime/build evidence for version 0.3.0."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, shutil, xml.etree.ElementTree as ET
r=Path(__file__).resolve().parents[1]; a=r/'Artifacts'; d=r/'Docs'; images=d/'Images'
images.mkdir(exist_ok=True)
suites=[]
for name,xml,summary in [('Play Mode','playmode-results.xml','playtests-summary.json'),('Visual','visual-results.xml','visualtests-summary.json')]:
    run=ET.parse(a/xml).getroot(); meta=json.loads((a/summary).read_text(encoding='utf-8-sig'))
    assert run.get('result')=='Passed' and int(run.get('failed'))==0
    assert int(run.get('total'))==meta['total']
    suites.append(dict(name=name,total=int(run.get('total')),passed=int(run.get('passed')),failed=0,utc=meta['utc'],forcedShutdownCleanup=meta['forcedShutdownCleanup']))
assert 'MOTIONBEAT_BUILD_OK' in (a/'unity-build.log').read_text(encoding='utf-8-sig',errors='replace')
assembly=r/'Builds/Windows/MotionBeatPC_Data/Managed/MotionBeat.Runtime.dll'; assert assembly.is_file()
for source,target in [('12-lobby-ready.png','select.png'),('13-playing-1600x900.png','workflow.png'),('14-result-1600x900.png','result.png'),('03-ready.png','ready.png'),('01-connection.png','welcome.png'),('10-song-orbit.png','orbit.png')]:
    shutil.copy2(a/'Previews'/source,images/target)
h=hashlib.sha256()
for p in sorted((r/'Assets/MotionBeat/Scripts/UI').glob('*.cs')):
    h.update(p.name.encode());h.update(p.read_text(encoding='utf-8-sig').replace('\r\n','\n').encode())
report=dict(recordedUtc=datetime.now(timezone.utc).isoformat(),version='0.3.0',scope='Arcade UI redesign; gameplay rules unchanged',uiSourceSha256=h.hexdigest(),
    unity='2022.3.62f3c1',tests=suites,build=dict(success=True,path='Builds/Windows/MotionBeatPC.exe',runtimeAssemblySha256=hashlib.sha256(assembly.read_bytes()).hexdigest()),
    resolutions=['1600x900','1440x900','1280x720'],referencePages=['https://arcaea.lowiro.com/en','https://chunithm.sega.jp/play/'])
(d/'ui-verification-summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('UI 0.3.0 acceptance saved; runtime and visual tests:',sum(s['passed'] for s in suites))
