"""Operate the released Windows setup window as a user would, with disposable input."""
import ctypes
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time

from pywinauto import Desktop
from pywinauto.keyboard import send_keys
import win32clipboard
import pywintypes
import win32api
import win32con
import win32cred
import win32gui
import win32process
import win32ui
from PIL import Image, ImageOps

from acceptance import INSTALL, OUT, VAULT, install

def wait_window(proc, title, timeout=40):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        found = []
        def visit(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == proc.pid
                    and win32gui.GetWindowText(hwnd) == title):
                found.append(hwnd)
        win32gui.EnumWindows(visit, None)
        if found:
            return found[0]
        if proc.poll() is not None:
            raise RuntimeError("Installer's app closed unexpectedly")
        time.sleep(.25)
    raise RuntimeError("Expected first-run native window did not appear")

def screenshot(hwnd, mode=2):
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width, height = right-left, bottom-top
    dc = win32gui.GetWindowDC(hwnd)
    parent = win32ui.CreateDCFromHandle(dc)
    mem = parent.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(parent, width, height)
    old = mem.SelectObject(bmp)
    try:
        if ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), mode) != 1:
            raise RuntimeError("Could not read the app window")
        return Image.frombytes("RGB", (width, height), bmp.GetBitmapBits(True), "raw", "BGRX")
    finally:
        mem.SelectObject(old)
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        win32gui.ReleaseDC(hwnd, dc)

def screen_text(hwnd):
    image = screenshot(hwnd)
    ocr = next(INSTALL.rglob("tesseract.exe"))
    pixels = ImageOps.autocontrast(ImageOps.grayscale(image)).resize((image.width*2,image.height*2))
    buf=io.BytesIO(); pixels.save(buf,format="PNG")
    return subprocess.check_output([str(ocr),"stdin","stdout","--tessdata-dir",str(ocr.parent/"tessdata"),"-l","eng","--psm","11"],input=buf.getvalue(),stderr=subprocess.DEVNULL).decode("utf-8","replace")

def send_to_focused(hwnd, text):
    # The setup form focuses its masked entry on creation.
    thread,_ = win32process.GetWindowThreadProcessId(hwnd)
    class GuiInfo(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint),("flags",ctypes.c_uint)] + [(n,ctypes.c_void_p) for n in ("active","focus","capture","menu","move","caret")] + [("bounds",ctypes.c_long*4)]
    info=GuiInfo(); info.size=ctypes.sizeof(info)
    ctypes.windll.user32.GetGUIThreadInfo(thread,ctypes.byref(info))
    target=info.focus or hwnd
    for char in text:
        win32gui.PostMessage(target,win32con.WM_CHAR,ord(char),1)
    time.sleep(.2)
    win32gui.PostMessage(target,win32con.WM_KEYDOWN,win32con.VK_RETURN,0x001c0001)
    win32gui.PostMessage(target,win32con.WM_KEYUP,win32con.VK_RETURN,0xc01c0001)

def check():
    build=install(); OUT.mkdir(exist_ok=True)
    proc=subprocess.Popen([str(INSTALL/"PDFTranslator.exe")])
    try:
        hwnd=wait_window(proc,"Tilslut OpenAI")
        time.sleep(1.5)
        wrapper=Desktop(backend="win32").window(handle=hwnd).wrapper_object()
        wrapper.set_focus()
        children=[]
        win32gui.EnumChildWindows(hwnd,lambda h,_:children.append((win32gui.GetClassName(h),win32gui.GetWindowRect(h))) or True,None)
        print("Form size, first child controls:", win32gui.GetWindowRect(hwnd),children[:10],flush=True)
        for mode in (0,2):
            screenshot(hwnd,mode).save(OUT/f"setup-before-{mode}.png")
        captured=wrapper.capture_as_image()
        if captured: captured.save(OUT/"setup-desktop-before.png")
        print("First-run text:",screen_text(hwnd)[:500],flush=True)
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText("sk-invalid-windows-audit",win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        send_keys("^v{ENTER}",pause=.15)
        until=time.monotonic()+25; last=""
        while time.monotonic()<until:
            last=screen_text(hwnd)
            if re.search(r'HTTP\s*401',last,re.I):
                break
            time.sleep(.8)
        screenshot(hwnd).save(OUT/"setup-result.png")
        captured=wrapper.capture_as_image()
        if captured: captured.save(OUT/"setup-desktop-result.png")
        assert re.search(r'HTTP\s*401',last,re.I), "Missing actionable response on first-run screen: "+last[:650]
        try:
            win32cred.CredRead(VAULT,win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as e:
            assert e.winerror==1168
        else:
            raise AssertionError("Rejected credential persisted")
        (OUT/"setup.json").write_text(json.dumps({**build,"first_run_form":True,"entered_in_app":True,"displayed_live_http":401,"rejected_key_absent":True,"paid_api_calls":0}))
    finally:
        if proc.poll() is None:
            subprocess.run(["taskkill","/pid",str(proc.pid),"/t","/f"],capture_output=True)

if __name__=="__main__":
    check()
