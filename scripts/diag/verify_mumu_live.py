"""Live ADB, real UI, temporary target only. Never uses a production panel.
Explicit --device required. Checks at most three selected assets.
"""
import argparse
from pathlib import Path
import shutil
import tempfile
import threading
from unittest.mock import patch

from verify_isolated_update import panel, paths, run_browser
import mumu_live
import mumu_publish


class Handler(panel.H):
    def do_GET(self):
        if self.path == '/' or self.path.startswith('/live-gallery/'):
            return super().do_GET()
        return self._send(404, {'error': 'isolated'})

    def do_POST(self):
        if self.path == '/api/live-update':
            return super().do_POST()
        return self._send(404, {'error': 'isolated'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='MuMu loopback address')
    serial = parser.parse_args().device
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        tmp = Path(folder)
        root = tmp / 'project'
        ab = root / 'files/AssetBundles'
        ab.mkdir(parents=True)
        (ab / 'marker').write_bytes(b'unchanged')
        (root / 'ledger').mkdir()
        real = Path(paths.ROOT)
        for p in (real / 'files').glob('hashes*.csv'):
            shutil.copyfile(p, root / 'files' / p.name)
        shutil.copyfile(real / 'ledger/pruned.json', root / 'ledger/pruned.json')
        manager = mumu_live.LiveUpdate(root)

        def verify(call, wait, downloads):
            def js(code):
                result = call('Runtime.evaluate', awaitPromise=True, returnByValue=True,
                              userGesture=True, expression='(async()=>{'+code+'})()')
                assert 'exceptionDetails' not in result, result
                return result['result'].get('value')

            import json
            first = js('const serial='+json.dumps(serial)+';'+r"""
              const get=id=>document.getElementById('live'+id);
              document.getElementById('bLive').click();
              get('Serial').value=serial;
              await get('Check').onclick();
              get('Query').value='activitybanner/';
              get('Query').dispatchEvent(new Event('input'));
              const boxes=[...get('List').querySelectorAll('input')];
              if(!boxes.length)throw Error(get('Status').textContent);
              get('None').click();
              const picks=boxes.filter(x=>x.closest('label').querySelector('code').textContent.startsWith('activitybanner/')).slice(0,3);
              if(!picks.length)throw Error('no sample candidates');
              picks.forEach(x=>x.click());await get('Stage').onclick();
              if(get('Review').hidden)throw Error(get('Status').textContent);
              const thumb=get('List').querySelector('img');
              if(!thumb)throw Error('missing thumbnail');
              await thumb.decode();if(!thumb.naturalWidth)throw Error('empty preview');
              return get('List').innerText;
            """)
            assert manager.root == root.resolve() and manager.review is not None
            assert 1 <= len(manager.review['items']) <= 3 and mumu_publish.latest(root) is None
            result = js(r"""
              const get=id=>document.getElementById('live'+id);
              get('Code').value=get('Instruction').textContent.match(/[0-9a-f]{8}/)[0];
              get('Code').dispatchEvent(new Event('input'));
              const waitHistory = new Promise(resolve=>{
                const obs=new MutationObserver(()=>{if(!get('History').hidden){obs.disconnect();resolve();}});
                obs.observe(get('History'),{attributes:true});
              });
              get('Apply').click();
              await Promise.race([waitHistory,new Promise((_,reject)=>setTimeout(()=>reject(Error(get('Status').textContent)),12000))]);
              const report=await (await fetch(get('Report').href)).json();
              const page=await (await fetch(get('Gallery').href)).text();
              const image=report.items[0].assets[0].file;
              if(!page.includes(image))throw Error('image not in gallery');
              const r=await fetch(new URL(image,get('Gallery').href));
              const data=new Uint8Array(await r.arrayBuffer());
              if(!r.ok||data[0]!==137||data[1]!==80)throw Error('PNG not displayed');
              return [get('DoneTitle').textContent,report.items.length,data.length];
            """)
            pid = mumu_publish.committed(root)
            assert pid and len(list((ab / 'activitybanner').iterdir())) == result[1]
            status = js(r"""
              const get=id=>document.getElementById('live'+id);
              const undo=get('Undo').onclick();
              get('Challenge').value=get('Reason').textContent.match(/[0-9a-f]{8}/)[0];
              get('Challenge').dispatchEvent(new Event('input'));
              get('Yes').click();await undo;
              return get('DoneTitle').textContent;
            """)
            assert mumu_publish.latest(root) is None, status
            assert [p for p in ab.rglob('*') if p.is_file()] == [ab / 'marker']
            assert (ab / 'marker').read_bytes() == b'unchanged'
            print('PASS', first, result, status)

        with patch.object(panel, 'ROOT', str(root)), patch.object(panel, '_live_update', manager), \
                panel.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                run_browser('http://127.0.0.1:%s/' % server.server_port, tmp, verify)
            finally:
                server.shutdown()
                thread.join()
                manager.clear()


if __name__ == '__main__':
    main()
