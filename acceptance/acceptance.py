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
from desktop_ui import workspace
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
    heavy = [" ".join(s["text"].split()) for s in spans if s["flags"] & 16 or "bold" in s["font"].lower()]
    regular = " ".join(" ".join(s["text"].split()) for s in spans if not (s["flags"] & 16 or "bold" in s["font"].lower()))
    assert (BOLD.fullmatch(" ".join(heavy)) if translated else heavy == ["root ball"]), heavy
    if translated:
        assert "Kontrol af plantemetode" in regular and "vand" in regular.lower() and "plant" in regular.replace(EDIT,"").lower(), regular
        assert not re.search(r"\b(water|before|root ball)\b", regular, re.I)
    return {"bold_text": heavy, "regular_text": regular}


def save_dialog(destination, app_pid, status):
    # Confirm the real native download, retaining the user-facing suggested filename.
    import psutil
    import pythoncom
    pythoncom.CoInitialize()
    try:
        end=time.monotonic()+80
        seen=set()
        while time.monotonic()<end:
            windows=[]
            pids={p.pid for p in psutil.Process(app_pid).children(recursive=True)} | {app_pid}
            def visit(hwnd,_):
                if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd)=="#32770"
                        and win32process.GetWindowThreadProcessId(hwnd)[1] in pids):
                    windows.append(hwnd)
                return True
            win32gui.EnumWindows(visit,None)
            for h in windows:
                title=win32gui.GetWindowText(h)
                if h not in seen:
                    print("Native dialog:",title,flush=True)
                    seen.add(h)
                if "save" not in title.lower(): continue
                try:
                    dlg=Desktop(backend="uia").window(handle=h)
                    name=dlg.child_window(auto_id="FileNameControlHost").child_window(control_type="Edit")
                    if not name.exists(timeout=.5):
                        name=dlg.child_window(auto_id="1001",control_type="Edit")
                    value=name.wrapper_object().get_value()
                    print("Suggested filename:",value,flush=True)
                    assert value and Path(value).name == value
                    dlg.child_window(auto_id="1",control_type="Button").invoke()
                    status.append(value)
                    return
                except Exception as e:
                    print("Download control:",type(e).__name__,flush=True)
            time.sleep(.4)
    finally:
        pythoncom.CoUninitialize()


def native_upload(page, source, pid):
    import psutil
    import win32con
    from queue import Queue

    path = str(source.resolve())
    result = Queue()

    def select():
        try:
            end = time.monotonic() + 40
            observed = set()
            while time.monotonic() < end:
                pids = {p.pid for p in psutil.Process(pid).children(recursive=True)} | {pid}
                handles = []

                def visit(handle, _):
                    if (win32gui.IsWindowVisible(handle)
                            and win32gui.GetClassName(handle) == "#32770"
                            and win32process.GetWindowThreadProcessId(handle)[1] in pids
                            and win32gui.GetWindowText(handle).lower() == "open"):
                        handles.append(handle)
                    return True

                win32gui.EnumWindows(visit, None)
                for dialog in handles:
                    children = []
                    win32gui.EnumChildWindows(dialog, lambda h, _: children.append(h) or True, None)
                    descriptors = [(win32gui.GetClassName(h), win32gui.GetDlgCtrlID(h)) for h in children]
                    state = tuple(descriptors)
                    if state not in observed:
                        observed.add(state)
                        print("Open dialog child controls:", descriptors, flush=True)
                    edits = []
                    for h, (kind, control_id) in zip(children, descriptors):
                        if kind.casefold() != "edit" or not win32gui.IsWindowVisible(h):
                            continue
                        parent = win32gui.GetParent(h)
                        parent_id = win32gui.GetDlgCtrlID(parent)
                        grandparent_id = win32gui.GetDlgCtrlID(win32gui.GetParent(parent))
                        if control_id in (1152, 1001) or 1148 in (parent_id, grandparent_id):
                            edits.append(h)
                    if not edits:
                        # Some versions expose a single visible filename edit with an internal id.
                        visible = [h for h, (k, _) in zip(children, descriptors)
                                   if k.casefold() == "edit" and win32gui.IsWindowVisible(h)]
                        if len(visible) == 1:
                            edits = visible
                    ok = win32gui.GetDlgItem(dialog, win32con.IDOK)
                    if not edits or not ok:
                        time.sleep(.2)
                        continue
                    win32gui.SendMessage(edits[0], win32con.WM_SETTEXT, 0, path)
                    win32gui.PostMessage(ok, win32con.BM_CLICK, 0, 0)
                    result.put(True)
                    return
                time.sleep(.25)
            raise TimeoutError("Native Open control not found")
        except Exception as error:
            result.put(error)

    helper = threading.Thread(target=select, daemon=True)
    helper.start()
    page.js("document.querySelector('#pdf-file').click()")
    outcome = result.get(timeout=45)
    if isinstance(outcome, Exception):
        raise outcome
    expected = source.stat().st_size
    page.wait("document.querySelector('#pdf-file').files?.[0]?.size === " + str(expected),
              "Picker did not return the real PDF bytes", 10)
    print("Selected through the native Windows Open dialog", flush=True)


