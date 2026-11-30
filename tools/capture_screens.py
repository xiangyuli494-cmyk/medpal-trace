"""演示页截图：headless Chrome + CDP，复用 tools/web_accept.py 的 Page。

前置：服务已在跑，且库里有 seed 数据（`python -m app.seed`），与服务用同一个 MEDPAL_DB。
截图是**真实运行**的产物，不改页面、不改数值；`09` 里的 `local_path` 是演示临时目录，
`report_uri:null` 表示未配置 OBS，`/v1/cloud` 的 ready=false 表示未配置云变量。

用法：
    python tools/capture_screens.py --base http://127.0.0.1:8127
    CHROME=/path/to/chrome python tools/capture_screens.py --out /tmp/screens
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import os
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "solution" / "figures" / "screens"


def _load_web_accept():
    spec = importlib.util.spec_from_file_location("web_accept", ROOT / "tools" / "web_accept.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="演示页截图（真实运行）")
    ap.add_argument("--base", default="http://127.0.0.1:8127")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--question", default="上腹隐痛伴反酸，下一步做什么检查？")
    args = ap.parse_args(argv)

    os.environ.setdefault(
        "CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    )
    args.out.mkdir(parents=True, exist_ok=True)
    wa = _load_web_accept()

    def shot(page, name: str) -> None:
        time.sleep(0.4)
        data = page.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        (args.out / name).write_bytes(base64.b64decode(data["data"]))
        print("saved", name)

    page = wa.Page(wa.CHROME)
    try:
        page.viewport(1440, 1000)
        page.goto(args.base + "/web/")
        page.wait("document.querySelectorAll('#out .ev-row').length > 0")
        shot(page, "01-home.png")

        page.js("document.querySelector('#out .ev-row .ev-btn').click()")
        page.wait("document.querySelector('#out .ev-row .anchor-text')")
        shot(page, "02-evidence-expanded.png")

        page.js("document.querySelector('#out .steps li').click()")
        page.wait("document.querySelectorAll('#out .ev-row.hot').length > 0")
        shot(page, "03-decision-chain.png")

        page.js("document.getElementById('ver').click()")
        page.wait("document.querySelector('#verList .ver-row')")
        shot(page, "04-ontology-versions.png")

        fake = wa.make_fake_anchor_trace()
        page.goto(args.base + "/web/?trace=" + fake)
        page.wait("document.querySelectorAll('#out .ev-row').length > 0")
        shot(page, "05-fake-anchor-zero.png")

        page.goto(args.base + "/web/?demo=loading")
        page.wait("document.querySelectorAll('#out .skel').length > 0")
        shot(page, "06-loading.png")

        page.goto(args.base + "/web/?demo=refusal")
        page.wait("document.querySelector('#out .refusal-box')")
        shot(page, "07-refusal.png")

        page.viewport(375, 812)
        page.goto(args.base + "/web/")
        page.wait("document.querySelectorAll('#out .ev-row').length > 0")
        shot(page, "08-narrow-375.png")

        page.viewport(1440, 1000)
        resp = httpx.post(
            args.base + "/v1/ask",
            json={"question": args.question, "top_k": 8, "max_hops": 2},
            timeout=30,
        )
        resp.raise_for_status()
        trace_id = resp.json()["trace_id"]
        page.goto(args.base + "/v1/reports/" + trace_id)
        page.wait("document.body.innerText.length > 100")
        shot(page, "09-report-readback.png")

        page.goto(args.base + "/v1/cloud")
        page.wait("document.body.innerText.includes('ready')")
        shot(page, "10-cloud-config.png")
        print("trace:", trace_id)
    finally:
        page.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())