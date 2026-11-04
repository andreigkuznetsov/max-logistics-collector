"""Private NTFS backup directories: current process SID and SYSTEM only."""
import ctypes
from ctypes import wintypes as w
from pathlib import Path
import stat

class PrivateDirectoryError(RuntimeError):
    pass

class _SA(ctypes.Structure):
    _fields_ = [('length', w.DWORD), ('descriptor', ctypes.c_void_p), ('inherit', w.BOOL)]

def _apis():
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    a = ctypes.WinDLL('advapi32', use_last_error=True)
    signatures = {
        'OpenProcessToken': ([w.HANDLE,w.DWORD,ctypes.POINTER(w.HANDLE)],w.BOOL),
        'GetTokenInformation': ([w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD)],w.BOOL),
        'ConvertSidToStringSidW': ([ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p)],w.BOOL),
        'ConvertStringSecurityDescriptorToSecurityDescriptorW': ([w.LPCWSTR,w.DWORD,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(w.DWORD)],w.BOOL),
        'GetFileSecurityW': ([w.LPCWSTR,w.DWORD,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD)],w.BOOL),
        'GetSecurityDescriptorDacl': ([ctypes.c_void_p,ctypes.POINTER(w.BOOL),ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(w.BOOL)],w.BOOL),
        'GetAce': ([ctypes.c_void_p,w.DWORD,ctypes.POINTER(ctypes.c_void_p)],w.BOOL),
    }
    for name,(args,result) in signatures.items():
        f=getattr(a,name); f.argtypes=args; f.restype=result
    k.GetCurrentProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.LocalFree.argtypes=[ctypes.c_void_p]; k.LocalFree.restype=ctypes.c_void_p
    k.CreateDirectoryW.argtypes=[w.LPCWSTR,ctypes.POINTER(_SA)]; k.CreateDirectoryW.restype=w.BOOL
    return k,a

def _sid(k,a,pointer):
    out=ctypes.c_void_p()
    if not a.ConvertSidToStringSidW(pointer,ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try: return ctypes.wstring_at(out)
    finally: k.LocalFree(out)

def current_sid():
    k,a=_apis(); token=w.HANDLE()
    if not a.OpenProcessToken(k.GetCurrentProcess(),8,ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size=w.DWORD(); a.GetTokenInformation(token,1,None,0,ctypes.byref(size))
        buf=ctypes.create_string_buffer(size.value)
        if not a.GetTokenInformation(token,1,buf,size,ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return _sid(k,a,ctypes.c_void_p.from_buffer(buf).value)
    finally: k.CloseHandle(token)

def check_private(path):
    path=Path(path)
    if path.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise PrivateDirectoryError('Backup links are not supported')
    k,a=_apis(); needed=w.DWORD()
    a.GetFileSecurityW(str(path),4,None,0,ctypes.byref(needed))
    buf=ctypes.create_string_buffer(needed.value)
    if not a.GetFileSecurityW(str(path),4,buf,needed,ctypes.byref(needed)):
        raise ctypes.WinError(ctypes.get_last_error())
    present,default=w.BOOL(),w.BOOL(); acl=ctypes.c_void_p()
    if not a.GetSecurityDescriptorDacl(buf,ctypes.byref(present),ctypes.byref(acl),ctypes.byref(default)) or not present or not acl.value:
        raise PrivateDirectoryError('Private backup ACL is required')
    count=ctypes.c_ushort.from_address(acl.value+4).value
    allowed={current_sid(),'S-1-5-18'}; found=set()
    for index in range(count):
        ace=ctypes.c_void_p()
        if not a.GetAce(acl,index,ctypes.byref(ace)):
            raise ctypes.WinError(ctypes.get_last_error())
        kind=ctypes.c_ubyte.from_address(ace.value).value
        mask=ctypes.c_uint32.from_address(ace.value+4).value
        sid=_sid(k,a,ace.value+8) if kind==0 else None
        if kind!=0 or sid not in allowed or mask!=0x1f01ff:
            raise PrivateDirectoryError('Unexpected backup ACL')
        found.add(sid)
    if found!=allowed:
        raise PrivateDirectoryError('Incomplete backup ACL')

def private_directory(path, *, exclusive=False):
    path=Path(path); k,a=_apis(); descriptor=ctypes.c_void_p()
    sddl=f'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{current_sid()})'
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl,1,ctypes.byref(descriptor),None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        sa=_SA(ctypes.sizeof(_SA),descriptor,False)
        if not k.CreateDirectoryW(str(path),ctypes.byref(sa)):
            error=ctypes.get_last_error()
            if error!=183 or exclusive: raise ctypes.WinError(error)
        if not path.is_dir(): raise PrivateDirectoryError('Backup directory required')
        check_private(path)
    finally: k.LocalFree(descriptor)
