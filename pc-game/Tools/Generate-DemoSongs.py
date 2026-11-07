"""Original deterministic synthesis; no third-party music."""
from pathlib import Path
import hashlib, json, math, random, struct, wave
ROOT = Path(__file__).resolve().parents[1] / 'Assets/StreamingAssets/Songs'
def generate(folder, title, duration, bpm, notes):
    path=ROOT/folder; path.mkdir(parents=True,exist_ok=True)
    rate=22050; samples=[0.0]*(rate*duration); rng=random.Random(42); beat=60/bpm
    for b in range(int(duration/beat)):
        start=int(b*beat*rate)
        for k in range(int(.14*rate)):
            if start+k>=len(samples): break
            t=k/rate
            samples[start+k]+=.40*math.sin(2*math.pi*(72*t-110*t*t))*math.exp(-30*t)+.10*rng.uniform(-1,1)*math.exp(-65*t)
        freq=[261.63,329.63,392,523.25,392,329.63,293.66,392][b%8]
        for k in range(int(beat*.8*rate)):
            if start+k>=len(samples): break
            t=k/rate
            samples[start+k]+=.16*math.sin(2*math.pi*freq*t)*min(1,t/.01)*math.exp(-5*t)
    peak=max(abs(x) for x in samples)
    with wave.open(str(path/'music.wav'),'wb') as out:
        out.setnchannels(1);out.setsampwidth(2);out.setframerate(rate)
        out.writeframes(b''.join(struct.pack('<h',int(x/peak*.8*32767)) for x in samples))
    actions=['LEFT','UP','DOWN','RIGHT']
    targets=[]; hold_end=-1
    for i in range(notes):
        at=1500+round(i*beat*1000)
        if at<=hold_end: continue
        action='CIRCLE_CW' if i==4 else 'CIRCLE_CCW' if i==10 else actions[i%4]
        duration=round(beat*3000) if i in (4,10) else 0
        targets.append(dict(noteId=f'n{i+1:03}',timeMs=at,action=action,durationMs=duration))
        if duration: hold_end=at+duration
    chart=dict(schemaVersion=1,songId=folder,chartId=folder+'-rotation-v2',title=title,audioFile='music.wav',
        audioHash=hashlib.sha256((path/'music.wav').read_bytes()).hexdigest(),difficulty='Easy · 方向与旋转长音',offsetMs=0,notes=targets)
    (path/'chart.json').write_text(json.dumps(chart,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
generate('01-pulse','Pulse 起步练习',12,120,18)
generate('02-orbit','Orbit 节奏练习',16,100,22)
print('Generated two original WAV tracks and SHA256-verified charts.')