def install():
    package = next((Path.cwd() / "package").glob("*komplet.zip"), None)
    expected = json.loads((HERE / "build.json").read_text())
    if package is None:
        installer = Path.cwd() / "package" / "DTF-Oversaetter-Windows-Setup.exe"
    else:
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


def run(live,upload_only=False):
    OUT.mkdir(exist_ok=True)
    receipt = {"mode": "live" if live else "preflight", "version":"1.7.1"}
    key = os.environ.pop("TEST_OPENAI_KEY", "")
    if not live or upload_only or not key.startswith("sk-"):
        raise ValueError("This run requires its dedicated test credential")
    from vault_cleanup import empty_vault
    assert empty_vault(), "Fresh profile required"
    receipt.update(install())
    source = HERE / "one-page.pdf"
    receipt["source_pdf_sha256"] = sha(source)
    assert receipt["source_pdf_sha256"] == receipt["fixture_sha256"], "PDF checkout changed the fixture bytes"
    if upload_only:
        from pypdf import PdfReader
        assert len(PdfReader(source, strict=True).pages) == 1, "Invalid source PDF cross-reference"
    receipt["original"] = check_pdf(source,False)
    assert not PROFILE.exists(), "Windows profile must be new"
    proc = None
    try:
        # Only the test budget and selected model are set up in advance.
        PROFILE.mkdir()
        (PROFILE/".automatic-layout-local").write_text("automatic-layout-local-v1\n", encoding="utf-8")
        (PROFILE/"settings.json").write_text(json.dumps({"budget_usd":.20,"auto_model":False}),encoding="utf-8")
        if not live and not upload_only:
            with zipfile.ZipFile(HERE/"saved-example.zip") as z:
                z.extractall(PROFILE)
        local_env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=9347")
        proc = subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
        from setup_audit import enter_first_key
        receipt["open_button"] = enter_first_key(proc, key)
        del key
        receipt["saved_through_native_form"] = True
        settings = json.loads((PROFILE / "settings.json").read_text(encoding="utf-8"))
        assert settings["budget_usd"] == .20 and not settings["auto_model"]
        assert settings.get("model", "gpt-6-luna") == "gpt-6-luna"
        receipt["budget_usd"] = .20
        assert not list(PROFILE.rglob("*.response.json"))
        try:
            page = workspace(proc, timeout=40)
            receipt["fresh_start_without_relaunch"] = True
        except RuntimeError:
            print("No initial workspace detected after setup. Testing launch with the stored key.",flush=True)
            assert not list(PROFILE.rglob("*.started.json"))
            subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True,check=True)
            time.sleep(2)
            proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
            page=workspace(proc)
            receipt["fresh_start_without_relaunch"] = False
        print("Installed workspace ready",flush=True)
        if upload_only:
            import fitz
            expanded = TEMP / "Windows upload and cancel.pdf"
            with fitz.open(source) as one, fitz.open() as many:
                for _ in range(35):
                    many.insert_pdf(one)
                many.save(expanded)
            source = expanded
        if live or upload_only:
            native_upload(page,source,proc.pid)
            page.click("#translate-button")
            if not upload_only: time.sleep(2)
            print("Upload notice:",page.js("document.querySelector('#action-message').innerText"),flush=True)
            page.wait("Boolean(document.querySelector('[data-job-id], #document-review[open], #action-message.error'))", "Upload acknowledgement missing",30)
            message=page.js("document.querySelector('#action-message').innerText")
            assert not page.js("!!document.querySelector('#action-message.error')"), message
            page.wait("document.querySelectorAll('[data-job-id]').length > 0","No uploaded job",15)
            if upload_only:
                stored = list(PROFILE.rglob("source.pdf"))
                assert len(stored) == 1 and sha(stored[0]) == sha(source), "Stored upload differs from selected PDF"
                page.click("#review-cancel")
                page.wait("document.querySelector('#review-status').innerText.toLowerCase().includes('annulleret')","Review did not confirm cancellation",90)
                page.click("#review-close")
                page.wait("document.querySelector('#jobs [data-state=cancelled]')?.innerText.toLowerCase().includes('annulleret')","Cancellation was not reflected in the document list",20)
                assert stored[0].is_file() and sha(stored[0])==sha(source)
                receipt.update(mode="upload-probe",cancelled=True,retained_original=True, native_picker=True, upload_notice=message,
                               stored_pdf_sha256=sha(stored[0]))
                (OUT / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
                print("Fresh upload accepted by the installed app:", message, flush=True)
                return
            print("One live upload accepted",flush=True)
        else:
            page.click("button[data-focus-key$=':review']")
        page.wait("document.querySelector('#review-image')?.naturalWidth > 0 && !document.querySelector('#review-image').hidden", "Danish draft did not appear",240)
        print("Danish draft appeared",flush=True)
        page.click("#review-layout")
        page.wait("document.querySelectorAll('#layout-items option').length","Page editor did not open")
        options=page.options()
        heading=next(((k,v) for k,v in options if 'plant' in v.casefold() and 'før' not in v.casefold()
                      and v not in ('Tree planting',EDIT) and not v.endswith('.')),None)
        assert heading, options
        page.js(f"(()=>{{let e=document.querySelector('#layout-items'); e.value={json.dumps(heading[0])};e.dispatchEvent(new Event('change',{{bubbles:true}}));}})()")
        assert page.js("document.querySelector('#layout-text').value")==heading[1]
        page.js(f"(()=>{{let e=document.querySelector('#layout-text');e.value={json.dumps(EDIT)};e.dispatchEvent(new Event('input',{{bubbles:true}}));}})()")
        from verify_edits import format_selection, check_chat_undo, check_heading
        format_selection(page)
        page.click("#layout-save")
        page.wait("document.querySelectorAll('#review-version option').length===2 && !document.querySelector('#layout-editor').open","Failed to save edited version")
        page.click("#review-layout")
        page.wait("Array.from(document.querySelectorAll('#layout-items option')).some(o=>o.textContent==="+json.dumps(EDIT)+")","Reopened editor missing saved title")
        page.click("#layout-close")
        receipt["initial_danish_heading"]=heading[1]
        print("Edited version saved and reopened",flush=True)
        check_chat_undo(page,PROFILE)
        receipt["page_undo"]=receipt["chat_undo"]=True
        from document_edit_check import check_document_edits
        check_document_edits(page,PROFILE)
        receipt["document_edit"]=receipt["rule_removal"]=receipt["document_undo"]=True
        page.click("#review-approve")
        page.wait("!document.querySelector('#review-download').hidden || !document.querySelector('#review-ack-label').hidden","Neither approval nor editorial review became available")
        if page.js("document.querySelector('#review-download').hidden"):
            print("Editorial controls:", page.js("document.querySelector('#review-issues').innerText")[:800], flush=True)
            pdfs=list(PROFILE.glob("jobs/*/review/versions/*/diagnostic.pdf"))+list(PROFILE.glob("jobs/*/review/versions/*/processor/diagnostic.pdf"))
            assert any(doc_has_edit(p) for p in pdfs), "Draft could not be verified before editorial approval"
            page.click("#review-ack")
            page.click("#review-approve")
        page.wait("!document.querySelector('#review-download').hidden","Approved download unavailable")
        receipt["approved"]=True
        output=OUT/("approved.pdf" if live else "preflight.pdf")
        import winreg,shutil
        download_dirs={Path.home()/"Downloads",Path.cwd(),OUT}
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders") as folders:
            value=winreg.QueryValueEx(folders,'{374DE290-123F-4565-9164-39C4925E467B}')[0]
            download_dirs.add(Path(os.path.expandvars(value)))
        previous={p.resolve() for d in download_dirs for p in d.glob("*.pdf")}
        status=[]
        helper=threading.Thread(target=save_dialog,args=(output.resolve(),proc.pid,status),daemon=True)
        helper.start()
        page.click("#review-download")
        helper.join(90)
        assert status, "No native Save As confirmation"
        end=time.monotonic()+45
        actual=None
        while time.monotonic()<end:
            downloaded=[p for d in download_dirs for p in d.glob("*.pdf")
                        if p.resolve() not in previous and p.name.casefold() in {Path(status[0]).name.casefold(),Path(status[0]).name.casefold()+".pdf"}]
            if downloaded and downloaded[0].stat().st_size:
                actual=downloaded[0]
                break
            time.sleep(.3)
        if not actual:
            for d in download_dirs:
                print("New PDF files at", d.name, [p.name for p in d.glob("*.pdf") if p.resolve() not in previous],flush=True)
            raise AssertionError("Windows did not write the file confirmed in Save As")
        print("Saved by the installed app:",actual.name,flush=True)
        receipt["suggested_filename"]=status[0]
        if actual.resolve()!=output.resolve():
            shutil.copyfile(actual,output)
        receipt["downloaded"]=check_pdf(output,True)
        check_heading(output,"light", ending="af plantemetode")
        receipt["download_sha256"]=sha(output)
        assert receipt["initial_danish_heading"].casefold() not in receipt["downloaded"]["regular_text"].casefold()
        page.socket.close()
        def close_launcher(hwnd, _):
            if win32process.GetWindowThreadProcessId(hwnd)[1]==proc.pid and win32gui.GetWindowText(hwnd)=='DTF Oversætter':
                win32gui.PostMessage(hwnd,0x10,0,0)
        win32gui.EnumWindows(close_launcher,None)
        assert proc.wait(timeout=45)==0, "Application did not close normally"
        proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
        page=workspace(proc)
        page.wait("document.querySelector('#jobs').innerText.includes('Godkendt')","Approval not preserved after restarting the app",40)
        page.click("button[data-focus-key$=':review']")
        page.wait("!document.querySelector('#review-download').hidden", "Approved download unavailable after restart")
        page.wait("document.querySelector('#review-image')?.naturalWidth > 0", "Restarted preview missing")
        receipt['full_app_restart']=True
        if live:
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
        if live:
            from checkpoint import save
            try:
                save(PROFILE, OUT/"synthetic-job.enc")
            except Exception as checkpoint_error:
                print("Unable to preserve synthetic job:",type(checkpoint_error).__name__,flush=True)
        if 'page' in locals():
            try:
                for selector in ("#action-message", "#selected-file", "#connection", "#review-status", "#review-notice", "#jobs"):
                    print(selector, page.js("document.querySelector("+json.dumps(selector)+")?.innerText") or "", flush=True)
            except Exception:
                pass
        raise
    finally:
        if proc and proc.poll() is None:
            subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        from vault_cleanup import clear_vault
        clear_vault()
        usage = {}
        for record in PROFILE.rglob("*.started.json"):
            reservation=json.loads(record.read_text(encoding="utf-8"))
            if reservation.get("provider") != "openai":
                continue
            response = record.with_name(record.name.replace(".started.json",".response.json"))
            answer = json.loads(response.read_text(encoding="utf-8")) if response.exists() else {}
            tokens = answer.get("usage") or {}
            usage[record.name] = {"model": reservation["model"],"rates": reservation["price_usd_per_million"],
                                  "input":tokens.get("input_tokens"),"output":tokens.get("output_tokens"),
                                  "limit":reservation["maximum_usd"],"status":answer.get("status"),"http":answer.get("code")}
        (OUT/"usage.json").write_text(json.dumps(list(usage.values()),indent=2),encoding="utf-8")



def doc_has_edit(path):
    try:
        check_pdf(path,True)
        return True
    except (AssertionError,RuntimeError):
        return False


if __name__=="__main__":
    run(sys.argv[1]=="live",sys.argv[1]=="upload-probe")
