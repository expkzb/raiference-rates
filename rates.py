"""Refresh public GPU list prices. A bad feed keeps its last valid snapshot."""
import datetime, json, re, subprocess, sys, pathlib, html
from concurrent.futures import ThreadPoolExecutor

out = pathlib.Path(__file__).with_name('rates.json')
sources = {
    'Lambda': ('https://lambda.ai/instances', 'instance'),
    'Modal': ('https://modal.com/pricing', 'serverless'),
    'Runpod': ('https://www.runpod.io/pricing', 'instance'),
    'DigitalOcean': ('https://www.digitalocean.com/pricing/gpu-droplets', 'instance'),
    'Beam': ('https://www.beam.cloud/pricing', 'serverless'),
    'Cerebrium': ('https://www.cerebrium.ai/pricing', 'serverless'),
    'Baseten': ('https://www.baseten.co/pricing/', 'managed'),
}
memory = {'T4':16,'L4':24,'A10':24,'L40S':48,'A100 40GB':40,'A100 80GB':80,
          'H100 SXM5':80,'H100':80,'H200 SXM':141,'H200':141,'B200':180,'RTX PRO 6000':96}

def clean(t):
    t = re.sub(r'<(script|style)\b.*?</\1>', '', t, flags=re.S|re.I)
    return ' '.join(html.unescape(re.sub('<[^>]*>', ' ', t)).split())

def parse(provider,src):
    rows = []
    def add(name,gb,price):
        name = name.replace(' Generation','').replace('PCIE','PCIe').replace('L40s','L40S')
        if 'MIG' in name:
            return
        if not re.fullmatch(r'[A-Za-z0-9™ .-]{2,35}',name) or not 1<=int(gb)<=512 or not 0<float(price)<50:
            raise ValueError('Unexpected model or price')
        rows.append([name,int(gb),round(float(price),6)])

    s = clean(src)
    if provider == 'Lambda':
        tables = re.findall('<table.*?</table>',src,re.S)
        if len(tables)!=4:
            raise ValueError('Check single GPU table')
        for tr in re.findall('<tr.*?</tr>',tables[-1],re.S):
            m=re.fullmatch(r'NVIDIA (.+?) (\d+) GB .*?\$\s*([\d.]+)',clean(tr))
            if m: add(*m.groups())
        if not any(r[0]=='A10' for r in rows):
            raise ValueError('Single GPU marker missing')
    elif provider in ('Modal','Cerebrium'):
        pattern = (r'Nvidia ([A-Za-z0-9 ,]+?) \$\s*(0\.\d+) [0-9 .]+ / sec' if provider=='Modal'
                   else r'(B200|H200|H100|RTX PRO 6000|A100 \(\d+GB\)|L40s|A10|L4|T4) \$\s*(0\.\d+) /s\b')
        for label,price in re.findall(pattern,s):
            key=re.sub('[(),]','',label).replace(' GB','GB').upper()
            if key in memory:
                add(key.split(' ')[0] if key.startswith('A100') else key,memory[key],float(price)*3600)
    elif provider == 'Runpod':
        pods = s.split('GPU Per hour Per second',1)[1].split('Thank you!',1)[0]
        for gb,p,name in re.findall(r'(\d+) GB (?:VRAM|HBM3e) \d+ GB RAM \d+ vCPUs \$\s*([.\d]+) /hr \d+ GB (?:VRAM|HBM3e) \d+ GB RAM \d+ vCPUs Deploy (RTX Pro 6000|(?:RTX |Pro )?[A-Za-z0-9]+(?: (?:NVL|SXM|PCIe|Ada|Pro 6000|6000 Ada|MIG \d+GB))?)',pods):
            add(name,gb,p)
    elif provider=='DigitalOcean':
        for name,p,gb in re.findall(r'(?:NVIDIA |AMD )([A-Za-z0-9™ ]+?) \$([.\d]+) /GPU/hour On-Demand Price GPUs per Droplet (?:1|Choose between 1 or 8 GPU.s per droplet) GPU Memory (\d+) GB',s):
            add(name,gb,p)
    elif provider=='Beam':
        serverless=s.split('GPU Tasks Per hour Per second',1)[1].split('CPU and memory',1)[0]
        for row in re.findall(r'((?:RTX )?[A-Z]\d+ \w+|RTX \d+ PCIE) (\d+) GB VRAM [ .]+\$([.\d]+) /hr',serverless):
            add(*row)
    elif provider=='Baseten':
        s=s.split('Dedicated Inference Compute pricing',1)[1].split('Training Serverless',1)[0]
        for row in re.findall(r'GPU ([A-Za-z0-9 -]+?) Memory (\d+) GiB VRAM Per Minute \$[.\d]+ Approx / hour \$([.\d]+)',s):
            add(*row)
    if len(rows)<5 or len({tuple(r[:2]) for r in rows})!=len(rows):
        raise ValueError(f'Incomplete or duplicate rows: {rows}')
    return rows

def fetch(provider):
    url,kind=sources[provider]
    try:
        src=subprocess.check_output(['curl','-fsSL','--max-time','25',url]).decode()
        rows=parse(provider,src)
        print(provider,len(rows))
        return dict(url=url,kind=kind,at=datetime.datetime.now(datetime.timezone.utc).isoformat(),rows=rows)
    except Exception as e:
        print(provider,'kept previous snapshot',repr(e),file=sys.stderr)

if __name__=='__main__':
    data=json.loads(out.read_text()) if out.exists() else {}
    with ThreadPoolExecutor(5) as pool:
        for name,record in zip(sources,pool.map(fetch,sources)):
            if record: data[name]=record
    if data:
        tmp=out.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,indent=1))
        tmp.replace(out)
