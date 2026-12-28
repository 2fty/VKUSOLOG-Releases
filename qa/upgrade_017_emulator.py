#!/usr/bin/env python3
"""Exercise the actual signed 0.1.6 → 0.1.7 update on a NEW, disposable Android emulator.

Usage: python qa/upgrade_017_emulator.py old-signed.apk new-signed.apk --tools "$ANDROID_HOME/build-tools/35.0.0"
Refuses real devices or an existing install. Uses only public Android UI + normal adb install,
no root, no account, no production requests. Never uninstalls or clears an app.
"""
import argparse, hashlib, json, os, re, subprocess, tempfile, time, uuid
from pathlib import Path
from xml.etree import ElementTree as ET

PKG = "app.vkusolog.android"
SIGNER = "a944c205de58dd69fed9b0fd9519e011fff6049c9e5a165719451451d9087bd5"
BASE_SHA = "484169f9914fcbcb04434c0fd104e3c312251fa722726e2700ad7a765e81376e"
TITLE = "VK017 Cacao Bar"
COMMENT = "Saved by 0.1.6"
STORE = "DemoShop017"
NAME = "vkusolog-qa017.json"

def run(*args, timeout=100):
    return subprocess.check_output(list(map(str, args)), text=True, stderr=subprocess.STDOUT, timeout=timeout)

def expect(x, message):
    if not x:
        raise RuntimeError(message)

