from setup_audit import *
from acceptance import PROFILE
from desktop_ui import workspace
from collections import Counter
from pywinauto import mouse

install()
OUT.mkdir(exist_ok=True)
PROFILE.mkdir()
(PROFILE/".automatic-layout-local").write_text("automatic-layout-local-v1\n", encoding="utf-8")
(PROFILE/"settings.json").write_text(json.dumps({"budget_usd":.20,"auto_model":False}),encoding="utf-8")
from fixture_server import launch
from acceptance import TEMP
assert "TEST_OPENAI_KEY" not in os.environ
local_env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=9347")
local_env.update(launch(TEMP))
proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
try:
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
    send_keys("^v{ENTER}",pause=.15)
    try:
        hwnd=wait_window(proc,"Indstillinger",20)
    except RuntimeError:
        screenshot(hwnd).save(OUT/"setup-error.png")
        raise
    time.sleep(2)
    ui=Desktop(backend="win32").window(handle=hwnd).wrapper_object()
    ui.set_focus()
    time.sleep(.8)
    for mode in (0,2):
        image=screenshot(hwnd,mode)
        image.save(OUT/f"settings-{mode}.png")
        print(mode,image.size,Counter(image.crop((image.width//2,image.height-90,image.width,image.height)).getdata()).most_common(10),flush=True)
    capture=ui.capture_as_image()
    if capture: capture.save(OUT/"settings-screen.png")
    print("Desktop size:",win32api.GetSystemMetrics(0),win32api.GetSystemMetrics(1))
    print("Window rect:",win32gui.GetWindowRect(hwnd),flush=True)
    children=[]
    def visit(h,_):
        if win32gui.IsWindowVisible(h):
            left,top,right,bottom=win32gui.GetWindowRect(h)
            if (top>=win32gui.GetWindowRect(hwnd)[3]-115 and bottom-top<100):
                children.append((h,win32gui.GetClassName(h),left,top,right,bottom))
        return True
    win32gui.EnumChildWindows(hwnd,visit,None)
    print("Footer:",children,flush=True)
    p=win32gui.ClientToScreen(hwnd,(win32gui.GetClientRect(hwnd)[2]-108,win32gui.GetClientRect(hwnd)[3]-34))
    print("Button:",p,win32gui.WindowFromPoint(p),flush=True)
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
    print("Working desktop after saving synthetic input",flush=True)
finally:
    subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True)
    try:
        win32cred.CredDelete(VAULT,win32cred.CRED_TYPE_GENERIC,0)
    except pywintypes.error as exc:
        assert exc.winerror == 1168
