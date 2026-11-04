"""Keep heavy CPU work off the unstable performance cores of the analysis PC (13th/14th-gen Intel i9).

Only i9 parts with 8 P-cores + 16 E-cores (32 logical CPUs, P-cores first) are pinned to the E-cores; other PCs are
left alone. BIBI_ALL_CORES=1 turns the pinning off.
"""
import ctypes
import os
import re
import sys

E_CORE_MASK = 0xFFFF0000  # i9-14900KF: 8 P-cores x 2 threads = CPUs 0-15, 16 E-cores = CPUs 16-31


def cpu_name():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            return winreg.QueryValueEx(key, 'ProcessorNameString')[0]
    except OSError:
        return ''


def pin_to_efficiency_cores():
    """Call early; the process mask also covers threads started before it. Returns True if pinned."""
    if (sys.platform != 'win32' or os.environ.get('BIBI_ALL_CORES') == '1' or os.cpu_count() != 32
            or not re.search(r'i9-1[34]900', cpu_name())):
        return False
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    ok = kernel32.SetProcessAffinityMask(kernel32.GetCurrentProcess(), E_CORE_MASK)
    if ok:
        # 16 E-cores: keep numba/BLAS pools inside them
        for name in ('NUMBA_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'RAYON_NUM_THREADS'):
            os.environ.setdefault(name, '8')
    use_own_numba_cache()
    return bool(ok)


def use_own_numba_cache():
    """A numba cache of our own (not the one inside site-packages), on a short path: numba cache file names are
    long and Windows caps paths at 260 characters."""
    path = os.path.join(os.path.expanduser('~'), '.bibi-numba')
    os.makedirs(path, exist_ok=True)
    os.environ.setdefault('NUMBA_CACHE_DIR', path)
