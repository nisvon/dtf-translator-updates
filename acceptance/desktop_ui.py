"""Operate the installed app's own WebView2 controls on the disposable Windows desktop."""
import json
import time
from urllib.request import urlopen
import websocket


class Window:
    def __init__(self, address):
        self.socket = websocket.create_connection(address, timeout=100, suppress_origin=True)
        self.serial = 0

    def send(self, method, params):
        self.serial += 1
        self.socket.send(json.dumps(dict(id=self.serial, method=method, params=params)))
        while True:
            msg = json.loads(self.socket.recv())
            if msg.get("id") != self.serial:
                continue
            if 'error' in msg:
                raise RuntimeError(f"WebView rejected {method}: {msg['error'].get('message')}")
            return msg['result']

    def js(self, expression):
        r = self.send("Runtime.evaluate", {"expression":expression, "returnByValue":True,"userGesture":True})
        if 'exceptionDetails' in r:
            raise RuntimeError("The test could not operate the requested UI control.")
        return r["result"].get("value")

    def wait(self, expression, description, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            value = self.js(expression)
            if value:
                return value
            time.sleep(.2)
        raise TimeoutError(description)

    def click(self, selector):
        q=json.dumps(selector)
        self.wait(f"(()=>{{const e=document.querySelector({q});return e&&!e.disabled&&e.getClientRects().length}})()",selector)
        self.js(f"document.querySelector({q}).click()")

    def upload(self, path):
        root=self.send("DOM.getDocument", {})['root']['nodeId']
        node=self.send("DOM.querySelector",{"nodeId":root,"selector":"#pdf-file"})['nodeId']
        self.send("DOM.setFileInputFiles",{"nodeId":node,"files":[str(path)]})

    def options(self):
        return self.js("Array.from(document.querySelectorAll('#layout-items option'),o=>[o.value,o.textContent])")


def workspace(proc, timeout=120):
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        assert proc.poll() is None, "installed GUI exited during initialisation"
        try:
            with urlopen("http://127.0.0.1:9347/json/list", timeout=1) as r:
                targets=json.load(r)
        except OSError:
            time.sleep(.3)
            continue
        for target in targets:
            if not target.get("url","").startswith("http://127.0.0.1:"):
                continue
            page=Window(target["webSocketDebuggerUrl"])
            if page.js("Boolean(document.querySelector('#pdf-file'))"):
                return page
            page.socket.close()
        time.sleep(.3)
    raise RuntimeError("The installed WebView2 workspace did not open")
