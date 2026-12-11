from setup_audit import *
from acceptance import PROFILE
from desktop_ui import workspace
from pywinauto import mouse


def complete_setup(proc, mode, events, package):
    hwnd=wait_window(proc,"Tilslut OpenAI",50)
    time.sleep(1.5)
    ui=Desktop(backend="win32").window(handle=hwnd).wrapper_object()
    ui.set_focus()
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText("sk-local-offline-example",win32con.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    # Reproduce the position where 1.7.1 expanded behind the taskbar after saving.
    win32gui.SetWindowPos(hwnd,None,156,156,0,0,win32con.SWP_NOSIZE|win32con.SWP_NOZORDER)
    time.sleep(.5)
    send_keys("^v",pause=.15)
    time.sleep(.5)
    if mode.endswith("click"):
        left,top,right,bottom=win32gui.GetClientRect(hwnd)
        mouse.click(button="left",coords=win32gui.ClientToScreen(hwnd,(right-100,bottom-34)))
    else:
        send_keys("{ENTER}",pause=.15)

    try:
        hwnd=wait_window(proc,"Indstillinger",20)
    except RuntimeError:
        screenshot(hwnd).save(OUT/"setup-error.png")
        raise
    credential = win32cred.CredRead(VAULT,win32cred.CRED_TYPE_GENERIC)
    assert credential["UserName"] == "operator"
    blob = credential["CredentialBlob"]
    if isinstance(blob, bytes):
        blob = blob.decode("utf-16-le")
    assert blob.rstrip(chr(0)) == "sk-local-offline-example"
    assert "count_accepted" in events
    if mode.startswith("default-"):
        assert "model_list_forbidden" in events, "Expected to exercise unavailable model list"

    time.sleep(2)
    ui=Desktop(backend="win32").window(handle=hwnd).wrapper_object()
    ui.set_focus()
    time.sleep(.8)
    work=win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd,win32con.MONITOR_DEFAULTTONEAREST))["Work"]
    rect=win32gui.GetWindowRect(hwnd)
    p=win32gui.ClientToScreen(hwnd,(win32gui.GetClientRect(hwnd)[2]-108,win32gui.GetClientRect(hwnd)[3]-34))
    target=win32gui.WindowFromPoint(p)
    print("Work area, app, button center, pointer target",work,rect,p,win32gui.GetClassName(target),flush=True)
    screenshot(hwnd).save(OUT / "settings-visible.png")
    assert rect[0] >= work[0] and rect[1] >= work[1] and rect[2] <= work[2] and rect[3] <= work[3], "Settings extends beyond desktop"
    assert win32process.GetWindowThreadProcessId(target)[1] == proc.pid and win32gui.GetClassName(target) == "TkChild", "Click would miss the app"
    mouse.click(button="left",coords=p)
    time.sleep(1.5)
    print("Result:",win32gui.GetWindowText(hwnd),win32gui.IsWindowVisible(hwnd),flush=True)
    if win32gui.GetWindowText(hwnd) == "Indstillinger":
        screenshot(hwnd).save(OUT / "after-click.png")
        send_keys("{TAB}")
        time.sleep(.5)
        screenshot(hwnd).save(OUT / "after-tab.png")
    assert win32gui.GetWindowText(hwnd) == "DTF Oversætter", "Settings did not close"
    page=workspace(proc)
    page.wait("!document.querySelector('#pdf-file').disabled", "File selection unavailable")
    print("Working desktop after saving synthetic input",mode,flush=True)
    (OUT/"passed.json").write_text(json.dumps(dict(package,mode=mode,setup_checks=events,work_area=work,settings=rect,click=p,credential_saved=True,open_button=True,workspace_ready=True)))
    return page


if __name__ == "__main__":
    package = install()
    OUT.mkdir(exist_ok=True)
    mode=os.environ["CHECK_MODE"]
    if mode == "fixed-click":
        PROFILE.mkdir()
        (PROFILE/".automatic-layout-local").write_text("automatic-layout-local-v1\n", encoding="utf-8")
        (PROFILE/"settings.json").write_text(json.dumps({"budget_usd":.20,"auto_model":False}),encoding="utf-8")
    from fixture_server import launch
    from acceptance import TEMP
    assert "TEST_OPENAI_KEY" not in os.environ
    local_env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=9347")
    events = []
    local_env.update(launch(TEMP, events))
    proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
    try:
        complete_setup(proc, mode, events, package)
    finally:
        subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True)
        try:
            win32cred.CredDelete(VAULT,win32cred.CRED_TYPE_GENERIC,0)
        except pywintypes.error as exc:
            assert exc.winerror == 1168
