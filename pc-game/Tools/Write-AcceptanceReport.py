"""Create an acceptance record from actual fresh Unity XML reports and a successful build."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, shutil, xml.etree.ElementTree as ET
root=Path(__file__).resolve().parents[1]
a=root/'Artifacts'; docs=root/'Docs'; docs.mkdir(exist_ok=True)
def suite(name,xml,summary):
    run=ET.parse(a/xml).getroot()
    assert run.get('result')=='Passed',run.attrib
    s=json.loads((a/summary).read_text(encoding='utf-8-sig'))
    assert int(run.get('total'))==s['total'] and s['failed']==0
    return dict(name=name,total=int(run.get('total')),passed=int(run.get('passed')),failed=int(run.get('failed')),
        result=run.get('result'),forcedShutdownCleanup=s['forcedShutdownCleanup'],
        cases=[dict(name=t.get('name'),result=t.get('result')) for t in run.iter('test-case')])
results=[suite('Unity Edit Mode','editmode-results.xml','edittests-summary.json'),
    suite('Unity Play Mode','playmode-results.xml','playtests-summary.json'),
    suite('Unity Visual','visual-results.xml','visualtests-summary.json')]
core=json.loads((a/'core-checks.json').read_text(encoding='utf-8-sig'));assert core['failed']==0
log=(a/'unity-build.log').read_text(encoding='utf-8-sig',errors='replace');assert 'MOTIONBEAT_BUILD_OK' in log
exe=root/'Builds/Windows/MotionBeatPC.exe';assert exe.is_file()
runtime=root/'Builds/Windows/MotionBeatPC_Data/Managed/MotionBeat.Runtime.dll';assert runtime.is_file()
for source in (root/'Assets/StreamingAssets/Songs').rglob('*'):
    if source.is_file() and source.suffix in ('.wav','.json'):
        target=root/'Builds/Windows/MotionBeatPC_Data/StreamingAssets/Songs'/source.relative_to(root/'Assets/StreamingAssets/Songs')
        assert target.read_bytes()==source.read_bytes(), f'Build resource mismatch: {source}'
assert json.loads((a/'setup-result.json').read_text())['stage']=='1-7'
files=sorted(list((root/'Assets').rglob('*.cs'))+list((root/'Assets').rglob('*.asmdef'))+
    list((root/'Assets/StreamingAssets').rglob('*.json'))+list((root/'Assets/StreamingAssets').rglob('*.wav'))+
    [root/'Packages/manifest.json',root/'Packages/packages-lock.json',root/'ProjectSettings/ProjectVersion.txt'])
h=hashlib.sha256()
for p in files:
    h.update(p.relative_to(root).as_posix().encode());h.update(b'\0')
    h.update(p.read_bytes() if p.suffix=='.wav' else p.read_text(encoding='utf-8-sig').replace('\r\n','\n').encode())
report=dict(recordedUtc=datetime.now(timezone.utc).isoformat(),unityVersion='2022.3.62f3c1',scope='Steps 1-7 keyboard practice with real local audio/charts; proposal scoring',sourceSha256=h.hexdigest(),
    core=dict(passed=core['passed'],failed=core['failed']),unity=results,
    build=dict(target='Windows x64 Mono Development',path='Builds/Windows/MotionBeatPC.exe',success=True,exeSha256=hashlib.sha256(exe.read_bytes()).hexdigest(),runtimeAssemblySha256=hashlib.sha256(runtime.read_bytes()).hexdigest(),songResourcesMatchSource=True),
    pending=['C/D/E interface agreement and formal scoring','Real BLE and IMU gesture recognition','Target hardware perceived audio latency and multi-key testing','History persistence'])
(docs/'verification-summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
lines=['# 第 1—7 步验收记录','','日期：2026年10月17日。Unity 2022.3.62f3c1，Windows x64。','',
    '已实现实际本地音频、谱面、DSP 时间轴、键盘动作判定、HUD 与本局排名。房间与设备为 Mock，评分是可替换的 proposal-v1 临时策略；正式 C/D 接入尚未验收。','',
    '## 自动化结果','','| 检查 | 通过 | 失败 |','|---|---:|---:|',f"| 纯 C# 核心检查 | {core['passed']} | {core['failed']} |"]
for s in results:lines.append(f"| {s['name']} | {s['passed']} | {s['failed']} |")
lines+=['| Windows x64 构建 | 1 | 0 |','',f"Unity 三组测试合计 {sum(s['total'] for s in results)} 项。纯 C# 和 Edit Mode 的核心用例共享源码，不应相加算作独立覆盖。",'',
    '## 逐步完成与验收点','','| 步骤 | 完成内容 | 本次验收证据 |','|---|---|---|',
    '| 1 环境与接口 | 固定编辑器、锁文件、Git、DTO 与样例 | 实际导入/编译与协议样例测试；组内接口仍待确认 |',
    '| 2 工程骨架 | Bootstrap/Main、程序集和所有主要页面 | 场景契约与多次重载测试 |',
    '| 3 状态机 | 权限、去重、准备/暂停/断连/恢复 | 46 个共享状态机用例，真实按钮测试 |',
    '| 4 选曲与谱面 | 两首原创 WAV、校验/解码/切歌/目标显示 | 非法资源运行测试、谱面结构边界检查、实际曲目载入 |',
    '| 5 音乐同步 | DSP 预约播放、暂停恢复与历史映射 | 真实 timeSamples 前进、暂停冻结、预约前暂停恢复；纯时钟长暂停测试 |',
    '| 6 模拟动作判定 | 四套键位/鼠标、匹配、一次提交、等级与 Miss | ±50/100/180 ms、迟到/去重/阶段/玩家隔离等边界用例；实际输入得分 |',
    '| 7 HUD 与本局排名 | 分数/连击/达成率、实时/结算排名 | 四人实际渲染、1280×720、DNF 和提前结束规则、自然完成统计 |','',
    '## 实际渲染复核','','预览位于 Artifacts/Previews，README 保留四人练习和结果图。连接、四人大厅、准备、四人练习、1280×720、暂停、结算和错误页均由 Unity Camera 实际渲染。',
    '界面已进行目视检查：中文、控件、目标轨道和四人统计可读。图形测试以静音运行，不能代替人在目标 PC 上试听和体验感知延迟。','',
    '## 验证中修复的问题','','- 修复场景清理后界面多刷新一帧、访问已销毁 AudioSource 的问题，场景重载运行测试重新通过。',
    '- 修复四人结算末行被截断的问题，增加关键文本高度检查和 1280×720 结算截图。','',
    '## 工具运行说明','']
for s in results:
    if s['forcedShutdownCleanup']:lines.append(f"- {s['name']} 完整报告保存后编辑器退出停滞；脚本等待 30 秒后仅结束自己启动的实例。该情况已记录在摘要中，测试通过依据为本次完整 XML。")
lines+=['','## 使用与边界','','运行 Builds/Windows/MotionBeatPC.exe，保留同目录 UnityPlayer.dll 和数据目录。连接 → 选曲 → 所有人准备 → 开始 → 按方向键 → 自然结算。详细键位和导入方法见 README。','',
    '达成率为当前得分占整张谱面满分的比例；提前结束不授予名次，DNF 玩家排在有效玩家后。结果为内存快照，不写历史。','',
    '下一步为第 8 步通信/设备接入。真实 IMU 识别、正式评分、设备时间同步、BLE 多设备容量和历史持久化仍需后续实现或联合验收。','',
    '## 复核信息','',f"源码与曲库 SHA256：`{report['sourceSha256']}`。",'',
    '机器可读摘要见 verification-summary.json；原始 XML、日志与截图在 Artifacts。逐步操作、检查点与验收点见 状态机与检查点.md。','']
(docs/'验收记录.md').write_text('\n'.join(lines),encoding='utf-8')
images=docs/'Images';images.mkdir(exist_ok=True)
for source,target in [('04-playing-four-players.png','workflow.png'),('03-ready.png','ready.png'),('07-result.png','result.png')]:
    shutil.copy2(a/'Previews'/source,images/target)
print('Acceptance saved; Unity test count:',sum(s['total'] for s in results))
