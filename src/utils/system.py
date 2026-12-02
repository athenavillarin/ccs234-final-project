# os-level checks shared across modules
import ctypes
import os
import platform
import sys


# returns True when the app runs with admin/root rights
def is_admin():
    try:
        # windows exposes this through shell32
        if platform.system() == "Windows":
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        # unix-like systems use effective user id 0 for root
        return os.geteuid() == 0
    except (AttributeError, OSError):
        return False


# on windows, relaunches this process elevated through a uac prompt so the admin device
# controls work without starting the terminal "as administrator". returns True when an
# elevated copy was started and this process should exit; False when already elevated,
# not on windows, or the user declined the prompt (the app then runs without enforcement).
def relaunch_as_admin():
    if platform.system() != "Windows" or is_admin():
        return False
    script = os.path.abspath(sys.argv[0])
    workdir = os.path.dirname(os.path.dirname(script))
    params = " ".join(f'"{arg}"' for arg in [script, *sys.argv[1:]])
    try:
        # "runas" asks windows to start python elevated; SW_SHOWNORMAL = 1
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, workdir, 1)
    except (AttributeError, OSError):
        return False
    # ShellExecuteW returns a value greater than 32 on success; a cancelled prompt is not
    return int(result) > 32
