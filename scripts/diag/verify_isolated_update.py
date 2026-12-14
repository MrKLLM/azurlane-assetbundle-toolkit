"""Optional live Chrome -> panel -> UnityPy -> ZIP check with 3 cached pairs.

No emulator. All writes are confined to temporary synthetic repositories.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
from unittest.mock import patch
from zipfile import ZipFile

import UnityPy
import websocket

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths
import pipeline_panel as panel
from diag.manifest_delta import SHARDS


class Handler(panel.H):
    def do_GET(self):
        if self.path == '/':
            return super().do_GET()
        return self._send(404, {'error': 'isolated test'})

    def do_POST(self):
        if self.path == '/api/isolated-package':
            return super().do_POST()
        return self._send(404, {'error': 'isolated test'})


def fixture(root):
    real = Path(paths.ROOT)
    source = root / '.diag/update-inbox'
    book = root / 'ledger/pruned.json'
    book.parent.mkdir(parents=True)
    book.write_text('{"schema":1,"pruned":{}}')
    names = ['clutter/readme', 'paintingface/yilishabai_2', 'props/fengfanv4_day5']
    before = {n: (real / 'files/AssetBundles' / n).read_bytes() for n in names[:2]}
    after = {n: (real / '.diag/sample_diff2' / ('dev_' + n.replace('/', '_'))).read_bytes()
             for n in names}
    # A deliberate content change in a COPY, one multi-texture reorder, one genuinely
    # absent path (absent in both simulated history and the simulated local tree).
    UnityPy.config.FALLBACK_UNITY_VERSION = '2022.3.62f3'
    env = UnityPy.load(before[names[0]])
    item = next(o for o in env.objects if o.type.name == 'TextAsset').read()
    item.m_Script = 'synthetic previous text'
    item.save()
    before[names[0]] = env.file.save()
    for folder, records in ((root / 'files', before), (source, after)):
        for name, data in records.items():
            p = folder / 'AssetBundles' / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        for shard in SHARDS | ({'hashes-cipher.csv'} if folder != source else set()):
            (folder / shard).write_text(''.join(
                f'{n},{len(b)},{hashlib.md5(b).hexdigest()}\n' for n, b in records.items()))
    return source, before, after


def check_browser(url, tmp, before, after):
    def verify(call, wait, downloads):
        result = call('Runtime.evaluate', awaitPromise=True, returnByValue=True, userGesture=True,
                      expression="""(async()=>{
            const get=id=>document.getElementById(id);
            get('bPreview').click();
            const btn=get('packageBuild');btn.closest('details').open=true;
            if(get('packageNew').checked)get('packageNew').click();
            await new Promise(resolve=>{
              const obs=new MutationObserver(()=>{if(!btn.disabled){obs.disconnect();resolve();}});
              obs.observe(btn,{attributes:true,attributeFilter:['disabled']});btn.click();
            });
            return get('previewStatus').textContent;
        })()""")
        assert '已请求下载' in result['result'].get('value', ''), result
        event = wait(lambda m: m.get('method') == 'Browser.downloadProgress'
                     and m['params']['state'] in ('completed', 'canceled'))
        assert event['params']['state'] == 'completed'
        archive, = downloads.glob('*.zip')
        with ZipFile(archive) as z:
            assert z.testzip() is None
            report = json.loads(z.read('report.json'))
            assert report['exported'] == 2 and report['executable'] is False
            change, same, added = report['items']
            assert z.read(change['folder'] + '/previous.bundle') == before[change['path']]
            assert z.read(change['folder'] + '/new.bundle') == after[change['path']]
            assert 'folder' not in same and '一致' in same['status']
            assert z.read(added['assets'][0]['file']).startswith(b'\x89PNG')
            assert z.read(change['assets'][0]['file']) != b'synthetic previous text'
            assert added['assets'][0]['file'].encode() in z.read('index.html')
            print('PASS', result['result']['value'], [r['status'] for r in report['items']])
    run_browser(url, tmp, verify)


def run_browser(url, tmp, verify):
    downloads = tmp / 'download'
    downloads.mkdir()
    proc = subprocess.Popen([paths.CHROME, '--headless', '--disable-gpu', '--no-first-run',
                             '--disable-background-networking', '--user-data-dir=' + str(tmp / 'chrome'),
                             '--remote-debugging-port=0', 'about:blank'], stderr=subprocess.PIPE)
    try:
        for line in proc.stderr:
            if b'DevTools listening on' in line:
                break
        port = re.search(rb'127.0.0.1:([0-9]+)', line)[1].decode()
        with urllib.request.urlopen('http://127.0.0.1:' + port + '/json/list', timeout=8) as resp:
            tab = next(t for t in json.load(resp) if t['type'] == 'page')
        ws = websocket.create_connection(tab['webSocketDebuggerUrl'], suppress_origin=True, timeout=30)
        seq = 0
        events = []

        def wait(event):
            while True:
                for i, msg in enumerate(events):
                    if event(msg):
                        return events.pop(i)
                events.append(json.loads(ws.recv()))

        def call(method, **params):
            nonlocal seq
            seq += 1
            ws.send(json.dumps(dict(id=seq, method=method, params=params)))
            reply = wait(lambda msg: msg.get('id') == seq)
            assert 'error' not in reply, reply
            return reply['result']

        call('Page.enable')
        call('Browser.setDownloadBehavior', behavior='allow', downloadPath=str(downloads), eventsEnabled=True)
        call('Page.navigate', url=url)
        wait(lambda m: m.get('method') == 'Page.loadEventFired')
        verify(call, wait, downloads)
        ws.send(json.dumps(dict(id=99, method='Browser.close')))
        ws.close()
        proc.wait(timeout=8)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        root = tmp / 'project'
        source, before, after = fixture(root)
        with patch.object(panel, 'ROOT', str(root)), patch.dict(os.environ, AL_UPDATE_SOURCE=str(source)), \
                panel.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                check_browser('http://127.0.0.1:%s/' % server.server_port, tmp, before, after)
                for n, data in before.items():
                    assert (root / 'files/AssetBundles' / n).read_bytes() == data
            finally:
                server.shutdown()
                thread.join()


if __name__ == '__main__':
    main()
