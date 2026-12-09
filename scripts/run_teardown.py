#!/usr/bin/env python3
"""
run_teardown.py — 一条命令把整条拆解链路跑完，能断点续跑，能多条并行。

把六条命令、五个坑（PYTHONPATH、没有 __main__、ffmpeg 版本、切点重算、shim 丢执行位）
都收进这一个入口。

用法：
    # 一条
    python3 run_teardown.py 片.mp4 --out 项目目录

    # 多条并行，每条一个子目录
    python3 run_teardown.py 片1.mp4 片2.mp4 片3.mp4 --out 总目录 --jobs 3

    # 其他开关
    --moodreel ~/moodreel   指定仓库位置
    --force                 全部重跑
    --skip-dossier          只出切点和判型
    --active-threshold 3    活跃段判得更严（默认 2.0）

单条跑完在 out 目录里得到：
    probe.json        全片数表（切点、静止占比、运动面积）
    shots_all.json    全部分段，moodreel --shots 格式
    shots_active.json 只留有动作的段
    origin/           origin.json + ORIGIN.md + 每镜条带图
    origin/shots.json 由 origin 转出的标准分段，后面全部引用它
    dossier/          活跃段的逐镜档案（关键帧、运动箭头、人话结论）
    INDEX.md          一页汇总，先看这个

已存在的产物会跳过，所以改完一处再跑一次，只补缺的那步。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
SHIM_DIR = os.path.join(HERE, "ffmpeg-shim")


def log(msg):
    print("[teardown] " + msg, flush=True)


def ffmpeg_short():
    """ffmpeg 主版本号，低于 5 就要挂 shim。拿不到就返回 0（挂上更安全）。"""
    exe = shutil.which("ffmpeg")
    if not exe:
        return 0
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True).stdout
        first = out.splitlines()[0]
        ver = first.split(" version ")[1].split()[0]
        return int(ver.split(".")[0])
    except Exception:
        return 0


def moodreel_env(repo):
    env = os.environ.copy()
    env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
    shim = os.path.join(SHIM_DIR, "ffmpeg")
    if os.name != "nt" and os.path.isfile(shim):
        # 从别处同步过来的文件往往丢了执行位，PATH 里就找不到它
        if not os.access(shim, os.X_OK):
            try:
                os.chmod(shim, 0o755)
            except Exception:
                pass
        if ffmpeg_short() < 5 and os.access(shim, os.X_OK):
            env["PATH"] = SHIM_DIR + os.pathsep + env.get("PATH", "")
    return env


def run_moodreel(repo, args):
    code = ("import sys; sys.argv = ['moodreel'] + sys.argv[1:]; "
            "from moodreel.cli import main; main()")
    cmd = [sys.executable, "-c", code] + args
    return subprocess.run(cmd, cwd=repo, env=moodreel_env(repo), timeout=3600)


def find_repo(given):
    """按 参数 > 环境变量 > 常见位置 找 moodreel 仓库。"""
    cands = []
    if given:
        cands.append(given)
    if os.environ.get("MOODREEL_HOME"):
        cands.append(os.environ["MOODREEL_HOME"])
    cands += [
        os.path.expanduser("~/moodreel"),
        "/home/user/Doubao/chats/38457920706054146/ref-tools/moodreel",
        r"E:\个人AI知识库\tools\moodreel",
    ]
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "moodreel")):
            return os.path.abspath(c)
    return None


def run_one(video, out, args, repo, tag=""):
    """跑一条片子的全流程。返回 (成功标志, 耗时)。"""
    t_start = time.time()
    p = (tag + " ") if tag else ""
    os.makedirs(out, exist_ok=True)

    probe_json = os.path.join(out, "probe.json")

    # ---- 1 粗扫：出数表和两套分段 ----
    if args.force or not os.path.isfile(probe_json):
        log("%s1/4 粗扫全片…" % p)
        r = subprocess.run([
            sys.executable, os.path.join(HERE, "probe_video.py"), video,
            "--json", probe_json,
            "--shots-out", os.path.join(out, "shots_all.json"),
            "--active-out", os.path.join(out, "shots_active.json"),
            "--active-threshold", str(args.active_threshold),
        ], timeout=3600)
        if r.returncode != 0:
            log("%s粗扫失败，放弃这条" % p)
            return False, time.time() - t_start
    else:
        log("%s1/4 粗扫已有结果，跳过" % p)

    # ---- 2 判型：origin 定切点 ----
    origin_dir = os.path.join(out, "origin")
    origin_json = os.path.join(origin_dir, "origin.json")
    use_mr = repo is not None
    if args.skip_origin:
        log("%s2/4 跳过 origin" % p)
        use_mr = False
    elif repo is None:
        log("%s2/4 找不到 moodreel 仓库，跳过 origin（可用 --moodreel 指定）" % p)
        use_mr = False
    elif args.force or not os.path.isfile(origin_json):
        log("%s2/4 origin 逐镜判型…" % p)
        r = run_moodreel(repo, ["origin", video, "--out", origin_dir])
        if r.returncode != 0:
            log("%sorigin 失败，后面两步跳过" % p)
            use_mr = False
    else:
        log("%s2/4 origin 已有结果，跳过" % p)

    # ---- 3 切点转标准分段 ----
    shots_std = os.path.join(origin_dir, "shots.json")
    if use_mr:
        if args.force or not os.path.isfile(shots_std):
            log("%s3/4 切点转标准分段…" % p)
            # P0 修复：以前 check=False 会把转换失败吞掉，下游拿到旧表/空表。
            r = subprocess.run([
                sys.executable, os.path.join(HERE, "shots_from_origin.py"),
                origin_json, "--out", shots_std,
            ], timeout=120)
            if r.returncode != 0 or not os.path.isfile(shots_std):
                log("%s切点转换失败，后续精扫跳过（保留粗扫产物）" % p)
                use_mr = False
        else:
            log("%s3/4 分段文件已存在，跳过" % p)

    # ---- 4 精扫：只跑有动作的段 ----
    dossier_dir = os.path.join(out, "dossier")
    if args.skip_dossier or not use_mr:
        log("%s4/4 跳过 dossier" % p)
    elif args.force or not os.path.isfile(os.path.join(dossier_dir, "DOSSIER.md")):
        log("%s4/4 只对活跃段跑 dossier…" % p)
        run_moodreel(repo, ["dossier", video, "--shots",
                            os.path.join(out, "shots_active.json"), "--out", dossier_dir])
    else:
        log("%s4/4 dossier 已有结果，跳过" % p)

    write_index(out, video)
    return True, time.time() - t_start


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="+", help="一个或多个视频")
    ap.add_argument("--out", required=True,
                    help="单条时是产物目录；多条时是总目录，每条一个子目录")
    ap.add_argument("--jobs", type=int, default=1, help="同时跑几条，默认 1")
    ap.add_argument("--moodreel", help="moodreel 仓库路径；不给就自动找")
    ap.add_argument("--force", action="store_true", help="忽略已有产物，全部重跑")
    ap.add_argument("--skip-origin", action="store_true")
    ap.add_argument("--skip-dossier", action="store_true")
    ap.add_argument("--active-threshold", type=float, default=2.0,
                    help="每帧变化 p90 超过它算有动作，默认 2.0")
    args = ap.parse_args()

    videos = [os.path.abspath(v) for v in args.video]
    missing = [v for v in videos if not os.path.isfile(v)]
    if missing:
        sys.exit("找不到视频：" + "，".join(missing))

    out_root = os.path.abspath(args.out)
    repo = find_repo(args.moodreel)
    if repo is None:
        log("没找到 moodreel 仓库，只出粗扫数表（可用 --moodreel 指定）")

    # 单条：产物直接落在 out 里。多条：每条一个子目录，避免互相覆盖。
    if len(videos) == 1:
        targets = [(videos[0], out_root, "")]
    else:
        targets = []
        for v in videos:
            stem = os.path.splitext(os.path.basename(v))[0]
            targets.append((v, os.path.join(out_root, stem), "[%s]" % stem))

    jobs = max(1, min(args.jobs, len(targets)))
    log("共 %d 条，并发 %d" % (len(targets), jobs))
    t0 = time.time()

    results = []
    if jobs == 1:
        for v, out, tag in targets:
            ok, sec = run_one(v, out, args, repo, tag)
            results.append((v, ok, sec))
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = {}
            for v, out, tag in targets:
                futs[pool.submit(run_one, v, out, args, repo, tag)] = v
            for f in as_completed(futs):
                v = futs[f]
                try:
                    ok, sec = f.result()
                except Exception as e:
                    log("%s 异常：%s" % (os.path.basename(v), e))
                    ok, sec = False, 0.0
                results.append((v, ok, sec))

    total = time.time() - t0
    print()
    log("全部结束，墙钟 %.1f 秒" % total)
    for v, ok, sec in results:
        log("  %s %s  %.1f 秒" % ("OK" if ok else "FAIL", os.path.basename(v), sec))
    if len(results) > 1:
        spent = sum(s for _, ok, s in results if ok)
        log("  串行本应约 %.1f 秒，并行实际 %.1f 秒，加速 %.2f 倍" % (
            spent, total, spent / total if total else 0))
    return 0 if all(ok for _, ok, _ in results) else 1


def write_index(out, video):
    """把散在各个文件里的关键数收成一页。"""
    lines = ["# 拆解总表", "", "源片：`%s`" % video, ""]

    p = os.path.join(out, "probe.json")
    if os.path.isfile(p):
        d = json.load(open(p, encoding="utf-8"))
        m = d["meta"]
        c = d["counts"]
        lines += [
            "## 硬参数", "",
            "- %dx%d，%.2f fps，%.2f 秒，%d 帧" % (
                m["width"], m["height"], m["fps"], m["duration"], c["decoded_frames"]),
            "- 切点 %d 个，共 %d 段" % (c["cuts"], c["segments"]),
            "- 全片最大帧差 %.1f，%s" % (
                c["max_diff"], "有硬切" if c["has_hard_cut"] else "没有硬切，全是渐变"),
            "",
            "## 分段（粗扫）", "",
            "标准镜头表以 `origin/shots.json` 为准（存在时）；下表是粗扫分段，仅供对照。", "",
            "| 段 | 起 | 止 | 秒 | 静止% | 每帧变化% | p90% | 段内峰值 | 有动作 |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        act = {tuple(x) for x in d.get("active_shots", [])}
        for i, s in enumerate(d["segments"], 1):
            key = (s["t0"], s["t1"], "S%03d" % i)
            lines.append("| %s | %.2f | %.2f | %.2f | %.1f | %.1f | %.1f | %.1f | %s |" % (
                key[2], s["t0"], s["t1"], s["seconds"], s["static_ratio"],
                s["motion_ratio"], s["motion_ratio_p90"], s["peak_diff"],
                "是" if key in act else ""))
        lines.append("")

    o = os.path.join(out, "origin", "origin.json")
    if os.path.isfile(o):
        d = json.load(open(o, encoding="utf-8"))
        lines += ["## 逐镜判型", "", "| 镜 | 起 | 止 | 类型 | 做法 |", "|---|---|---|---|---|"]
        for i, s in enumerate(d.get("shots", []), 1):
            lines.append("| %s | %.2f | %.2f | %s | %s |" % (
                s.get("name") or "S%03d" % i, s["t0"], s["t1"],
                s.get("kind", ""), s.get("route", "")))
        lines.append("")

    ds = os.path.join(out, "dossier", "DOSSIER.md")
    if os.path.isfile(ds):
        lines += ["## 逐镜档案", "", "见 `dossier/DOSSIER.md`，每镜带关键帧、运动箭头、速度与缓动结论。", ""]
    else:
        lines += ["## 逐镜档案", "", "还没跑 dossier。", ""]

    with open(os.path.join(out, "INDEX.md"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
