import os,json,time,socket,sqlite3,struct,hashlib,threading,queue,subprocess,statistics,math,concurrent.futures,shutil
from pathlib import Path
import ctypes
BASE=Path(__file__).resolve().parent
DATA=Path(os.environ['LOCALAPPDATA'])/'NodeScore'
DATA.mkdir(exist_ok=True)
SETTINGS=DATA/'settings.json'
V=Path(json.loads(SETTINGS.read_text(encoding='utf8'))['directory']) if SETTINGS.exists() else None
CORE=V/'bin/sing_box/sing-box.exe' if V else None
HIST=DATA/'scores.json'
STOP=threading.Event()
Q=queue.Queue()
LOCK=threading.Lock()
FLAGS=subprocess.CREATE_NO_WINDOW
TARGETS=[('ChatGPT','https://chatgpt.com/'),('Claude','https://claude.ai/'),('Gemini','https://gemini.google.com/app')]
def nodes():
    if not CORE.is_file():raise RuntimeError('找不到 sing-box，请检查 v2rayN 路径')
    db=sqlite3.connect((V/'guiConfigs/guiNDB.db').as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    try:
        result={}
        for row in db.execute("select p.*,e.delay from ProfileItem p left join ProfileExItem e using(IndexId) where p.ConfigType=5 order by case when delay>0 then delay else 99999 end"):
            r=dict(row)
            if (r['Remarks'] or '').startswith(('【🔗','【📅')):continue
            k=hashlib.sha256(json.dumps([r[x] for x in ('Remarks','Address','Port','Network','StreamSecurity','Subid','TransportExtra','Sni','PublicKey','Password')]).encode()).hexdigest()
            result[k]=r
        return result
    finally:db.close()
def outbound(r):
    tr=json.loads(r['TransportExtra'] or '{}')
    pr=json.loads(r['ProtoExtra'] or '{}')
    if r['Network'] not in ('raw','tcp','ws','') or r['StreamSecurity'] not in ('','tls','reality') or pr.get('VlessEncryption') not in ('none','',None):raise ValueError()
    o=dict(type='vless',server=r['Address'],server_port=r['Port'],uuid=r['Password'],flow=pr.get('Flow') or '')
    if r['StreamSecurity']:o['tls']=dict(enabled=True,server_name=r['Sni'] or r['Address'])
    if r['StreamSecurity']=='reality':o['tls'].update(utls=dict(enabled=True,fingerprint=r['Fingerprint'] or 'chrome'),reality=dict(enabled=True,public_key=r['PublicKey'],short_id=r['ShortId'] or ''))
    if r['Network']=='ws':o['transport']=dict(type='ws',path=tr.get('Path') or '/',headers={'Host':tr.get('Host') or r['Sni'] or r['Address']})
    return o
def checkstop():
    if STOP.is_set():raise InterruptedError()
from contextlib import ExitStack
from udp_score import batch_series, metrics, combine


def deep_group(outbounds, clock, progress):
    # Each timer group owns one core with a dedicated route per node.
    cfg = dict(log={'disabled':True},inbounds=[],outbounds=[],route={'rules':[]})
    ports = {}
    with ExitStack() as reservations:
        for i,(key,out) in enumerate(outbounds.items()):
            sock = reservations.enter_context(socket.socket())
            sock.bind(('127.0.0.1',0))
            port = ports[key] = sock.getsockname()[1]
            tag = f'in-{i}'
            cfg['inbounds'].append(dict(type='mixed',tag=tag,listen='127.0.0.1',listen_port=port))
            cfg['outbounds'].append(dict(out,tag=f'out-{i}'))
            cfg['route']['rules'].append(dict(inbound=[tag],action='route',outbound=f'out-{i}'))
    checkstop()
    with ExitStack() as stack:
        proc=subprocess.Popen([str(CORE),'run','-c','stdin'],stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS,cwd=CORE.parent)
        def cleanup():
            if proc.poll() is None:proc.terminate()
            proc.wait()
        stack.callback(cleanup)
        with proc.stdin as stream:stream.write(json.dumps(cfg).encode())
        STOP.wait(1)
        checkstop()
        def check():
            checkstop()
            if proc.poll() is not None:raise RuntimeError('核心已退出')
        check()
        sockets={}
        def read_exact(s,n):
            buf=b''
            while len(buf)<n:
                part=s.recv(n-len(buf))
                if not part:raise ConnectionError()
                buf+=part
            return buf
        for key,port in ports.items():
            check()
            ctrl=stack.enter_context(socket.create_connection(('127.0.0.1',port),timeout=3))
            ctrl.sendall(bytes.fromhex('050100'))
            if read_exact(ctrl,2)!=bytes.fromhex('0500'):raise ConnectionError()
            ctrl.sendall(bytes.fromhex('05030001000000000000'))
            reply=read_exact(ctrl,10)
            if reply[:4]!=bytes.fromhex('05000001'):raise ConnectionError()
            u=stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM))
            u.connect(('127.0.0.1',int.from_bytes(reply[-2:],'big')))
            sockets[key]=u
        h=b'stun.cloudflare.com'
        header=bytes([0,0,0,3,len(h)])+h+struct.pack('!H',3478)+bytes.fromhex('000100002112a442')
        return batch_series(sockets,header,clock,check,progress,
                            .5 if clock is time.perf_counter else 0)


