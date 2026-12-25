"""Offline Chrome checks for the live picker. No production stage, ADB or writes."""
import argparse
import base64
import json
from pathlib import Path
import tempfile
import threading
from verify_isolated_update import panel, paths, run_browser
from diag import manifest_delta as delta
from mumu_catalog import describe_rows
from mumu_live import _select


def manifest():
    root = Path(paths.ROOT)
    device = delta._parse(delta._shards(root / '.diag/manifest-device', delta.SHARDS))
    history = delta._parse(delta._shards(root / 'files', delta.SHARDS | {'hashes-cipher.csv'}))
    archived = delta.ledger(root / 'ledger/pruned.json')
    missing = set(json.loads((root / '.diag/manifest-delta.json').read_text(encoding='utf8'))['missing'])
    rows, counts = _select(device, archived, history, device.keys()-missing, '', False, {})
    describe_rows(root, rows)
    return dict(scan_id='offline', serial='127.0.0.1:16384', total=len(device), counts=counts,
                rows=rows, max_files=500, max_bytes=512 << 20)


class Handler(panel.H):
    def do_GET(self):
        if self.path == '/':
            return super().do_GET()
        return self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/api/live-update' and body['action'] == 'check':
            return self._send(200, self.server.scan)
        if body['action'] == 'status':
            if self.server.staging.is_set() and not self.server.resume.is_set():
                return self._send(200, dict(busy=True, meter=dict(phase='下载解包', done=2, total=4,
                                  unit='包', bytes=1048576, total_bytes=4194304, path='cue/sample.b')))
            return self._send(200, {'busy': False, 'latest': None})
        if body['action'] == 'stage':
            rows = self.server.scan['rows']
            selected = [rows[i]['path'] for i in body['selected']]
            self.server.received = selected
            self.server.staging.set()
            self.server.resume.wait(15)
            return self._send(200, dict(paths=['AssetBundles/'+n for n in selected], changed=False,
                                        plan_id='abcdef123456', skipped=[], gallery_count=len(selected),
                                        details=[dict(path=n, textures=0, audio=1, texts=0, other=[]) for n in selected]))
        return self._send(400, {'error':'test rejected write'})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--screens', action='store_true')
    args = ap.parse_args()
    scan = manifest()
    assert len(scan['rows']) > 60
    audio = [r['path'] for r in scan['rows'] if r['group']=='audio']
    assert audio
    dest = Path(paths.ROOT) / '.diag/live-ui'
    if args.screens:
        dest.mkdir(parents=True, exist_ok=True)

    def verify(call, wait, downloads):
        def js(code):
            reply = call('Runtime.evaluate', awaitPromise=True, userGesture=True, returnByValue=True,
                         expression='(async()=>{const g=id=>document.getElementById("live"+id);'+code+'})()')
            assert 'exceptionDetails' not in reply, reply
            return reply['result'].get('value')

        def shot(name):
            js('await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));'
               'await Promise.all(g("Box").getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})))')
            if args.screens:
                payload = call('Page.captureScreenshot', format='png')['data']
                (dest / (name+'.png')).write_bytes(base64.b64decode(payload))
            dims = js('return ["Box","Choose","Bottom","Review","Summary","Work"].map(k=>[k,g(k).clientWidth,g(k).scrollWidth,g(k).clientHeight])')
            print(name, dims)
            assert all(w+2>=sw for k,w,sw,h in dims if w), dims
            assert js('''return [...g('Groups').querySelectorAll('button')].every(b=>b.scrollWidth<=b.clientWidth+2) &&
              document.querySelector('.lv-columns').getBoundingClientRect().height<60'''), name

        def viewport(width, height):
            call('Emulation.setDeviceMetricsOverride',width=width,height=height,deviceScaleFactor=1,mobile=False)

        viewport(1440,850)
        js('document.getElementById("bLive").click()')
        shot('start')
        js('await g("Check").onclick(); if(g("Work").hidden)throw Error(g("Status").textContent)')
        shot('list')
        assert js('return g("List").getBoundingClientRect().height') >= 400
        assert js('return g("List").querySelectorAll("article").length') == 60
        js('g("None").click()')
        assert js('''g('Size').value='big';g('Size').dispatchEvent(new Event('change'));
            return g('List').querySelectorAll('article').length;''') == min(60,sum(r['size'] >= 10485760 for r in scan['rows']))
        js('g("Reset").click()')
        assert js('''const a=g('List').querySelectorAll('input');a[0].click();
            a[3].dispatchEvent(new MouseEvent('click',{shiftKey:true,bubbles:true}));
            return +g('Selected').textContent''')==4
        assert js('g("All").click();return +g("Selected").textContent') == len(scan['rows'])
        assert js('g("Next").click();return g("List").querySelector("input").checked')
        assert js('g("None").click();g("Query").value="立绘 -动态";g("Query").dispatchEvent(new Event("input"));return g("List").querySelectorAll("article").length')
        js('g("Reset").click();g("Groups").querySelector("[data-group=art]").click();g("Groups").querySelector("[data-category=art]").click();g("Theme").click();g("List").querySelector("button").click()')
        assert js('return +g("Selected").textContent')==sum(r['group']=='art' for r in scan['rows'])
        shot('art')
        js('g("Groups").querySelector("[data-group=audio]").click()')
        assert js('return g("Outside").textContent.includes("筛选外")')
        assert js('''const pending=g('Stage').onclick();if(g('Prompt').hidden)throw Error('hidden selection not protected');
            g('No').click();await pending;return g('Box').dataset.view==='pick';''')
        assert not server.staging.is_set()
        assert js('''g('Query').value='cv-970115 -gift';g('Query').dispatchEvent(new Event('input'));
            const a=g('List').querySelectorAll('article');return a.length>0 && !g('List').innerText.includes('gift');''')
        js('g("Query").value="";g("Query").dispatchEvent(new Event("input"));')
        assert js('g("Only").click();g("Sort").value="large";g("Sort").dispatchEvent(new Event("change"));return +g("Selected").textContent')==len(audio)
        js('g("Invert").click();if(!g("Stage").disabled) throw Error("empty stage");g("Tick").click();g("Basket").click()')
        viewport(390,844)
        shot('phone')
        viewport(1024,700)
        shot('compact')
        js('''window.staged=g("Stage").onclick();await new Promise(resolve=>{
            const ob=new MutationObserver(()=>{if(g('Track').getAttribute('aria-valuenow')==='50'){
                ob.disconnect();resolve();}});ob.observe(g('Track'),{attributes:true});});''')
        assert js('return g("Percent").textContent==="50%" && g("Path").innerText.includes("cue/sample.b")')
        shot('progress')
        server.resume.set()
        js('await window.staged;g("List").querySelector("button").click()')
        assert sorted(server.received)==sorted(audio)
        assert js('return g("List").innerText.includes("实测") && g("Apply").disabled')
        shot('review')
        viewport(390,844)
        shot('review-phone')
        viewport(320,665)
        shot('narrow')
        print('PASS', len(scan['rows']), len(audio))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
            panel.ThreadingHTTPServer(('127.0.0.1',0), Handler) as server:
        server.scan = scan
        server.staging = threading.Event()
        server.resume = threading.Event()
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            run_browser('http://127.0.0.1:%s/' % server.server_port, Path(tmp), verify)
        finally:
            server.resume.set()
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
