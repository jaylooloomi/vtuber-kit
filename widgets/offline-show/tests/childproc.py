"""測試要開的伺服器與 control.py 子行程：測試不管怎麼結束，子行程都不會留在電腦上。

- 正常結束、測試失敗、setUpClass 中途失敗：由 addClassCleanup(stop, …) 關掉（setUpClass 失敗時 tearDownClass 不會執行）。
- 測試行程被強制結束：清理程式沒有機會跑。Windows 用 Job Object，測試行程一消失，系統就把子行程一起結束。
"""
import shutil
import subprocess
import sys

_job = None


def _kill_with_me(proc):
    """把子行程放進「這個測試行程消失就一起結束」的工作群組（只有 Windows；其他系統只靠 stop）。"""
    global _job
    import ctypes
    from ctypes import wintypes as W
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateJobObjectW.restype = W.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
    k.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
    k.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    if _job is None:
        class Basic(ctypes.Structure):
            _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('flags', W.DWORD), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t),
                        ('e', W.DWORD), ('f', ctypes.c_size_t), ('g', W.DWORD), ('h', W.DWORD)]

        class Ext(ctypes.Structure):
            _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('mem', ctypes.c_size_t * 4)]
        job, info = k.CreateJobObjectW(None, None), Ext()
        info.basic.flags = 0x2000   # KILL_ON_JOB_CLOSE：最後一個持有者（這個行程）消失就結束群組內的行程
        if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        _job = job                  # 故意不關：留到行程結束
    if not k.AssignProcessToJobObject(_job, int(proc._handle)) and proc.poll() is None:
        raise ctypes.WinError(ctypes.get_last_error())


def spawn(cmd, **kw):
    p = subprocess.Popen(cmd, **kw)
    if sys.platform == 'win32':
        try:
            _kill_with_me(p)
        except BaseException:
            p.kill()
            raise
    return p


def stop(proc, tmp=None):
    """關掉自己開的子行程；tmp 是這次測試自己建的暫存資料夾。"""
    if proc.stdin:            # server.py --stop-on-stdin-close：先請它收尾（紀錄寫完），再等它結束
        proc.stdin.close()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    for f in (proc.stdout, proc.stderr):
        if f:
            f.close()
    if tmp is not None:
        shutil.rmtree(tmp, ignore_errors=True)
