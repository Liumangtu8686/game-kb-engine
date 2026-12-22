"""使用独立无头浏览器核验离线 HTML 九图实际可解码，输出本地预览。"""
from __future__ import annotations

import json
import base64
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.request import urlopen

import websocket

from docs_context import ROOT

CHROME = Path(
    os.environ.get("CHROME_PATH")
    or shutil.which("chrome")
    or shutil.which("chromium")
    or "chrome"
)
WORK = ROOT / ".work/SF_A01_build"
OUT = ROOT / "exports/SF_A01_game_document"


def command(connection: object, method: str, params: dict | None = None) -> dict:
    command.counter += 1
    identity = command.counter
    connection.send(json.dumps({"id": identity, "method": method, "params": params or {}}))
    while True:
        result = json.loads(connection.recv())
        if result.get("id") == identity:
            if "error" in result:
                raise ValueError(str(result["error"]))
            return result.get("result", {})


command.counter = 0


def verify_browser(connection: object) -> dict:
    source = OUT / "星港补给包_效果图预览.html"
    command(connection, "Page.enable")
    command(connection, "Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 1600, "deviceScaleFactor": 1, "mobile": False})
    command(connection, "Page.navigate", {"url": source.resolve().as_uri()})
    expression = """(async()=>{for(let i=0;i<300;i++){const a=Array.from(document.images);if(a.length===9&&a.every(x=>x.complete&&x.naturalWidth>0)){await Promise.all(a.map(x=>x.decode()));return {decoded_images:a.length,dimensions:a.map(x=>[x.naturalWidth,x.naturalHeight]),horizontal_overflow:document.documentElement.scrollWidth>innerWidth}}await new Promise(r=>setTimeout(r,100))}throw Error('images not ready')})()"""
    response = command(connection, "Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True})
    if response.get("exceptionDetails") or "value" not in response.get("result", {}):
        raise ValueError("浏览器未完成九图解码：" + str(response.get("exceptionDetails")))
    report = response["result"]["value"]
    for index, name in ((None, "html_preview.png"), (2, "html_image_preview.png")):
        if index is not None:
            command(connection, "Runtime.evaluate", {"expression": f"document.images[{index}].scrollIntoView({{block:'start'}})"})
        shot = command(connection, "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        (WORK / name).write_bytes(base64.b64decode(shot["data"]))
    return {"simulated": True, "status": "passed", "engine": "Chrome headless CDP", **report}


def main() -> None:
    profile = WORK / ("browser-cdp-" + str(os.getpid()))
    args = [str(CHROME), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
            "--disable-background-networking", "--hide-scrollbars", "--remote-debugging-port=0",
            "--remote-allow-origins=*", "--user-data-dir=" + str(profile), "about:blank"]
    process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    connection = None
    try:
        active = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 20
        while not active.is_file() and time.monotonic() < deadline:
            time.sleep(0.1)
        port = int(active.read_text().splitlines()[0])
        with urlopen(f"http://127.0.0.1:{port}/json", timeout=10) as response:
            tabs = json.load(response)
        tab = next(item for item in tabs if item.get("type") == "page")
        connection = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=45)
        report = verify_browser(connection)
        (WORK / "html_browser_check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
    finally:
        if connection is not None:
            connection.close()
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    main()
