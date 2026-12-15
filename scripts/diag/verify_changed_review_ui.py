"""Offline Chrome checks for category-scoped changed-package review UI. No device, no writes."""
import argparse
import base64
import json
from pathlib import Path
import sys
import tempfile
import threading

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from verify_isolated_update import panel, paths, run_browser
from verify_live_ui import Handler as BaseHandler
from diag import manifest_delta as delta
from mumu_catalog import describe_rows
from mumu_live import _select
import mumu_publish


def changed_scan(prefix="orbit/", scope="different"):
    root = Path(paths.ROOT)
    device = delta._parse(delta._shards(root / ".diag/manifest-device", delta.SHARDS))
    history = delta._parse(delta._shards(root / "files", delta.SHARDS | {"hashes-cipher.csv"}))
    archived = delta.ledger(root / "ledger/pruned.json")
    local = delta.local_index(root / "files/AssetBundles")
    installed = {p.removeprefix("AssetBundles/"): v for p, v in mumu_publish.published_hashes(root).items()}
    rows, counts = _select(device, archived, history, local, prefix, True, installed, scope=scope)
    describe_rows(root, rows)
    return dict(scan_id="offline-changed", serial="127.0.0.1:16384", total=len(device), counts=counts,
                rows=rows, max_files=500, max_bytes=512 << 20, scope=scope, changed=True)


