"""One disposable customer acceptance test on the hosted Windows desktop."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
import zipfile

import fitz
import win32cred
import win32gui
import win32process
from playwright.sync_api import sync_playwright
from pywinauto import Desktop

HERE = Path(__file__).resolve().parent
TEMP = Path(os.environ["RUNNER_TEMP"])
INSTALL = TEMP / "dtf-install"
OUT = Path.cwd() / "proof"
PROFILE = Path(os.environ["LOCALAPPDATA"]) / "PDFTranslatorOpenAI"
VAULT = "PDFTranslator/OpenAI"
EDIT = "Kontrol af plantning"
BOLD = re.compile(r"rodklump(?:en)?", re.I)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_pdf(path, translated):
    with fitz.open(path) as doc:
        assert len(doc) == 1
        spans = [s for b in doc[0].get_text("dict")["blocks"] if "lines" in b
                 for line in b["lines"] for s in line["spans"] if s["text"].strip()]
    heavy = [s["text"].strip() for s in spans if s["flags"] & 16 or "bold" in s["font"].lower()]
    regular = " ".join(s["text"].strip() for s in spans if not (s["flags"] & 16 or "bold" in s["font"].lower()))
    assert (BOLD.fullmatch(" ".join(heavy)) if translated else heavy == ["root ball"]), heavy
    if translated:
        assert EDIT in regular and "vand" in regular.lower() and "plant" in regular.replace(EDIT,"").lower(), regular
        assert not re.search(r"\b(water|before|root ball)\b", regular, re.I)
    return {"bold_text": heavy, "regular_text": regular}


def save_dialog(destination, app_pid, status):
    # Accept only the Save As dialog belonging to the installed application.
    import psutil
    end = time.monotonic() + 85
    while time.monotonic() < end:
        windows = []
        pids = {p.pid for p in psutil.Process(app_pid).children(recursive=True)} | {app_pid}
        def visit(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "#32770"
                    and win32process.GetWindowThreadProcessId(hwnd)[1] in pids):
                windows.append(hwnd)
            return True
        win32gui.EnumWindows(visit, None)
        for h in windows:
            if "save" not in win32gui.GetWindowText(h).lower():
                continue
            try:
                dlg = Desktop(backend="uia").window(handle=h)
                host = dlg.child_window(auto_id="FileNameControlHost").child_window(control_type="Edit")
                if not host.exists(timeout=.5):
                    host = dlg.child_window(auto_id="1001", control_type="Edit")
                name = host.wrapper_object()
                name.set_edit_text(str(destination))
                dlg.child_window(auto_id="1", control_type="Button").invoke()
                status.append("Save As")
                return
            except Exception:
                pass
        time.sleep(.3)


def workspace(pw, proc):
    end = time.monotonic() + 95
    while time.monotonic() < end:
        assert proc.poll() is None, "installed GUI exited during initialisation"
        try:
            with urlopen("http://127.0.0.1:9347/json/list", timeout=1) as r:
                targets = json.load(r)
            if any(t.get("url","").startswith("http://127.0.0.1:") for t in targets):
                break
        except OSError:
            pass
        time.sleep(.4)
    else:
        raise RuntimeError("The installed WebView2 workspace did not open")
    browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9347",is_local=True)
    page = next(p for c in browser.contexts for p in c.pages if p.url.startswith("http://127.0.0.1:"))
    page.locator("#pdf-file").wait_for(state="attached",timeout=30000)
    return browser,page


def install():
    package = next((Path.cwd() / "package").glob("*komplet.zip"))
    expected = json.loads((HERE / "build.json").read_text())
    assert sha(package) == expected["zip"]
    installer = TEMP / "DTF-Oversaetter-Windows-Setup.exe"
    with zipfile.ZipFile(package) as z:
        assert len(z.namelist()) == 6 and z.testzip() is None
        with z.open(installer.name) as src, installer.open("wb") as target:
            import shutil
            shutil.copyfileobj(src, target)
    assert sha(installer) == expected["installer"]
    subprocess.run([str(installer),"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/DIR="+str(INSTALL)],check=True)
    assert (INSTALL / "PDFTranslator.exe").is_file()
    return expected


def run(live):
    OUT.mkdir(exist_ok=True)
    receipt = {"mode": "live" if live else "preflight", "version":"1.6.4"}
    receipt.update(install())
    source = HERE / "one-page.pdf"
    receipt["source_pdf_sha256"] = sha(source)
    receipt["original"] = check_pdf(source,False)
    assert not PROFILE.exists(), "Windows profile must be new"
    key = os.environ.pop("TEST_OPENAI_KEY", "") if live else "sk-no-live-key-preflight"
    if live and not key.startswith("sk-"):
        raise ValueError("No OpenAI test credential supplied")
    win32cred.CredWrite({"Type":win32cred.CRED_TYPE_GENERIC,"TargetName":VAULT,
                         "CredentialBlob":key.encode("utf-16-le"),"UserName":"operator",
                         "Persist":win32cred.CRED_PERSIST_LOCAL_MACHINE},0)
    del key
    proc = None
    try:
        # Match a returning customer with their saved key. Isolate QA from model updates.
        PROFILE.mkdir()
        (PROFILE/".automatic-layout-local").write_text("automatic-layout-local-v1\n", encoding="utf-8")
        (PROFILE/"settings.json").write_text(json.dumps({"budget_usd":.20,"auto_model":False}),encoding="utf-8")
        local_env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=9347")
        proc = subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
        with sync_playwright() as pw:
            browser,page = workspace(pw,proc)
            print("Installed workspace ready",flush=True)
            page.locator("#pdf-file").set_input_files(source)
            if live:
                page.get_by_role("button",name="Oversæt til dansk").click()
                print("One live upload submitted",flush=True)
                page.locator("#review-image").wait_for(state="visible",timeout=240000)
                page.locator("#review-layout").click()
                options=page.locator("#layout-items option")
                options.first.wait_for(state="attached",timeout=15000)
                heading=None
                for item in options.all():
                    value=item.inner_text().strip()
                    if "plant" in value.casefold() and "før" not in value.casefold() and not value.endswith("."):
                        heading=(item.get_attribute("value"),value)
                        break
                assert heading and heading[1] not in ("Tree planting",EDIT), options.all_text_contents()
                page.locator("#layout-items").select_option(heading[0])
                page.locator("#layout-text").fill(EDIT)
                page.locator("#layout-text").press("Tab")
                page.locator("#layout-save").click()
                page.wait_for_function("document.querySelectorAll('#review-version option').length === 2",timeout=60000)
                receipt["initial_danish_heading"]=heading[1]
                page.locator("#review-layout").click()
                page.locator("#layout-items option").filter(has_text=EDIT).first.wait_for(state="attached",timeout=15000)
                page.locator("#layout-close").click()
                print("Edited version saved and reopened",flush=True)
                page.locator("#review-approve").click()
                if page.locator("#review-ack").is_visible() and not page.locator("#review-download").is_visible():
                    body=page.locator("#review-issues").inner_text() if page.locator("#review-issues").count() else ""
                    print("Editorial controls:",body[:1200],flush=True)
                    # Inspect actual edited geometry and draft text prior to manual acceptance.
                    pdfs=list(PROFILE.glob("jobs/*/review/versions/*/processor/diagnostic.pdf"))
                    assert any(doc_has_edit(p) for p in pdfs)
                    page.locator("#review-ack").check()
                    page.locator("#review-approve").click()
                link=page.locator("#review-download")
                link.wait_for(state="visible",timeout=30000)
                output=OUT/"approved.pdf"
            else:
                # A local copy of the input exercises the native Save As dialog with no API calls.
                page.evaluate("""() => {let a=document.createElement('a');a.id='probe-download';a.download='probe.pdf';a.href=URL.createObjectURL(document.querySelector('#pdf-file').files[0]);a.textContent='Save fixture';document.body.prepend(a);}""")
                link=page.locator("#probe-download")
                output=OUT/"preflight.pdf"
            # Let the product own the download and open the Windows Save As dialog.
            cdp=browser.new_browser_cdp_session()
            cdp.send("Browser.setDownloadBehavior",{"behavior":"default"})
            status=[]
            helper=threading.Thread(target=save_dialog,args=(output.resolve(),proc.pid,status),daemon=True)
            helper.start()
            link.click(no_wait_after=True,timeout=20000)
            helper.join(90)
            assert status, "No native Save As confirmation"
            end=time.monotonic()+30
            while not output.exists() and time.monotonic()<end:
                time.sleep(.2)
            receipt["downloaded"]=check_pdf(output,live)
            receipt["download_sha256"]=sha(output)
            if live:
                assert receipt["initial_danish_heading"] not in receipt["downloaded"]["regular_text"]
                paid = {}
                for p in PROFILE.rglob("*.response.json"):
                    reservation=p.with_name(p.name.replace(".response.json",".started.json"))
                    if not reservation.exists(): continue
                    request=json.loads(reservation.read_text(encoding="utf-8"))
                    usage=json.loads(p.read_text(encoding="utf-8")).get("usage",{})
                    if request.get("provider")=="openai" and usage.get("output_tokens",0)>0:
                        paid[p.name]=[request["model"],usage["input_tokens"],usage["output_tokens"]]
                assert paid, "No successful live OpenAI usage receipt"
                receipt["openai_requests"]=list(paid.values())
        (OUT/"receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(receipt,ensure_ascii=True),flush=True)
    except Exception:
        if 'page' in locals():
            try:
                for selector in ("#review-status", "#review-notice", "#jobs"):
                    print(selector, page.locator(selector).first.inner_text(timeout=1200)[:1200], flush=True)
            except Exception:
                pass
        raise
    finally:
        if proc and proc.poll() is None:
            subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        win32cred.CredDelete(VAULT,win32cred.CRED_TYPE_GENERIC,0)


def doc_has_edit(path):
    try:
        check_pdf(path,True)
        return True
    except (AssertionError,RuntimeError):
        return False


if __name__=="__main__":
    run(sys.argv[1]=="live")
