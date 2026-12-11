"""Remove the disposable app credential even if the UI test stops early."""
import pywintypes
import win32cred

VAULT = "PDFTranslator/OpenAI"
TARGETS = (VAULT, "operator@" + VAULT)


def present(target):
    try:
        win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)
        return True
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise
        return False


def empty_vault():
    return not any(present(target) for target in TARGETS)


def clear_vault():
    for target in TARGETS:
        if present(target):
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
    assert empty_vault()
    print("Windows test credential absent", flush=True)


if __name__ == "__main__":
    clear_vault()