def inspect(before, after, tools):
    expect(hashlib.sha256(before.read_bytes()).hexdigest() == BASE_SHA, "Expected the original public 0.1.6 APK")
    for apk, version, code in [(before,"0.1.6",7),(after,"0.1.7",8)]:
        line = run(tools/"aapt", "dump", "badging", apk).splitlines()[0]
        expect(all(x in line for x in [f"name='{PKG}'",f"versionCode='{code}'",f"versionName='{version}'"]),line)
        cert = run(tools/"apksigner", "verify", "--verbose", "--print-certs", apk)
        expect(re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([0-9a-f]{64})$",cert,re.M) == [SIGNER], "Wrong signing key")
        expect("Verified using v2 scheme (APK Signature Scheme v2): true" in cert, "Missing v2 signature")
        run(tools/"zipalign", "-c", "-P", "16", "4", apk)
    print("PASS package, stable signer, alignment and versionCode 7 → 8", flush=True)

def fixture():
    group, category, brand, product, review, purchase = [str(uuid.uuid4()) for _ in range(6)]
    user = "local:" + str(uuid.uuid4())
    return dict(format="vkusolog-journal", schema=2, accountId=user, groupId=group,
                categories=[dict(id=category,name="QA Snacks")], brands=[dict(id=brand,name="DemoBrand")],
                products=[dict(id=product,categoryId=category,brandId=brand,title=TITLE,packSize=23.0,packUnit="г")],
                purchases=[dict(id=purchase,productId=product,userId=user,priceKopecks=4321,quantity=1.0,shop=STORE,purchasedAt=int(time.time()*1000)-86_400_000)],
                reviews=[dict(id=review,productId=product,userId=user,stars=5,comment=COMMENT,buyAgain=True)], favorites=[product])

class View:
    def __init__(self):
        attached=[s.split()[0] for s in run("adb","devices").splitlines()[1:] if s.strip().endswith("device")]
        expect(len(attached)==1 and attached[0].startswith("emulator-"),"Use a fresh disposable emulator only")
        self.serial=attached[0]
        expect(self.sh("getprop","ro.kernel.qemu").strip()=="1","Not a disposable emulator")
        expect(PKG not in self.sh("pm","list","packages",PKG),"App already exists; refusing to modify it")
        self.w,self.h=map(int,re.findall(r"(\d+)x(\d+)",self.sh("wm","size"))[-1])
    def adb(self,*args,**kwargs): return run("adb","-s",self.serial,*args,**kwargs)
    def sh(self,*args,**kwargs): return self.adb("shell",*args,**kwargs)
    def nodes(self):
        for i in range(3):
            try:
                self.sh("rm","-f","/sdcard/qa017-window.xml")
                self.sh("uiautomator","dump","/sdcard/qa017-window.xml",timeout=20)
                src=self.sh("cat","/sdcard/qa017-window.xml")
                return list(ET.fromstring(src.strip()).iter("node"))
            except (subprocess.SubprocessError, ET.ParseError):
                if i==2: raise
                time.sleep(.6)
    @staticmethod
    def match(nodes, value, exact):
        def fields(n): return [n.get("text",""),n.get("content-desc","")]
        def ok(n):
            return any((value==s if exact else value in s) for s in fields(n)) and bool(re.match(r"\[\d+,\d+\]\[\d+,\d+\]",n.get("bounds","")))
        return next((n for n in nodes if ok(n)),None)
    def swipe(self,down_page=True):
        high,low=self.h*30//100,self.h*76//100
        self.sh("input","swipe",self.w//2,low if down_page else high,self.w//2,high if down_page else low,390)
        time.sleep(.25)
    def target(self,value,exact=False,scroll=False,click=False,sec=32):
        until=time.monotonic()+sec; nodes=[]; prior=None; forward=True
        while time.monotonic()<until:
            nodes=self.nodes()
            n=self.match(nodes,value,exact)
            if n is not None:
                if click:
                    x,y,X,Y=map(int,re.findall(r"\d+",n.attrib["bounds"]))
                    self.sh("input","tap",(x+X)//2,(y+Y)//2);time.sleep(.45)
                return n
            if scroll:
                # The previous assertion may have advanced the page past this target. Reverse
                # at a settled boundary rather than swiping down forever (including inside sheets).
                visible=tuple((n.get("text"),n.get("content-desc"),n.get("bounds"))
                              for n in nodes if n.get("text") or n.get("content-desc"))
                if visible==prior: forward=not forward
                self.swipe(forward)
                prior=visible
            time.sleep(.4)
        shown=[(n.get("text") or n.get("content-desc"))[:72] for n in nodes if n.get("text") or n.get("content-desc")]
        raise RuntimeError(f"Could not find {value!r} in the test UI. Last visible labels: {shown[:60]}")
    def tap(self,value,**kwargs): return self.target(value,click=True,**kwargs)
    def launch(self):
        component = f"{PKG}/app.vkusolog.MainActivity"
        home = self.sh("cmd","package","resolve-activity","--brief","--user","0","-a","android.intent.action.MAIN","-c","android.intent.category.HOME").strip().splitlines()[-1].split("/")[0]
        known_launcher = home in {"com.android.launcher3", "com.google.android.apps.nexuslauncher"}
        if known_launcher:
            self.sh("am","force-stop","--user","0",home)
        last = ""
        for attempt in range(2):
            started = self.sh("am","start","-W","-n",component,timeout=100)
            print(started,flush=True)
            expect(re.search(r"^Status:\s*ok\s*$",started,re.M),f"Activity start failed: {started}")
            deadline = time.monotonic()+80
            retry_launcher = False
            while time.monotonic()<deadline:
                windows = self.sh("dumpsys","window")
                focus = next((x.strip() for x in windows.splitlines() if "mCurrentFocus=" in x), "")
                activities = self.sh("dumpsys","activity","activities")
                resumed = [x.strip() for x in activities.splitlines() if "ResumedActivity" in x]
                last = f"{focus} ; {resumed}"
                if "Not Responding" in focus and PKG in focus:
                    raise RuntimeError(f"Vkusolog ANR: {last}")
                if any(component in x for x in resumed):
                    # Some Android builds omit mCurrentFocus. Require actual target UI nodes instead.
                    try:
                        ui = self.nodes()
                        if any(n.get("package")==PKG for n in ui):
                            return
                    except (subprocess.SubprocessError, ET.ParseError):
                        pass
                if attempt==0 and known_launcher and "Not Responding" in focus and home in focus:
                    self.sh("am","force-stop","--user","0",home)
                    retry_launcher=True
                    break
                time.sleep(1.5)
            if not retry_launcher: break
        raise RuntimeError(f"Vkusolog did not acquire foreground after start; {last}")
    def select_file(self):
        nodes=self.nodes()
        if self.match(nodes,NAME,True) is None:
            actions=["Show roots","Open navigation drawer","Открыть панель навигации","Показать корневые папки"]
            menu=next((k for k in actions if self.match(nodes,k,True) is not None), None)
            if menu: self.tap(menu,exact=True)
            else:
                # Toolbar description varies by DocumentsUI release; open its roots drawer
                # via a real touch on the leading toolbar button if no known label matches.
                self.sh("input","tap",int(self.w*.07),int(self.h*.06));time.sleep(.4)
            nodes=self.nodes()
            # Prefer the actual external storage /Download directory (Downloads provider can
            # omit files copied by adb); on a fresh API 35 image its title is the device model.
            model=self.sh("getprop","ro.product.model").strip()
            internal=next((v for v in (model,"Internal storage","Internal shared storage","Внутренняя память")
                           if v and self.match(nodes,v,True) is not None),None)
            downloads=next((v for v in ("Downloads","Загрузки") if self.match(nodes,v,True) is not None),None)
            if internal:
                self.tap(internal,exact=True)
                self.tap("Download",exact=True,scroll=True)
            elif downloads:
                self.tap(downloads,exact=True)
            else:
                labels=[(n.get("text") or n.get("content-desc") or "") for n in nodes]
                raise RuntimeError(f"No internal storage or Downloads in DocumentsUI: {[v for v in labels if v]}")
        self.tap(NAME,sec=30,scroll=True)
        # Some DocumentsUI variants require a separate confirmation button.
        nodes=self.nodes()
        for k in ("OPEN","Open","Открыть"):
            if self.match(nodes,k,True) is not None and self.match(nodes,"Восстановить копию?",True) is None:
                self.tap(k,exact=True);break
    def identity(self):
        s=self.sh("dumpsys","package",PKG)
        return (re.search(r"^\s*firstInstallTime=(.+)$",s,re.M).group(1).strip(),
                re.search(r"^\s*(?:userId|appId)=(\d+)\b",s,re.M).group(1))
    def detail(self):
        self.tap("Избранное",exact=True)
        self.tap(TITLE,scroll=True)
        self.target("Карточка товара",exact=True)
        self.target(TITLE,scroll=True)
    def old(self,old):
        self.adb("install",old)
        self.launch()
        self.tap("Попробовать без аккаунта",scroll=True,sec=65)
        self.tap("Профиль",exact=True,sec=35)
        self.tap("Восстановить из файла",scroll=True)
        self.select_file()
        self.tap("Восстановить",exact=True)
        self.target("Копия восстановлена",sec=30)
        self.tap("Готово",exact=True)
        self.detail()
        self.verify_review()
        print("PASS 0.1.6 guest journal fixture imported through DocumentsUI: product/favourite/review visible",flush=True)
    def verify_review(self):
        self.target(STORE,scroll=True)
        self.target("43,21",scroll=True)
        self.tap("Все · 1",exact=True,scroll=True)
        self.target("Отзывы и комментарии")
        self.target(COMMENT)
        self.target("Куплю снова")
        self.target("5/5")
        self.tap("Закрыть",exact=True)
    def compact_home(self):
        self.tap("Главная",exact=True)
        scanner=self.target("Сканировать штрихкод")
        search=self.target("Найти продукт или бренд")
        def bounds(node): return tuple(map(int,re.findall(r"\d+",node.attrib["bounds"])))
        sx,sy,sX,sY=bounds(scanner)
        x,y,X,Y=bounds(search)
        expect(max(sy,y)<min(sY,Y) and (sX<=x or X<=sx),
               f"Home search and scanner are not in the same compact row: {bounds(search)}, {bounds(scanner)}")
        self.target("Недавно покупали",scroll=True)
        self.target(TITLE,scroll=True)
        print("PASS Compact Home search/scanner same row and actual recent purchase",flush=True)
    def new(self,new):
        identity=self.identity()
        self.sh("am","force-stop",PKG)
        expect("Success" in self.adb("install","-r",new),"In-place APK install failed")
        expect(self.identity()==identity,"Install identity changed; not an update")
        # Also prove the compact Home at a normal narrow Pixel-class viewport (~393dp).
        self.sh("wm","density","440")
        self.launch()
        self.compact_home()
        self.detail() # Must work without signing in or restoring a second time.
        self.verify_review()
        self.tap("Изменить мою оценку",exact=True)
        self.target("Сохранить оценку",scroll=True)
        self.sh("input","keyevent","KEYCODE_BACK")
        expect("versionName=0.1.7" in self.sh("dumpsys","package",PKG),"Wrong installed version")
        print("PASS real in-place update preserving install identity and visible local profile, favourite product, shop, stars, comment and buy-again verdict; editor opens",flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("old",type=Path);parser.add_argument("new",type=Path)
    parser.add_argument("--tools",required=True,type=Path);opt=parser.parse_args()
    inspect(opt.old,opt.new,opt.tools)
    device=View()
    device.sh("svc","wifi","disable");device.sh("svc","data","disable")
    # Keep touch bounds deterministic across runner profiles; persist no changes beyond disposable emulator.
    device.sh("wm","size","1080x2340");device.sh("wm","density","380")
    device.w,device.h=1080,2340
    device.sh("input","keyevent","KEYCODE_WAKEUP");device.sh("wm","dismiss-keyguard")
    with tempfile.TemporaryDirectory() as work:
        source=Path(work)/NAME;source.write_text(json.dumps(fixture(),ensure_ascii=False),encoding="utf-8")
        device.adb("push",source,"/sdcard/Download/"+NAME)
        device.sh("am","broadcast","-a","android.intent.action.MEDIA_SCANNER_SCAN_FILE","-d","file:///sdcard/Download/"+NAME)
        device.old(opt.old);device.new(opt.new)
if __name__=="__main__": main()
