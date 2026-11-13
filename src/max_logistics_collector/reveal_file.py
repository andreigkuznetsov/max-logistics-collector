"""Select an existing saved file in Explorer; never execute the document."""
import ctypes
import os
from pathlib import Path


def reveal_file(path):
    if os.name!='nt':raise OSError('Выделение файла поддерживается только в Windows.')
    path=Path(path).resolve(strict=True)
    if not path.is_file():raise OSError('Сохранённая книга не найдена.')
    ole=ctypes.WinDLL('ole32');shell=ctypes.WinDLL('shell32')
    ole.CoInitializeEx.argtypes=(ctypes.c_void_p,ctypes.c_uint32);ole.CoInitializeEx.restype=ctypes.c_long
    ole.CoUninitialize.argtypes=();ole.CoUninitialize.restype=None
    ole.CoTaskMemFree.argtypes=(ctypes.c_void_p,);ole.CoTaskMemFree.restype=None
    shell.SHParseDisplayName.argtypes=(ctypes.c_wchar_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p),ctypes.c_uint32,ctypes.c_void_p)
    shell.SHParseDisplayName.restype=ctypes.c_long
    shell.SHOpenFolderAndSelectItems.argtypes=(ctypes.c_void_p,ctypes.c_uint,ctypes.c_void_p,ctypes.c_uint32)
    shell.SHOpenFolderAndSelectItems.restype=ctypes.c_long
    initialized=ole.CoInitializeEx(None,2)  # This operation runs in its own STA worker.
    if initialized<0:raise OSError('Не удалось подготовить Проводник.')
    pidl=ctypes.c_void_p()
    try:
        if shell.SHParseDisplayName(str(path),None,ctypes.byref(pidl),0,None)<0 or not pidl.value:
            raise OSError('Не удалось найти сохранённую книгу в Проводнике.')
        # cidl=0 means select this exact item in its parent folder; no ShellExecute.
        if shell.SHOpenFolderAndSelectItems(pidl,0,None,0)<0:
            raise OSError('Не удалось открыть папку и выделить книгу.')
    finally:
        if pidl.value:ole.CoTaskMemFree(pidl)
        ole.CoUninitialize()
