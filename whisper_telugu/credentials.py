import getpass
import os
import ctypes
from ctypes import wintypes
from pathlib import Path

KEY_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WhisperVoiceAssistant" / "gemini-key.dpapi"


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data, protect):
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is required for encrypted key storage.")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    function = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        kernel.LocalFree(output.data)


def gemini_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key or not KEY_FILE.is_file():
        return key
    return dpapi(KEY_FILE.read_bytes(), False).decode("utf-8").strip()


def save_key(key):
    if not key.strip():
        raise ValueError("Empty key")
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_bytes(dpapi(key.strip().encode("utf-8"), True))


if __name__ == "__main__":
    save_key(getpass.getpass("Gemini API key: "))
    print("Key saved for this Windows account.")
