"""Create missing Unity assets from the installed official 2D template.

Existing project assets/settings/metas are preserved. No Unity license is used
or modified: this prepares text files and does not run the editor.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import tarfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--editor-data', default=r'C:\Program Files\Unity\Hub\Editor\2022.3.62f3c1\Editor\Data')
args = parser.parse_args()
editor_data = Path(args.editor_data)
template = editor_data / 'Resources/PackageManager/ProjectTemplates/com.unity.template.2d-7.0.4.tgz'


def guid(relative):
    return hashlib.sha256(('MotionBeat/' + relative.replace('\\', '/')).encode()).hexdigest()[:32]


def missing(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(text, encoding='utf-8', newline='\n')


with tarfile.open(template) as archive:
    for member in archive.getmembers():
        prefix = 'package/ProjectData~/ProjectSettings/'
        if member.name.startswith(prefix) and member.isfile():
            path = root / 'ProjectSettings' / member.name[len(prefix):]
            text = archive.extractfile(member).read().decode('utf-8-sig')
            if path.name == 'ProjectSettings.asset':
                edits = {'companyName': 'MotionBeat', 'productName': 'MotionBeat PC Prototype',
                         'bundleVersion': '0.1.0', 'defaultScreenWidth': '1440', 'defaultScreenHeight': '900',
                         'runInBackground': '1', 'resizableWindow': '1', 'fullscreenMode': '3',
                         'activeInputHandler': '0', 'productGUID': guid('product')}
                for key, value in edits.items():
                    text = re.sub(r'(?m)^(  ' + re.escape(key) + r':).*$', r'\g<1> ' + value, text)
            missing(path, text)
    sample = archive.extractfile('package/ProjectData~/Assets/Scenes/SampleScene.unity').read().decode('utf-8-sig')


def behavior(name, script, base):
    return f'''--- !u!1 &{base}
GameObject:
  m_ObjectHideFlags: 0
  m_CorrespondingSourceObject: {{fileID: 0}}
  m_PrefabInstance: {{fileID: 0}}
  m_PrefabAsset: {{fileID: 0}}
  serializedVersion: 6
  m_Component:
  - component: {{fileID: {base+1}}}
  - component: {{fileID: {base+2}}}
  m_Layer: 0
  m_Name: {name}
  m_TagString: Untagged
  m_Icon: {{fileID: 0}}
  m_NavMeshLayer: 0
  m_StaticEditorFlags: 0
  m_IsActive: 1
--- !u!4 &{base+1}
Transform:
  m_ObjectHideFlags: 0
  m_CorrespondingSourceObject: {{fileID: 0}}
  m_PrefabInstance: {{fileID: 0}}
  m_PrefabAsset: {{fileID: 0}}
  m_GameObject: {{fileID: {base}}}
  m_LocalRotation: {{x: 0, y: 0, z: 0, w: 1}}
  m_LocalPosition: {{x: 0, y: 0, z: 0}}
  m_LocalScale: {{x: 1, y: 1, z: 1}}
  m_ConstrainProportionsScale: 0
  m_Children: []
  m_Father: {{fileID: 0}}
  m_RootOrder: 1
  m_LocalEulerAnglesHint: {{x: 0, y: 0, z: 0}}
--- !u!114 &{base+2}
MonoBehaviour:
  m_ObjectHideFlags: 0
  m_CorrespondingSourceObject: {{fileID: 0}}
  m_PrefabInstance: {{fileID: 0}}
  m_PrefabAsset: {{fileID: 0}}
  m_GameObject: {{fileID: {base}}}
  m_Enabled: 1
  m_EditorHideFlags: 0
  m_Script: {{fileID: 11500000, guid: {guid(script)}, type: 3}}
  m_Name:
  m_EditorClassIdentifier:
'''


chunks = re.split(r'(?=^--- !u!)', sample, flags=re.M)
scene_settings = ''.join(c for c in chunks if not c.startswith('---') or re.match(r'--- !u!(29|104|157|196) ', c))
boot_path = 'Assets/MotionBeat/Scenes/Bootstrap.unity'
main_path = 'Assets/MotionBeat/Scenes/Main.unity'
missing(root / boot_path, scene_settings + behavior('BootstrapEntry', 'Assets/MotionBeat/Scripts/BootstrapEntry.cs', 500000))
missing(root / main_path, sample + behavior('MainView', 'Assets/MotionBeat/Scripts/UI/MainView.cs', 600000))

# Replace only the untouched template's default build-scene list.
build_settings = root / 'ProjectSettings/EditorBuildSettings.asset'
if 'SampleScene.unity' in build_settings.read_text(encoding='utf-8') or not build_settings.exists():
    build_settings.write_text('''%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1045 &1
EditorBuildSettings:
  m_ObjectHideFlags: 0
  serializedVersion: 2
  m_Scenes:
''' + ''.join(f'  - enabled: 1\n    path: {path}\n    guid: {guid(path)}\n' for path in [boot_path, main_path]) +
        '  m_configObjects: {}\n', encoding='utf-8')

for folder in ['Assets/MotionBeat/Prefabs', 'Assets/MotionBeat/Scripts/Adapters',
               'Assets/MotionBeat/Scripts/Persistence', 'Assets/MotionBeat/Content/Songs']:
    path = root / folder
    path.mkdir(parents=True, exist_ok=True)
    missing(path / '.gitkeep', '')

for path in sorted((root / 'Assets').rglob('*')):
    if path.name.endswith('.meta') or path.name.startswith('.'):
        continue
    rel = path.relative_to(root).as_posix()
    header = 'fileFormatVersion: 2\nguid: ' + guid(rel) + '\n'
    if path.is_dir():
        extra = 'folderAsset: yes\nDefaultImporter:\n  externalObjects: {}\n  userData:\n  assetBundleName:\n  assetBundleVariant:\n'
    elif path.suffix == '.cs':
        extra = 'MonoImporter:\n  externalObjects: {}\n  serializedVersion: 2\n  defaultReferences: []\n  executionOrder: 0\n  icon: {instanceID: 0}\n  userData:\n  assetBundleName:\n  assetBundleVariant:\n'
    elif path.suffix == '.asmdef':
        extra = 'AssemblyDefinitionImporter:\n  externalObjects: {}\n  userData:\n  assetBundleName:\n  assetBundleVariant:\n'
    else:
        extra = 'DefaultImporter:\n  externalObjects: {}\n  userData:\n  assetBundleName:\n  assetBundleVariant:\n'
    missing(Path(str(path) + '.meta'), header + extra)

# Pin the known manifest closure. Unity will revalidate this lock on first import.
manifest = json.loads((root / 'Packages/manifest.json').read_text())['dependencies']
locked = {}
for name, version in manifest.items():
    if version.startswith('file:'):
        with tarfile.open(root / 'Packages' / version[5:]) as t:
            metadata = json.loads(t.extractfile('package/package.json').read())
        deps = metadata.get('dependencies', {})
        source = 'local-tarball'
    else:
        metadata = json.loads((editor_data / 'Resources/PackageManager/BuiltInPackages' / name / 'package.json').read_text(encoding='utf-8-sig'))
        deps = metadata.get('dependencies', {})
        source = 'builtin'
    locked[name] = {'version': version, 'depth': 0, 'source': source, 'dependencies': deps}
missing(root / 'Packages/packages-lock.json', json.dumps({'dependencies': locked}, indent=2) + '\n')
print('Prepared scenes, settings, stable asset GUIDs, and manifest-derived package lock.')
