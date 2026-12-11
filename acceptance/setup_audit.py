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

from vault_cleanup import VAULT
INSTALL = Path(os.environ["RUNNER_TEMP"]) / "dtf-install"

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

def enter_first_key(proc, key):
    hwnd = wait_window(proc, "Tilslut OpenAI", 60)
    time.sleep(1.5)
    wrapper = Desktop(backend="win32").window(handle=hwnd).wrapper_object()
    wrapper.set_focus()
    assert win32gui.GetForegroundWindow() == hwnd
    print("New profile is at the native key screen", flush=True)
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(key, win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        assert win32gui.GetForegroundWindow() == hwnd
        send_keys("^v{ENTER}", pause=.15)
        time.sleep(.45)
    finally:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
        finally:
            win32clipboard.CloseClipboard()
    try:
        settings = wait_window(proc, "Indstillinger", 45)
    except RuntimeError:
        if win32gui.IsWindow(hwnd):
            status = re.search(r"HTTP\s*([0-9]{3})", screen_text(hwnd))
            if status:
                print("Validation returned HTTP", status.group(1), flush=True)
        raise
    saved = win32cred.CredRead(VAULT, win32cred.CRED_TYPE_GENERIC)
    assert saved["UserName"] == "operator"
    value = saved["CredentialBlob"]
    if isinstance(value, bytes):
        value = value.decode("utf-16-le")
    if value.rstrip(chr(0)) != key:
        raise RuntimeError("The application's saved value did not match the entry")
    print("OpenAI accepted the key. Windows vault readback verified.", flush=True)
    time.sleep(1.2)
    ui = Desktop(backend="win32").window(handle=settings).wrapper_object()
    ui.set_focus()
    assert win32gui.GetForegroundWindow() == settings
    from pywinauto import mouse
    left, top, right, bottom = win32gui.GetWindowRect(settings)
    image = screenshot(settings)
    # Locate the green primary button in the rendered footer, including the
    # actual Windows title bar and frame in the coordinate system.
    colors = {(183,239,206), (200,245,218), (156,219,181)}
    pixels = [(x,y) for y in range(image.height-90, image.height)
              for x in range(image.width//2, image.width)
              if image.getpixel((x,y)) in colors]
    if len(pixels) < 400:
        raise RuntimeError("The settings primary action was not visible")
    xs,ys = zip(*pixels)
    center = (left + (min(xs)+max(xs))//2, top + (min(ys)+max(ys))//2)
    target = win32gui.WindowFromPoint(center)
    assert win32process.GetWindowThreadProcessId(target)[1] == proc.pid
    print("Found the primary action on the saved key screen", len(pixels), flush=True)
    mouse.click(button="left", coords=center)
    time.sleep(1.2)
    if win32gui.GetWindowText(settings) == "Indstillinger":
        # Drive the actual button directly if the runner has no interactive pointer.
        x, y = win32gui.ScreenToClient(target, center)
        point = win32api.MAKELONG(x, y)
        win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, point)
        time.sleep(.15)
        win32gui.PostMessage(target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, point)
        time.sleep(.15)
        win32gui.PostMessage(target, win32con.WM_LBUTTONUP, 0, point)
        time.sleep(1.5)
    opened = win32gui.GetWindowText(settings) == "DTF Oversætter"
    print("Native primary button transitioned to the launcher:", opened, flush=True)
    if not opened and win32gui.GetWindowText(settings) == "Indstillinger":
        # Closing native settings is also a supported way to enter the workspace.
        win32gui.PostMessage(settings, win32con.WM_CLOSE, 0, 0)
        time.sleep(1.5)
    return opened
