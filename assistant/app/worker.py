"""小窗直接拥有唯一的推理进程。"""
import hashlib,json,os,runpy,sys,traceback
from pathlib import Path
base=Path(__file__).resolve().parents[1]

def active_release():
    name=(base/'active').read_text(encoding='utf-8-sig').strip()
    if not name or Path(name).name!=name or name in ('.','..'):
        raise RuntimeError('active 不是发布目录名')
    root=base/name
    meta=json.loads((root/'g4-45.json').read_text(encoding='utf-8-sig'))
    model=root/meta['file']
    if model.parent!=root or not model.is_file() or not Path(str(model)+'.json').is_file():
        raise RuntimeError('当前发布缺少存档')
    if type(meta.get('step')) is not int or not name.startswith(f"step-{meta['step']:08d}-"):
        raise RuntimeError('模型步数与发布目录不符')
    for k in ('build/libarena.dll','build/libsbs_rand.dll','see/version.py','see/builds.json',
              'engine/scripts/data/processed/seer_unity.sqlite','engine/scripts/data/raw/unity_json/pvpBan.json'):
        if not (root/k).is_file():raise FileNotFoundError(k)
    for family in ('moves','soul','suit'):
        file=root/'engine/resources'/(family+'_lib')/(family+'.dll')
        if not file.is_file() or file.resolve()!=file:raise FileNotFoundError(file)
    return root

def main():
    root=active_release()
    os.environ.update(SEER_ENGINE=str(root/'engine'),SEER_CPU='1',THREADS='1',OPENBLAS_NUM_THREADS='1',
                      OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    sys.path[:0]=[str(base/'engine'),str(root/'see')]
    os.chdir(root/'engine')
    script=base/'engine/advise.py'
    logs=base/'app/exercise/logs' if sys.argv[1:]==['--exercise'] else base/'logs'
    logs.mkdir(parents=True,exist_ok=True)
    def short(f):return hashlib.sha256(f.read_bytes()).hexdigest()[:8]
    files=f"脚本 {short(script)} 库 {short(root/'build/libarena.dll')}"
    print(json.dumps(dict(type='loading',release=root.name,files=files)),flush=True)
    sys.argv=[str(script),'--progress','--logs',str(logs)]
    with os.add_dll_directory(str(root/'build')),os.add_dll_directory(str(base/'runtime')):
        runpy.run_path(str(script),run_name='__main__')
if __name__=='__main__':
    for stream in (sys.stdin,sys.stdout,sys.stderr):stream.reconfigure(encoding='utf-8')
    try:main()
    except Exception as e:
        traceback.print_exc()
        if isinstance(e,FileNotFoundError):reason='缺少 '+Path(e.filename or str(e)).name+'，请完整解压'
        elif isinstance(e,PermissionError):reason='目录无法读写，请换个解压位置'
        elif isinstance(e,(ImportError,OSError)):reason='无法载入组件，请查看 logs/startup.log'
        elif isinstance(e,(ValueError,RuntimeError)):reason=str(e).splitlines()[0][:32]
        else:reason='启动异常，请查看 logs/startup.log'
        print(json.dumps(dict(type='release_error',status=reason)),flush=True)
        sys.exit(1)
