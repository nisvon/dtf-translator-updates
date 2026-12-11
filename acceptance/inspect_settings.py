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
win32cred.CredWrite({"Type":win32cred.CRED_TYPE_GENERIC,"TargetName":VAULT,
                     "CredentialBlob":"sk-offline-settings-ui","UserName":"operator",
                     "Persist":win32cred.CRED_PERSIST_LOCAL_MACHINE},0)
local_env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=9347")
proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")],env=local_env)
try:
    page=workspace(proc)
    page.click("#desktop-settings")
    hwnd=wait_window(proc,"Indstillinger",30)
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
finally:
    subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True)
    win32cred.CredDelete(VAULT,win32cred.CRED_TYPE_GENERIC,0)