def deep_run(keys,rows,mode):
    for base in range(0,len(keys),6):
        if STOP.is_set():return
        outs={}
        for k in keys[base:base+6]:
            try:outs[k]=outbound(rows[k])
            except Exception:
                Q.put(('state',k,'配置不支持'))
                continue
            Q.put(('state',k,'测试中'))
        if not outs:continue
        def report(n):
            Q.put(('batch',list(outs),(base//6+1,n)))
        try:
            report(0)
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                a=pool.submit(deep_group,outs,time.monotonic,lambda _:None)
                b=pool.submit(deep_group,outs,time.perf_counter,report)
                first,second=a.result(),b.result()
            checkstop()
            stamp=time.strftime('%m-%d %H:%M')
            for k in outs:
                data=dict(combine(first[k],second[k]),gt=stamp,batch_size=len(outs))
                Q.put(('result',k,data))
        except InterruptedError:return
        except Exception:
            for k in outs:Q.put(('state',k,'深测失败'))
    # Keep HTTP traffic out of the UDP measurement window.
    if mode=='综合' and not STOP.is_set():
        Q.put(('phase',None,None))
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for _ in pool.map(lambda k:probe(k,rows[k],'AI',30),keys):pass


def game(port,n,k):
    return dict(measure(port,n),groups=[],rule=2)


def measure(port,n):
    h=b'stun.cloudflare.com'
    header=b'\0\0\0\3'+bytes([len(h)])+h+struct.pack('!H',3478)+bytes.fromhex('000100002112a442')
    samples=[]
    with socket.create_connection(('127.0.0.1',port),timeout=3) as s,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as u:
        s.sendall(bytes.fromhex('050100'))
        if s.recv(2)!=b'\x05\0':raise OSError()
        s.sendall(bytes.fromhex('05030001000000000000'))
        a=s.recv(64)
        if len(a)<10 or a[1]!=0:raise OSError()
        u.connect(('127.0.0.1',int.from_bytes(a[-2:],'big')))
        for i in range(n+1):
            if i:samples.append(None)
            checkstop()
            key=os.urandom(12);t=time.perf_counter();u.send(header+key)
            while True:
                left=2-(time.perf_counter()-t)
                if left<=0:break
                u.settimeout(left)
                try:d=u.recv(4096)
                except socket.timeout:break
                if bytes.fromhex('0101') in d and header[-4:]+key in d:
                    if i:samples[-1]=round((time.perf_counter()-t)*1000,1)
                    break
            STOP.wait(.14)
    return metrics(samples)
def site(port,target):
    checkstop()
    name,url=target
    cmd=[str(Path(os.environ['SystemRoot'])/'System32/curl.exe'),'-q','-s','--proxy',f'http://127.0.0.1:{port}','--noproxy','','--max-time','7','-L','--max-redirs','4','--proto-redir','=https','-o','NUL','-w','%{http_code} %{time_starttransfer} %{url_effective}',url]
    a=subprocess.run(cmd,capture_output=True,creationflags=FLAGS,timeout=10)
    if a.returncode:return ('超时' if a.returncode==28 else '连接失败',0)
    code,t,final=a.stdout.decode(errors='replace').split(' ',2);ms=round(float(t)*1000)
    if any(s in final.lower() for s in ('unsupported','unavailable','not-available','restricted')):return ('地区提示',0)
    if code!='200':return (code,0)
    return (str(ms)+' ms',max(30,100-ms/35))
def probe(k,r,mode,n):
    proc=None
    try:
        checkstop();Q.put(('state',k,'测试中'))
        with LOCK:
            checkstop()
            with socket.socket() as ss:
                ss.bind(('127.0.0.1',0));port=ss.getsockname()[1]
            cfg={'log':{'disabled':True},'inbounds':[dict(type='mixed',listen='127.0.0.1',listen_port=port)],'outbounds':[outbound(r)]}
            proc=subprocess.Popen([str(CORE),'run','-c','stdin'],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS,cwd=CORE.parent)
            proc.stdin.write(json.dumps(cfg).encode());proc.stdin.close()
            for _ in range(70):
                checkstop()
                if proc.poll()!=None:raise OSError()
                try:
                    with socket.create_connection(('127.0.0.1',port),timeout=.04):break
                except OSError:time.sleep(.025)
            else:raise OSError()
        data={};now=lambda:time.strftime('%m-%d %H:%M')
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            if mode!='AI':gf=pool.submit(game,port,n,k)
            if mode!='游戏':
                tests=list(pool.map(lambda x:site(port,x),TARGETS))
                data.update(ai=round(sum(t[1] for t in tests)/3),sites=[t[0] for t in tests],at=now())
            if mode!='AI':data.update(gf.result(),gt=now())
        checkstop();Q.put(('result',k,data))
    except InterruptedError:pass
    except Exception:
        if not STOP.is_set():Q.put(('state',k,'失败 · 保留旧值'))
    finally:
        if proc:
            if proc.poll()==None:proc.terminate()
            proc.wait()
def run(keys,rows,mode,n):
    try:
        if mode!='AI' and n==300:return deep_run(keys,rows,mode)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for _ in pool.map(lambda k:probe(k,rows[k],mode,n),keys):pass
    finally:Q.put(('end',None,None))


from PySide6.QtCore import Qt,QTimer,QSize,QRect,QPoint,QLockFile,QProcess
from PySide6.QtGui import QFont,QIcon,QPixmap,QPainter,QColor,QPen,QShortcut,QKeySequence,QBrush,QDesktopServices
from PySide6.QtWidgets import *
from PySide6.QtSvg import QSvgRenderer
import sys
PREF=DATA/'view.json'
A=Qt.AlignCenter
def loadfile(path):
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
def write(path,data):
    t=path.with_suffix('.part')
    t.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    t.replace(path)
def symbol(path,col='#51657F',size=18):
    pm=QPixmap(size*2,size*2);pm.fill(Qt.transparent)
    p=QPainter(pm);QSvgRenderer(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path stroke="{col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none" d="{path}"/></svg>'.encode()).render(p);p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)
def line(parent,space=10):
    h=QHBoxLayout();h.setSpacing(space);parent.addLayout(h);return h
def label(h,t,style=''):
    l=QLabel(t);l.setStyleSheet(style);l.setTextFormat(Qt.PlainText);h.addWidget(l);return l
def button(h,t,fn,kind='',tip=''):
    b=QPushButton(t);b.setObjectName(kind);b.setCursor(Qt.PointingHandCursor);b.clicked.connect(lambda:fn());b.setToolTip(tip or t);h.addWidget(b);return b
def group(h,values):
    c=QComboBox();c.addItems(values);c.setMinimumHeight(26);h.addWidget(c);return c
STYLE="""
QWidget{font:13px "Microsoft YaHei UI";color:#252525}
QWidget#main{background:#f5f5f5}
QPushButton{border:1px solid transparent;padding:4px 9px}
QPushButton:hover,QPushButton:checked{background:#dfedfa;border-color:#a6c9e6}
QPushButton:disabled{color:#999}
QLineEdit,QComboBox{background:white;border:1px solid #bbb;padding:3px 6px}
QTableWidget{background:white;gridline-color:#e8e8e8;border:1px solid #ccc;selection-background-color:#cce8ff;selection-color:#111}
QTableWidget::item{padding:0 4px}
QHeaderView::section{background:#f0f0f0;border:0;border-right:1px solid #d3d3d3;border-bottom:1px solid #ccc;padding:6px 0;color:#414141}
QProgressBar{border:0;background:#ddd}
QProgressBar::chunk{background:#1676bd}
"""
class Window(QMainWindow):
    titles=['选','收藏','别名','游戏分','AI 分','延迟 (ms)','抖动 (ms)','超时率','P95 (ms)','ChatGPT','Claude','Gemini','状态']
    fields=['','','','game','ai','ms','jit','loss','p95','s0','s1','s2','']
    def __init__(self):
        super().__init__()
        self.setWindowTitle('节点评分 - NodeScore')
        screen=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1390,screen.width()-40),min(850,screen.height()-55));self.setMinimumSize(860,530)
        self.hist=loadfile(HIST);self.pref=loadfile(PREF);self.favs=set(self.pref.get('stars',[]))
        self.mark=set();self.busy=False;self.closing=False;self.tab=0;self.states={};self.rows={}
        self.col=self.pref.get('sort',3);self.desc=self.pref.get('desc',True)
        w=QWidget();w.setObjectName('main');self.setCentralWidget(w)
        layout=panel=QVBoxLayout(w);layout.setContentsMargins(4,3,4,3);layout.setSpacing(3)
        h=line(panel,4)
        self.choosebtn=button(h,"选择目录",self.choose)
        self.refresh=button(h,'刷新节点',self.reload,'','刷新 v2rayN 节点   F5')
        self.mode=group(h,['综合','游戏','AI']);self.depth=group(h,['快速 · 10 次','标准 · 30 次','深测 · 2×300 次'])
        self.depth.setCurrentIndex(self.pref.get("depth",1));self.mode.currentIndexChanged.connect(lambda i:self.depth.setEnabled(i!=2 and not self.busy))

        self.mode.setCurrentIndex(self.pref.get("mode",0))
        self.stopbtn=button(h,'停止',self.stop,'stop','停止本轮   Esc');self.stopbtn.hide()
        self.listbtn=button(h,'测试列表',lambda:self.start(self.keys),'','测试当前筛选结果')
        self.startbtn=button(h,'测试所选',self.startselected,'primary','优先测试已勾选节点，否则测试高亮行   Ctrl+Enter')
        h.addStretch();button(h,'帮助',self.help,'','F1')
        h=line(panel,5);self.search=QLineEdit();self.search.setClearButtonEnabled(True);self.search.setPlaceholderText('搜索节点 / 地区     Ctrl+F')
        self.search.addAction(symbol('M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6'),QLineEdit.LeadingPosition)
        self.search.setMinimumWidth(185);self.search.setMaximumWidth(310);h.addWidget(self.search,1)
        self.tabs=[]
        for i,t in enumerate(['全部','收藏','已测','未测']):
            b=button(h,t,lambda i=i:self.filter(i),'tab');b.setCheckable(True);self.tabs.append(b)
        self.tabs[0].setChecked(True);h.addStretch()
        self.allbtn=button(h,'全选当前',self.toggleall,'tab','勾选或取消当前筛选结果   Ctrl+A')
        button(h,'清空勾选',self.clear,'tab','取消全部勾选，包括筛选隐藏的节点')
        t=self.table=QTableWidget(0,len(self.titles));panel.addWidget(t,1)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection);t.setWordWrap(False);t.setShowGrid(True);t.verticalHeader().hide();t.verticalHeader().setDefaultSectionSize(27)
        t.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel);t.setMouseTracking(True)
        head=t.horizontalHeader();head.setMinimumSectionSize(31);head.setStretchLastSection(False);head.setHighlightSections(False)
        for i,width in enumerate([38,48,234,78,72,76,73,78,75,98,90,90,120]):t.setColumnWidth(i,width)
        t.setHorizontalHeaderLabels(self.titles);head.setSectionResizeMode(2,QHeaderView.Interactive)
        head.sectionClicked.connect(self.sort);t.cellClicked.connect(self.itemclick);t.cellDoubleClicked.connect(lambda i,c:self.info(i) if c>=2 else None)
        t.setContextMenuPolicy(Qt.CustomContextMenu);t.customContextMenuRequested.connect(self.menu)
        self.progress=QProgressBar();self.progress.setTextVisible(False);self.progress.setFixedHeight(5);layout.addWidget(self.progress);self.progress.setValue(0)
        h=line(layout,16);h.setContentsMargins(6,1,6,1)
        self.count=label(h,'');self.sel=label(h,'')
        self.message=label(h,'双击查看明细，右键打开菜单');h.addStretch()
        label(h,'VLESS  |  只读')
        self.search.textChanged.connect(self.render)
        for key,fn in [('Ctrl+F',self.search.setFocus),('F5',self.reload),('Ctrl+Return',self.startselected),('Esc',self.stop),('F1',self.help)]:
            QShortcut(QKeySequence(key),self,activated=fn)
        QShortcut(QKeySequence('Space'),t,activated=self.markrows)
        QShortcut(QKeySequence('Return'),t,activated=lambda:self.info(t.currentRow()))
        QShortcut(QKeySequence('Ctrl+A'),t,activated=self.toggleall).setContext(Qt.WidgetShortcut)
        self.reload();self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(140)

    def choose(self):
        global V,CORE
        if self.busy:return
        path=QFileDialog.getExistingDirectory(self,'选择可信的 v2rayN 安装目录',str(V or Path.home()))
        if not path:return
        root=Path(path)
        core=root/'bin/sing_box/sing-box.exe'
        if not core.is_file() or not (root/'guiConfigs/guiNDB.db').is_file():
            return QMessageBox.warning(self,'目录无效','未找到 guiConfigs/guiNDB.db 或 bin/sing_box/sing-box.exe')
        write(SETTINGS,{'directory':path})
        V,CORE=root,core
        self.rows={};self.states.clear();self.reload()
    def reload(self):
        if V is None:
            self.message.setText('请点击左上角「选择目录」，选择可信的 v2rayN 安装目录')
            return self.render()

        if self.busy:return
        try:self.rows=nodes()
        except Exception as e:QMessageBox.warning(self,'导入失败',str(e))
        self.mark.intersection_update(self.rows);self.render()
    def name(self,k):return self.rows[k]['Remarks'] or '未命名'
    def value(self,k,c):
        d=self.hist.get(k,{})
        if c==2:return self.name(k)
        if c==12:
            if k in self.states:return self.states[k]
            if 'game' in d and not d.get('rule'):return '旧版游戏分'
            return d.get('udp','已测 AI' if d else '未测')
        if 9<=c<=11:return d.get('sites',[None]*3)[c-9]
        return d.get(self.fields[c])
    def render(self,*args):
        query=self.search.text().strip().casefold()
        keys=[k for k in self.rows if query in self.name(k).casefold() and (True,k in self.favs,k in self.hist,k not in self.hist)[self.tab]]
        c=self.col
        def rank(k):
            v=self.value(k,c)
            if 9<=c<=11:return float(v.split()[0]) if v and v.endswith(' ms') else None
            return v
        self.keys=sorted([k for k in keys if rank(k)!=None],key=rank,reverse=self.desc)+[k for k in keys if rank(k)==None]
        t=self.table;t.setUpdatesEnabled(False);t.clearSelection();t.setCurrentCell(-1,-1)
        t.setHorizontalHeaderLabels([s+(' ↓' if self.desc else ' ↑') if j==c else s for j,s in enumerate(self.titles)])
        t.setRowCount(len(keys))
        for i,k in enumerate(self.keys):self.paintrow(i,k)
        t.setUpdatesEnabled(True);self.summary()
    def paintrow(self,i,k):
        for c in range(13):
            v=self.value(k,c)
            if c==0:v='☑' if k in self.mark else '☐'
            if c==1:v='★' if k in self.favs else '☆'
            it=QTableWidgetItem('' if v is None else str(v)+('%' if c==7 else ''))
            if c!=2:it.setTextAlignment(A)
            if c<2:
                it.setFont(QFont('Segoe UI Symbol',11))
                it.setForeground(QColor(('#e29516' if c else '#245adc') if k in (self.favs if c else self.mark) else '#777777'))
            it.setToolTip(['勾选测试','切换收藏'][c] if c<2 else self.name(k)+'  ·  双击查看详情')
            self.table.setItem(i,c,it)
    def summary(self):
        self.count.setText(f'{len(self.keys)} / {len(self.rows)} 个节点')
        self.sel.setText(f'已勾选 {len(self.mark)}')
        self.allbtn.setText('取消全选' if self.keys and self.mark.issuperset(self.keys) else '全选当前')
    def filter(self,i):
        self.tab=i
        for j,b in enumerate(self.tabs):b.setChecked(i==j)
        self.render()
    def save(self):write(PREF,dict(mode=self.mode.currentIndex(),depth=self.depth.currentIndex(),stars=list(self.favs),sort=self.col,desc=self.desc))
    def sort(self,c):
        if c==0:return self.toggleall()
        if c==1:return self.filter(0 if self.tab==1 else 1)
        self.desc=not self.desc if c==self.col else c in (3,4)
        self.col=c;self.save();self.render()
    def toggleall(self):
        (self.mark.difference_update if self.mark.issuperset(self.keys) else self.mark.update)(self.keys);self.render()
    def clear(self):self.mark.clear();self.render()
    def selected(self):return [self.keys[x.row()] for x in self.table.selectionModel().selectedRows()]
    def markrows(self):
        picked=self.selected()
        for k in picked:self.itemclick(self.keys.index(k),0)
    def itemclick(self,i,c):
        if c>1:return
        k=self.keys[i];s=self.mark if not c else self.favs;s.symmetric_difference_update([k])
        if c:self.save()
        if c and self.tab==1:return self.render()
        self.paintrow(i,k);self.summary()
    def menu(self,p):
        i=self.table.rowAt(p.y())
        if i<0:return
        k=self.keys[i];m=QMenu(self)
        m.addAction('查看明细',lambda:self.info(i))
        m.addAction('只测此节点',lambda:self.start([k])).setEnabled(not self.busy)
        m.addAction('取消收藏' if k in self.favs else '加入收藏',lambda:self.itemclick(i,1))
        m.addAction('复制别名',lambda:QApplication.clipboard().setText(self.name(k)))
        m.exec(self.table.viewport().mapToGlobal(p))
    def info(self,i):
        if i<0:return
        k=self.keys[i];d=self.hist.get(k,{})
        lines=[self.name(k),'VLESS   ·   '+(self.rows[k]['StreamSecurity'] or '未标明传输加密'),'']
        for j in range(3,13):
            if j in (3,4):lines.append(self.titles[j]+'    '+str(d.get(self.fields[j]) if d.get(self.fields[j])!=None else '—')+'      '+d.get('gt' if j==3 else 'at',''))
            else:lines.append(self.titles[j]+'    '+(self.table.item(i,j).text() or '—'))
        if d.get('batch_size'):lines.append(f"同步深测 · 本批 {d['batch_size']} 个节点")
        if 'game' in d:
            if not d.get('rule'):lines.append('旧版游戏分，建议重新测试')
            else:
                for tag,g in zip(['A · 单调时钟','B · 高精度'] if d['groups'] else ['本次采样'],d['groups'] or [d]):
                    lines.extend(['',f"{tag}    {g['game']} 分    超时 {g['missing']}/{g['n']}",
                        f"中位 {g['ms']}    抖动 {g['jit']}    P95 {g['p95']}    P99 {g['p99']}    最高 {g['peak']} ms".replace('None','—'),
                        f"超过 100 ms   {g['slow']} 次      超过 150 ms   {g['severe']} 次"])
        box=QMessageBox(self);box.setWindowTitle('节点明细');box.setTextFormat(Qt.PlainText);box.setText('\n'.join(lines));box.exec()
    def help(self):
        QMessageBox.information(self,'使用说明','勾选跨筛选保留，测试所选优先使用全部勾选项。测试列表仅测当前筛选结果。深测每批最多 6 个节点同步跑两组，约 5 分钟。综合深测最后单独测 AI，主表显示高精度组指标，分数偏重较差组。\n\nCtrl+F 搜索    F5 刷新    空格 勾选高亮行\nCtrl+A 全选列表    Ctrl+Enter 测试所选    Esc 停止\n\n游戏分根据 Cloudflare STUN 的 UDP 延迟、抖动、超时、P95、尖峰和最高延迟 计算，不能代表 PUBG 实际延迟。AI 分按三站匿名网页响应速度和 HTTP 200 成功率计算，不能预测封号或登录。成绩保留最近一次，双击查看日期。TUN 可能影响测试。')

    def startselected(self):
        self.start([k for k in self.rows if k in self.mark] or self.selected())
    def start(self,keys):
        if self.busy:return
        if not keys:return self.message.setText('请先勾选节点，或选中要测试的行')
        self.save()
        self.deep=self.depth.currentIndex()==2 and self.mode.currentText()!='AI'
        self.batches=math.ceil(len(keys)/6)
        if self.deep and len(keys)>6:
            if QMessageBox.question(self,'分批深测',f'{len(keys)} 个节点分 {self.batches} 批，每批最多 6 个同步测试。UDP 预计约 {round(self.batches*5.1)} 分钟。继续吗？')!=QMessageBox.Yes:return
        self.busy=True;self.done=self.failed=0;self.total=len(keys);self.phase='UDP' if self.deep else '测试'

        self.progress.setRange(0,300*self.batches if self.deep else len(keys));self.progress.setValue(0)
        self.stopbtn.show();self.stopbtn.setEnabled(True)
        for b in (self.listbtn,self.startbtn,self.refresh,self.choosebtn,self.mode,self.depth):b.setEnabled(False)
        self.message.setText(f'准备测试   0 / {self.total}')
        STOP.clear()
        threading.Thread(target=run,args=(list(keys),self.rows,self.mode.currentText(),[10,30,300][self.depth.currentIndex()]),daemon=True).start()
    def stop(self):
        if self.busy:
            STOP.set();self.stopbtn.setEnabled(False);self.message.setText('正在停止，等待当前请求结束…')
        else:self.search.clear()
    def tick(self):
        while not Q.empty():
            kind,k,data=Q.get()
            if kind=='phase':
                self.phase='AI';self.done=0;self.deep=False
                self.progress.setRange(0,self.total);self.progress.setValue(0)
                self.message.setText('UDP 已完成，开始测试 AI 网站')
                continue
            if kind=='batch':
                batch,n=data
                self.progress.setValue((batch-1)*300+n)
                if not STOP.is_set():
                    self.message.setText(f'深测第 {batch}/{self.batches} 批   {len(k)} 个节点同步   {n}/300 × 2   本批约剩 {302-n} 秒')
                for key in k:
                    self.states[key]=f'深测 {n}/300 ×2'
                    if key in self.keys:self.paintrow(self.keys.index(key),key)
                continue
            if kind=='end':
                self.busy=False;self.stopbtn.hide()
                if not STOP.is_set():self.progress.setValue(self.progress.maximum())
                for b in (self.listbtn,self.startbtn,self.refresh,self.choosebtn,self.mode):b.setEnabled(True)
                self.depth.setEnabled(self.mode.currentIndex()!=2)
                self.states={k:v for k,v in self.states.items() if v!='测试中' and not v.endswith('×2')}
                self.render();self.message.setText(('已停止' if STOP.is_set() else '已完成')+f'   {self.done} / {self.total}   ·   失败项 {self.failed}')
                if self.closing:self.close()
                return
            if kind=='result':
                self.hist.setdefault(k,{}).update(data);write(HIST,self.hist);self.states[k]=data.get('udp','旧版游戏分' if 'game' in self.hist[k] and not self.hist[k].get('rule') else '已测 AI')
            else:self.states[k]=data
            if data!='测试中':
                self.done+=1;self.failed+=int(kind!='result')
                if not self.deep:self.progress.setValue(self.done)
                if not STOP.is_set():self.message.setText(f'{self.phase} 已处理 {self.done} / {self.total}   ·   {self.name(k)[:42]}')
                self.summary()
            if k in self.keys:self.paintrow(self.keys.index(k),k)
    def closeEvent(self,event):
        if self.busy:self.closing=True;self.stop();event.ignore()
        else:self.save();event.accept()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'keys'):
            self.table.setColumnWidth(2,max(222,self.width()-970))
            self.summary()
if __name__=='__main__':
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('NodeScore.Desktop.2')
    app=QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    check='--check' in sys.argv

    app.setWindowIcon(QIcon(str(BASE/'NodeScore.ico')))
    if not check:
        lock=QLockFile(str(DATA/'app.lock'))
        if not lock.tryLock(0):
            u=ctypes.windll.user32;u.FindWindowW.restype=ctypes.c_void_p;hw=u.FindWindowW(None,'节点评分 - NodeScore')
            if hw:
                handle=ctypes.c_void_p(hw)
                if u.IsIconic(handle):u.ShowWindow(handle,9)
                u.SetForegroundWindow(handle)
            sys.exit()
    w=Window()
    if check:w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    if not check and V is None:QTimer.singleShot(100,w.choose)
    if check:
        app.processEvents();print(len(w.keys),len(w.hist));assert len(w.keys)==len(w.rows)
        w.toggleall();assert len(w.mark)==len(w.rows);w.clear();w.filter(2);print(len(w.keys))
        w.search.setText('ZZZZZZZ');assert not w.keys
        w.search.clear();w.table.selectRow(0);print(len(w.selected()))
    else:sys.exit(app.exec())