class ChangedHandler(BaseHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.bodies.append(body)
        if self.path == "/api/live-update" and body["action"] == "check":
            return self._send(200, self.server.scan)
        if body["action"] == "status":
            return self._send(200, {"busy": False, "latest": self.server.latest,
                                    "committed": self.server.latest, "batches": self.server.batches})
        if body["action"] == "stage":
            rows = self.server.scan["rows"]
            picked = [rows[i] for i in body["selected"]]
            assert len(picked) >= 2 and body.get("skip_pixels") is True, body
            a, b = picked[0], picked[1]
            return self._send(200, dict(
                paths=["AssetBundles/" + a["path"]], changed=True, gallery_count=2,
                plan_id="a" * 64, token="b" * 64,
                skipped=[[b["path"], "仅纹理像素微差（按选项跳过）"]],
                outcomes={a["path"]: "structure-changed", b["path"]: "texture-pixels-only"},
                details=[dict(path=a["path"], textures=1, texts=2, audio=0, other=["Mesh"])],
                thumbs={}))
        return self._send(400, {"error": "test rejected write"})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--screens", action="store_true")
    args = ap.parse_args()
    scan = changed_scan()
    assert len(scan["rows"]) >= 2
    root = Path(paths.ROOT)
    batches = mumu_publish.batches(root)
    assert len(batches) >= 1, "需要至少一个真实批次来验证批次列表"
    dest = root / ".diag/changed-ui"
    if args.screens:
        dest.mkdir(parents=True, exist_ok=True)

    def verify(call, wait, downloads):
        def js(code):
            reply = call("Runtime.evaluate", awaitPromise=True, userGesture=True, returnByValue=True,
                         expression="(async()=>{const g=id=>document.getElementById(\"live\"+id);" + code + "})()")
            assert "exceptionDetails" not in reply, reply
            return reply["result"].get("value")

        def shot(name):
            js("await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));"
               "await Promise.all(g(\"Box\").getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})))")
            if args.screens:
                payload = call("Page.captureScreenshot", format="png")["data"]
                (dest / (name + ".png")).write_bytes(base64.b64decode(payload))
            dims = js("return [\"Box\",\"Choose\",\"Bottom\",\"Review\",\"Summary\",\"Work\"].map(k=>[k,g(k).clientWidth,g(k).scrollWidth,g(k).clientHeight])")
            print(name, dims)
            assert all(w + 2 >= sw for k, w, sw, h in dims if w), dims

        call("Emulation.setDeviceMetricsOverride", width=1440, height=850, deviceScaleFactor=1, mobile=False)
        js("document.getElementById(\"bLive\").click()")
        js("await new Promise(r=>setTimeout(r,350))")
        # 批次历史入口：真实已提交批次列表、切换链接、全部批次页。
        assert js("return g(\"History\").hidden===false && g(\"Batch\").hidden===false && g(\"Batch\").options.length>=" + str(len(batches)))
        assert js("return g(\"Gallery\").getAttribute(\"href\").includes(\"" + batches[0]["id"] + "\")")
        assert js("return g(\"BatchesLink\").hidden===false && g(\"BatchesLink\").getAttribute(\"href\")===\"/live-gallery/\"")
        if len(batches) > 1:
            js("const s=g(\"Batch\");s.value=s.options[1].value;s.dispatchEvent(new Event(\"change\"));")
            assert js("return g(\"Gallery\").getAttribute(\"href\").includes(\"" + batches[1]["id"] + "\") && g(\"Last\").textContent.includes(\"历史批次\")")
        # 切到复核已有包：范围、候选元数据与请求字段。
        js("document.querySelector(\"#liveMode [data-mode=changed]\").click()")
        assert js("return !g(\"Scope\").hidden && !g(\"DeltaWrap\").hidden && !g(\"SkipWrap\").hidden && g(\"SkipPixels\").checked")
        js("g(\"Prefix\").value=\"orbit/\";g(\"Check\").click()")
        js("await new Promise(r=>setTimeout(r,500))")
        assert js("return g(\"Box\").dataset.view===\"pick\" && g(\"List\").querySelectorAll(\"article\").length>0")
        check_bodies = [b for b in srv.bodies if b.get("action") == "check"]
        assert check_bodies[-1].get("changed") is True and check_bodies[-1].get("scope") == "different" and check_bodies[-1].get("prefix") == "orbit/"
        assert js("return g(\"Counts\").textContent.includes(\"候选\") && g(\"Source\").textContent.includes(\"复核 orbit/\")")
        js("g(\"List\").querySelector(\"button\").click()")
        assert js("return g(\"List\").innerText.includes(\"本地\") && g(\"List\").innerText.includes(\"Δ\")")
        shot("changed-list")
        # 切到差值范围，重新检查；再暂存 2 个，检查分类标签与批次码闸门。
        js('g("Again").click();await new Promise(r=>setTimeout(r,150));g("Delta").value="delta64";g("Check").click()')
        js("await new Promise(r=>setTimeout(r,500))")
        check_bodies = [b for b in srv.bodies if b.get("action") == "check"]
        assert check_bodies[-1].get("scope") == "delta64"
        assert js("const a=g(\"List\").querySelectorAll(\"input\");a[0].click();a[1].click();return +g(\"Selected\").textContent")==2
        js("g(\"Stage\").click()")
        js("await new Promise(r=>setTimeout(r,700))")
        assert js("return g(\"Box\").dataset.view===\"review\"")
        stage_bodies = [b for b in srv.bodies if b.get("action") == "stage"]
        assert stage_bodies[-1].get("skip_pixels") is True
        assert js("return g(\"Counts\").textContent.includes(\"结构/内容 1\") && g(\"Counts\").textContent.includes(\"仅像素微差 1\")")
        assert js("return g(\"List\").innerText.includes(\"结构变化\") && g(\"List\").innerText.includes(\"跳过 · 仅纹理像素微差\")")
        assert js("return g(\"Apply\").disabled")
        shot("changed-review")
        print("PASS", len(scan["rows"]), len(batches))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
            panel.ThreadingHTTPServer(("127.0.0.1", 0), ChangedHandler) as srv:
        srv.scan = scan
        srv.latest = batches[0]["id"]
        srv.batches = batches
        srv.bodies = []
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            run_browser("http://127.0.0.1:%s/" % srv.server_port, Path(tmp), verify)
        finally:
            srv.shutdown()
            thread.join()


if __name__ == "__main__":
    main()