"""moodreel 桥接层。复用其测量能力（origin 判型 / dossier / compare / diff）。

moodreel 是可选依赖：找不到就退回内置检测器，不报错、不阻塞。
处理已知坑：PYTHONPATH、无 __main__、ffmpeg<5.1 挂 shim、执行位丢失。
"""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHIM_DIR = os.path.join(os.path.dirname(HERE), "scripts", "ffmpeg-shim")


def find_repo(given=None):
    cands = []
    if given:
        cands.append(given)
    if os.environ.get("MOODREEL_HOME"):
        cands.append(os.environ["MOODREEL_HOME"])
    cands += [os.path.expanduser("~/moodreel"),
              "/home/user/Doubao/chats/38457920706054146/ref-tools/moodreel",
              r"E:\个人AI知识库\tools\moodreel"]
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "moodreel")):
            return os.path.abspath(c)
    return None


def _ffmpeg_major():
    exe = shutil.which("ffmpeg")
    if not exe:
        return 0
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=15).stdout
        return int(out.splitlines()[0].split(" version ")[1].split()[0].split(".")[0])
    except Exception:
        return 0


def _env(repo):
    env = os.environ.copy()
    env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
    shim = os.path.join(SHIM_DIR, "ffmpeg")
    if os.name != "nt" and os.path.isfile(shim):
        if not os.access(shim, os.X_OK):
            try:
                os.chmod(shim, 0o755)
            except OSError:
                pass
        if _ffmpeg_major() < 5 and os.access(shim, os.X_OK):
            env["PATH"] = SHIM_DIR + os.pathsep + env.get("PATH", "")
    return env


def run_moodreel(repo, args, timeout=1800):
    code = ("import sys; sys.argv = ['moodreel'] + sys.argv[1:]; "
            "from moodreel.cli import main; main()")
    cmd = [sys.executable, "-c", code] + args
    try:
        return subprocess.run(cmd, cwd=repo, env=_env(repo),
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def origin_shots(repo, video, out_dir, timeout=1800):
    """跑 moodreel origin，成功返回 origin.json 路径，失败返回 None。"""
    os.makedirs(out_dir, exist_ok=True)
    r = run_moodreel(repo, ["origin", video, "--out", out_dir], timeout)
    path = os.path.join(out_dir, "origin.json")
    if r is not None and r.returncode == 0 and os.path.isfile(path):
        return path
    return None