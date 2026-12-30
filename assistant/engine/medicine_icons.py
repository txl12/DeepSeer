"""Derive private medicine icon samples from an installed Unity client.

No original game images are committed or distributed. Unknown package versions,
unsupported texture formats and absent/ambiguous IDs fail closed.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import math
import re
import sqlite3
import struct
import sys

CATEGORIES = {'HP': 'HP药剂', 'PP': 'PP药剂', 'STATUS': '状态药剂'}
TAB_X = (123,342,561)
SLOTS = tuple((round(62 + i*105.7), 806) for i in range(12))
RECOMMENDED = {300018:'PP',300749:'HP',300750:'PP',300751:'HP',300861:'HP'}
CACHE_VERSION = 1
MAX_ICON_ERROR = 40
MIN_ICON_MARGIN = 18


def medicine_tab(rgb):
    """The active-tab blue gradient across a wide, uniform button."""
    rows = [(688,(30,93,178)),(701,(32,94,181)),(719,(27,125,201)),(725,(33,143,208))]
    hits=[]
    def matches(pixel,want):
        return len(pixel)>=3 and all(abs(v-e)<=14 for v,e in zip(pixel,want))
    try:
        for name,cx in zip(CATEGORIES,TAB_X):
            if all(sum(matches(rgb(cx+dx,y),want)
                       for dx in (-95,-75,75,95)) >= 3 for y,want in rows):
                hits.append(name)
    except (IndexError,KeyError,TypeError):
        return None
    return hits[0] if len(hits)==1 else None


def tab_point(lines, category):
    """Read each crop separately, including OCR that splits PP from 药剂."""
    from unicodedata import normalize
    parts={k:[] for k in CATEGORIES}
    for text,p in lines:
        if (not isinstance(text,str) or not isinstance(p,tuple) or len(p)!=2
                or not all(type(v) is int for v in p) or not 685<=p[1]<731):
            return None
        word=''.join(normalize('NFKC',text).split()).upper()
        if not word:continue
        for key,cx in zip(CATEGORIES,TAB_X):
            if abs(p[0]-cx)<=60:
                parts[key].append((p[0],p[1],word))
                break
        else:return None
    found={}
    for key,cx in zip(CATEGORIES,TAB_X):
        words=sorted(parts[key])
        # All three labels must be exact. Never discard extra purchase text,
        # duplicate fragments, another line, or borrow text from a sibling tab.
        if ''.join(w for x,y,w in words)!=CATEGORIES[key]:return None
        xs=[x for x,y,w in words]
        ys=[y for x,y,w in words]
        x=(xs[0]+xs[-1])//2
        if (abs(x-cx)>35 or xs[-1]-xs[0]>80 or max(ys)-min(ys)>8
                or len(set(xs))!=len(xs)):return None
        found[key]=(x,sum(ys)//len(ys))
    return found.get(category)


def lz4_block(src, expected):
    out=bytearray();off=0
    while off<len(src):
        tag=src[off];off+=1;lit=tag>>4
        if lit==15:
            while True:
                v=src[off];off+=1;lit+=v
                if v!=255:break
        out+=src[off:off+lit];off+=lit
        if len(out)>expected:raise ValueError('LZ4 literal size')
        if off==len(src):break
        back=src[off]|(src[off+1]<<8);off+=2;n=(tag&15)
        if n==15:
            while True:
                v=src[off];off+=1;n+=v
                if v!=255:break
        n+=4
        if not 0<back<=len(out) or len(out)+n>expected:raise ValueError('LZ4 match size')
        frag=out[-back:];out+=(frag*((n+back-1)//back))[:n]
    if len(out)!=expected:raise ValueError('LZ4 output length')
    return bytes(out)


def cstring(r):
    value=bytearray()
    while True:
        c=r.read(1)
        if c==b'\0':return bytes(value)
        if not c or len(value)>4096:raise ValueError('invalid C string')
        value+=c


def readn(r,fmt,order='<'):
    return struct.unpack(order+fmt,r.read(struct.calcsize(order+fmt)))


def bundle_files(path):
    data=path.read_bytes();f=io.BytesIO(data)
    if cstring(f)!=b'UnityFS' or readn(f,'I','>')!=(8,):raise ValueError('unsupported UnityFS')
    cstring(f); version=cstring(f)
    if not version.startswith(b'2022.3.'):raise ValueError('unsupported Unity version')
    total,cs,us,flags=readn(f,'QIII','>');pos=(f.tell()+15)&~15
    if total!=len(data) or us>2_000_000 or cs>us or flags&128 or flags&63!=3:raise ValueError('bundle header')
    info=lz4_block(data[pos:pos+cs],us)
    r=io.BytesIO(info);r.read(16)
    count,=readn(r,'I','>')
    if count>10000:raise ValueError('too many bundle blocks')
    blocks=[readn(r,'IIH','>') for _ in range(count)]
    if sum(n for n,_,_ in blocks)>200_000_000:raise ValueError('bundle size')
    count,=readn(r,'I','>')
    if count>100:raise ValueError('bundle directory')
    chunks=[(readn(r,'QQI','>'),cstring(r).decode('ascii')) for _ in range(count)]
    start=pos+cs
    if flags&512:start=(start+15)&~15
    buf=bytearray()
    for un,co,fl in blocks:
        chunk=data[start:start+co];start+=co
        mode=fl&63
        if mode==3 or mode==2:buf.extend(lz4_block(chunk,un))
        elif mode==0 and co==un:buf.extend(chunk)
        else:raise ValueError('unsupported bundle block')
    if start!=len(data):raise ValueError('bundle byte length')
    out={}
    for (offset,size,_),name in chunks:
        if offset+size>len(buf) or name in out:raise ValueError('bundle directory bounds')
        out[name]=bytes(buf[offset:offset+size])
    return out


def texture_objects(a):
    if len(a)<48 or struct.unpack_from('>I',a,8)[0]!=22 or a[16]!=0:
        raise ValueError('unsupported serialized file')
    metadata,size,offset=struct.unpack_from('>IQQ',a,20)
    if size!=len(a) or offset>len(a) or metadata>offset:raise ValueError('serialized bounds')
    r=io.BytesIO(a);r.seek(48)
    if not cstring(r).startswith(b'2022.3.'):raise ValueError('serialized Unity version')
    target,tt,count=readn(r,'i?i')
    if not tt or not 0<=count<1000:raise ValueError('serialized type tree')
    types=[]
    for _ in range(count):
        cls,_,_=readn(r,'i?h')
        if cls==114:r.read(16)
        r.read(16)
        nn,ns=readn(r,'ii')
        if not 0<=nn<20000 or not 0<=ns<2_000_000:raise ValueError('typetree bounds')
        r.seek(nn*32+ns,1)
        deps,=readn(r,'i')
        if not 0<=deps<10000:raise ValueError('dependencies')
        r.seek(deps*4,1);types.append(cls)
    count,=readn(r,'i')
    if not 0<=count<100000:raise ValueError('object count')
    for _ in range(count):
        r.seek((r.tell()+3)&~3)
        pid,st,sz,ti=readn(r,'qqIi')
        if st<0 or offset+st+sz>len(a) or ti<0 or ti>=len(types):raise ValueError('object bounds')
        if types[ti]!=28:continue  # Texture2D
        obj=a[offset+st:offset+st+sz]
        if len(obj)<124:continue
        n,=struct.unpack_from('<I',obj)
        if n!=6:continue
        name=obj[4:10]
        if not name.isdigit():continue
        yield int(name),obj


def decode_texture(obj, files, Image):
    # Texture2D 2022.3.51f1, six-digit item names, stream layout; validate
    # width, height, format, byte count, archive only, exact mip count.
    w,h,sz,stripped,fmt,mips=struct.unpack_from('<6I',obj,20)
    start,streamsz,pathlen=struct.unpack_from('<QII',obj,108)
    archive=obj[124:124+pathlen].decode('ascii')
    if not archive.startswith('archive:/') or not 0<pathlen<200:raise ValueError('texture stream path')
    name=archive.rsplit('/',1)[-1]
    if (w,h,fmt,mips,stripped)!=(128,128,25,1,0) or sz!=16384 or streamsz!=sz:
        raise ValueError('unsupported medicine texture')
    raw=files[name][start:start+streamsz]
    if len(raw)!=streamsz:raise ValueError('texture stream bounds')
    header=struct.pack('<31I',124,0x00081007,h,w,len(raw),0,1,*([0]*11),32,4,
                       int.from_bytes(b'DX10','little'),0,0,0,0,0,0x1000,0,0,0,0)
    rgba=Image.open(io.BytesIO(b'DDS '+header+struct.pack('<5I',98,3,0,1,0)+raw))
    return rgba.convert('RGBA').transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def official_categories(db_path):
    with sqlite3.connect(Path(db_path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        rows=db.execute('select item_id,hp,pp,remove_mon_stat,remove_all_mon_stat,remove_bt_lv_down from battle_items').fetchall()
    categories={k:set() for k in CATEGORIES}
    for item,hp,pp,s1,s2,s3 in rows:
        if hp and hp>0:categories['HP'].add(item)
        if pp and pp>0:categories['PP'].add(item)
        if s1 or s2 or s3:categories['STATUS'].add(item)
    if any(i not in categories[k] for i,k in RECOMMENDED.items()):raise ValueError('official category changed')
    # Include all HP and PP competitors and any status entry appearing in them.
    return categories


def icon_samples(image):
    views=[]
    for size in (56,60,64,68,72,76,80,84,90):
        scaled=image.resize((size,size))
        pixels=scaled.load(); samples=[]
        for y in range(4,int(size*.76),5):
            for x in range(4,size-3,5):
                r,g,b,a=pixels[x,y]
                if a>=242:samples.append([x-size//2,y-size//2,r,g,b])
        if len(samples)>=30:views.append(samples)
    if not views:raise ValueError('opaque icon samples absent')
    return views


def prepare(game,db_path,pillow_dir=None):
    if pillow_dir:sys.path.insert(0,str(pillow_dir))
    from PIL import Image
    categories=official_categories(db_path)
    ids=categories['HP']|categories['PP']
    base=Path(game)/'Seer_Data'/'yoo'/'DefaultPackage'
    mf=base/'ManifestFiles'
    version=(mf/'PackageManifest_DefaultPackage.version').read_text().strip()
    if not re.fullmatch(r'[0-9]{14}',version):raise ValueError('manifest version')
    manifest=(mf/f'PackageManifest_DefaultPackage_{version}.bytes').read_bytes()
    for i in ids:
        if f'Assets/Art/Ui/assets/item/petItem/icon/{i}.png'.encode() not in manifest:
            raise ValueError(f'missing medicine manifest id {i}')
    bundles=re.findall(rb'defaultpackage_assets_art_ui_assets_item_petitem_[0-9]+\.bundle.{4}\x20\x00([0-9a-f]{32})',manifest,re.S)
    if not 1<=len(bundles)<=16:raise ValueError('petitem bundle map')
    found={}
    for digest in bundles:
        h=digest.decode()
        path=base/'CacheBundleFiles'/h[:2]/h/'__data'
        if not path.is_file():continue
        files=bundle_files(path)
        for name,contents in files.items():
            if name.endswith('.resS'):continue
            for i,obj in texture_objects(contents):
                if i not in ids:continue
                if i in found:raise ValueError(f'duplicate medicine texture {i}')
                found[i]=icon_samples(decode_texture(obj,files,Image))
    if set(found)!=ids:raise ValueError(f'missing cached official icons {sorted(ids-set(found))}')
    return {'schema':CACHE_VERSION,'manifest_sha256':hashlib.sha256(manifest).hexdigest(),
            'manifest_version':version,'game_root':str(Path(game).resolve()),'categories':{k:sorted(v) for k,v in categories.items()},'icons':found}


def load_cache(path):
    try:
        cache=json.loads(Path(path).read_text(encoding='utf-8'))
        if (not isinstance(cache,dict) or cache.get('schema')!=CACHE_VERSION or
                not isinstance(cache['icons'],dict) or
                set(cache['icons'])!={str(i) for k in ('HP','PP') for i in cache['categories'][k]} or
                any(i not in cache['categories'][k] for i,k in RECOMMENDED.items())):return None
        # A missing or malformed rival view would make an ambiguous slot look
        # unique. Validate every identity once, before entering the frame loop.
        for views in cache['icons'].values():
            if not isinstance(views,list) or not views:return None
            for view in views:
                if not isinstance(view,list) or len(view)<30:return None
                for point in view:
                    if (not isinstance(point,list) or len(point)!=5
                            or not all(type(n) is int for n in point)
                            or not all(-45<=n<=45 for n in point[:2])
                            or not all(0<=n<=255 for n in point[2:])):return None
        manifest_dir=Path(cache['game_root'])/'Seer_Data'/'yoo'/'DefaultPackage'/'ManifestFiles'
        version=(manifest_dir/'PackageManifest_DefaultPackage.version').read_text().strip()
        if version!=cache['manifest_version']:return None
        manifest=manifest_dir/f'PackageManifest_DefaultPackage_{version}.bytes'
        if hashlib.sha256(manifest.read_bytes()).hexdigest()!=cache['manifest_sha256']:return None
        return cache
    except (OSError,ValueError,TypeError,KeyError):return None


def locate_icon(rgb, cache, item, category):
    if not cache or RECOMMENDED.get(item)!=category:return None
    candidates=cache['categories'].get(category,[])
    icons=cache['icons']
    if item not in candidates or any(str(i) not in icons for i in candidates):return None
    # Compare only opaque upper-icon pixels (avoid the count in lower right).
    # First require a unique low-error target slot, then compare it against
    # EVERY extracted HP/PP identity, even medicine shared by two categories.
    offsets=((0,0),(0,-5),(0,5),(-3,0),(3,0),(-3,-5),(3,-5),(-3,5),(3,5))
    def score(i,cx,cy,limit):
        best=256
        for view in icons[str(i)]:
            if len(view)<30:continue
            channels=3*len(view)
            budget=math.ceil(min(limit,best)*channels)
            for ox,oy in offsets:
                total=0
                for dx,dy,r,g,b in view:
                    rr,gg,bb=rgb(cx+dx+ox,cy+dy+oy)
                    total+=abs(rr-r)+abs(gg-g)+abs(bb-b)
                    # Remaining channel errors cannot lower this sum.
                    if total>budget:break
                else:
                    if total==0:return 0
                    best=min(best,total/channels)
                    budget=total
        return best
    hits=[]
    for cx,cy in SLOTS:
        target=score(item,cx,cy,MAX_ICON_ERROR)
        if target<=MAX_ICON_ERROR:
            hits.append((target,cx,cy))
            if len(hits)>1:return None
    if len(hits)!=1:return None
    target,cx,cy=hits[0]
    for i in icons:
        if str(i)==str(item):continue
        rival=score(i,cx,cy,target+MIN_ICON_MARGIN)
        if rival-target<MIN_ICON_MARGIN:return None
    return (cx,cy)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--game',type=Path,required=True)
    parser.add_argument('--db',type=Path,required=True)
    parser.add_argument('--pillow',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    cache=prepare(args.game,args.db,args.pillow)
    args.output.write_text(json.dumps(cache,separators=(',',':')),encoding='utf-8')
    print(f"Derived {len(cache['icons'])} official icon identities from {cache['manifest_version']}")


if __name__=='__main__':
    main()
