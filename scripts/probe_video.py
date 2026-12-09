#!/usr/bin/env python3
"""
probe_video.py — 一条命令量出一条片子的切点、静止占比、运动面积。

不依赖 moodreel，专治 4GB 机器跑 measure 被 OOM 的问题。逐帧流式解码，
内存只跟单帧大小有关，跟片子长度无关。

用法：
    python3 probe_video.py reference.mp4
    python3 probe_video.py reference.mp4 --json 测量.json
    python3 probe_video.py reference.mp4 --window 2          # 按固定 2 秒切段
    python3 probe_video.py reference.mp4 --cut-threshold 25  # 调切点灵敏度
    python3 probe_video.py reference.mp4 --shots-out 全量分段.json --active-out 活跃段.json
        # 顺带写出 moodreel 的 --shots 格式，后面每一层共用这套分段，不用重算

口径（必须和报告里写的一致，别换）：
    帧差     相邻两帧降采样灰度图的逐像素平均绝对差，0-255 尺度。硬切通常 100 以上。
    静止帧   帧差小于 --static-threshold（默认 1.0）的帧。
    运动面积 每个像素在整段内的时间标准差大于 --motion-threshold（默认 8）的面积占比。
             看的是"这一块在不在变"，不是"整帧平均变了多少"，所以人只占两成面积也不会被稀释。
    段内峰值 段内帧差的最大值。用来判断段里有没有偷偷硬切。
"""

import argparse
import json
import os
import subprocess
import sys

import numpy as np


def ffprobe(path):
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames,duration,codec_name",
        "-of", "json", path,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit("ffprobe 失败: " + out.stderr.strip())
    st = json.loads(out.stdout)["streams"][0]
    num, den = st["r_frame_rate"].split("/")
    fps = float(num) / float(den)
    frames = st.get("nb_frames")
    frames = int(frames) if frames and frames.isdigit() else None
    return {
        "file": os.path.basename(path),
        "width": st["width"],
        "height": st["height"],
        "fps": round(fps, 3),
        "frames": frames,
        "duration": round(float(st.get("duration") or 0), 3),
        "codec": st.get("codec_name"),
    }


def decode_gray(path, w, h):
    cmd = [
        "ffmpeg", "-v", "error", "-i", path,
        "-vf", "scale=%d:%d:flags=area" % (w, h),
        "-pix_fmt", "gray", "-f", "rawvideo", "-",
    ]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=w * h * 8)
    size = w * h
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, dtype=np.uint8).astype(np.float32)
    finally:
        p.stdout.close()
        p.wait()


def close_segment(seg, dark_ratio_th=None):
    """用累计的 sum / sumsq 结算一段的像素级统计。"""
    n = seg["n"]
    if n == 0:
        return None
    mean = seg["sum"] / n
    var = seg["ss"] / n - mean * mean
    np.clip(var, 0, None, out=var)
    std = np.sqrt(var)
    area_changed = float((std > seg["motion_th"]).mean() * 100)
    chg = np.asarray(seg["chg"], dtype=np.float32)
    dfs = np.asarray(seg["dfs"], dtype=np.float32)
    res = {
        "t0": round(seg["f0"] / seg["fps"], 3),
        "t1": round((seg["f1"] + 1) / seg["fps"], 3),
        "f0": seg["f0"],
        "f1": seg["f1"],
        "frames": n,
        "seconds": round(n / seg["fps"], 3),
        "peak_diff": round(float(dfs.max()), 2) if dfs.size else 0.0,
        "median_diff": round(float(np.median(dfs)), 3) if dfs.size else 0.0,
        "static_ratio": round(float((dfs < seg["static_th"]).mean() * 100), 1) if dfs.size else 100.0,
        "motion_ratio": round(float(np.median(chg)), 1) if chg.size else 0.0,
        "motion_ratio_p90": round(float(np.percentile(chg, 90)), 1) if chg.size else 0.0,
        "motion_ratio_max": round(float(chg.max()), 1) if chg.size else 0.0,
        "area_changed": round(area_changed, 1),
        "peak_std": round(float(std.max()), 1),
    }
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--json", help="把结果写到这个文件")
    ap.add_argument("--window", type=float, default=0, help="按固定秒数切段，0 表示按检测到的切点切")
    ap.add_argument("--cut-threshold", type=float, default=40.0,
                    help="帧差超过它就算切点，默认 40。硬切通常 100 以上，渐变叠化 20-30")
    ap.add_argument("--min-seg", type=int, default=15,
                    help="最短段帧数，比它短的切点会被忽略，默认 15")
    ap.add_argument("--static-threshold", type=float, default=1.0, help="帧差低于它算静止帧，默认 1.0")
    ap.add_argument("--motion-threshold", type=float, default=8.0, help="像素时间标准差超过它算在动，默认 8")
    ap.add_argument("--pixel-change", type=float, default=6.0,
                    help="单帧里像素灰度跳变超过它算这一块变了，默认 6")
    ap.add_argument("--width", type=int, default=320, help="降采样宽度，默认 320")
    ap.add_argument("--shots-out", help="把全部分段写成 moodreel 的 --shots 格式 JSON")
    ap.add_argument("--active-out", help="只把「有动作」的分段写成 --shots 格式 JSON，给精扫用")
    ap.add_argument("--active-threshold", type=float, default=2.0,
                    help="每帧变化%% 超过它算有动作，默认 2.0")
    ap.add_argument("--time-source", choices=["auto", "pts", "frame_rate"], default="auto",
                    help="时间戳来源：pts=真实帧时间戳（VFR 正确）；frame_rate=帧率推算（旧行为）。"
                         "auto 优先 pts，拿不到再退回帧率并标注")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    meta = ffprobe(args.video)

    # P0 修复（VRA 2.0 §5.2）：VFR 视频不能用 r_frame_rate 推每帧时间。
    # 优先取真实 PTS；拿不到才退回帧率推算，并在结果里标明 time_source。
    times = None
    time_source = "frame_rate"
    if args.time_source in ("auto", "pts"):
        try:
            pr = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", args.video],
                capture_output=True, text=True, timeout=600)
            fr = json.loads(pr.stdout).get("frames") or []
            ts = [float(f["best_effort_timestamp_time"]) for f in fr
                  if f.get("best_effort_timestamp_time") not in (None, "N/A")]
            if len(ts) >= 2:
                times = ts
                time_source = "pts"
        except Exception:
            if args.time_source == "pts":
                sys.exit("拿不到真实 PTS；改用 --time-source frame_rate 或检查文件")
    w = args.width
    h = max(2, int(round(meta["height"] / meta["width"] * w / 2.0)) * 2)

    segs = []
    cur = None

    def new_seg(f0):
        return {
            "f0": f0, "f1": f0, "n": 0,
            "sum": np.zeros(w * h, dtype=np.float64),
            "ss": np.zeros(w * h, dtype=np.float64),
            "dfs": [], "chg": [], "fps": meta["fps"],
            "motion_th": args.motion_threshold,
            "static_th": args.static_threshold,
        }

    prev = None
    idx = 0
    win_frames = int(round(args.window * meta["fps"])) if args.window > 0 else 0
    last_boundary = 0
    all_diffs = []

    for f in decode_gray(args.video, w, h):
        if cur is None:
            cur = new_seg(idx)

        cut = False
        if prev is not None:
            absdiff = np.abs(f - prev)
            d = float(absdiff.mean())
            all_diffs.append(d)
            change_ratio = float((absdiff > args.pixel_change).mean() * 100)
            if win_frames:
                cut = (idx - last_boundary) >= win_frames
                if not cut:
                    cur["dfs"].append(d)
                    cur["chg"].append(change_ratio)
            else:
                cut = d >= args.cut_threshold and (idx - last_boundary) >= args.min_seg
                if not cut:
                    cur["dfs"].append(d)
                    cur["chg"].append(change_ratio)
        if cut:
            cur["f1"] = idx - 1
            seg = close_segment(cur)
            if seg:
                segs.append(seg)
            cur = new_seg(idx)
            last_boundary = idx

        cur["sum"] += f.astype(np.float64)
        cur["ss"] += np.square(f.astype(np.float64))
        cur["n"] += 1
        cur["f1"] = idx
        prev = f
        idx += 1

    if cur is not None and cur["n"]:
        seg = close_segment(cur)
        if seg:
            segs.append(seg)

    total = idx
    # 用真实时间戳重算每段的起止秒（帧号只作辅助索引）
    if times:
        for s in segs:
            if s["f0"] < len(times):
                s["t0"] = round(times[s["f0"]], 3)
            end_i = s["f1"] + 1
            s["t1"] = round(times[end_i], 3) if end_i < len(times) else round(
                (meta["duration"] or (times[-1] if times else 0)), 3)
            s["seconds"] = round(s["t1"] - s["t0"], 3)
    diffs = np.asarray(all_diffs, dtype=np.float32) if all_diffs else np.zeros(1, dtype=np.float32)
    result = {
        "meta": meta,
        "time_source": time_source,
        "params": {
            "sample": "%dx%d" % (w, h),
            "cut_threshold": args.cut_threshold,
            "min_seg": args.min_seg,
            "static_threshold": args.static_threshold,
            "motion_threshold": args.motion_threshold,
            "window": args.window,
        },
        "counts": {
            "decoded_frames": total,
            "duration_by_frames": round(total / meta["fps"], 3) if meta["fps"] else None,
            "segments": len(segs),
            "cuts": max(0, len(segs) - 1),
            "max_diff": round(float(diffs.max()), 1),
            "p99_diff": round(float(np.percentile(diffs, 99)), 1),
            "has_hard_cut": bool(diffs.max() >= 100),
        },
        "segments": segs,
    }

    named = [[s["t0"], s["t1"], "S%03d" % (i + 1)] for i, s in enumerate(segs)]
    # 用 p90 而不是中位数判「这段有没有动作」：一段 300 帧里只有 30 帧在动，
    # 中位数会被 270 帧静止压成 0，p90 才反映得出峰值。
    active = [
        [s["t0"], s["t1"], "S%03d" % (i + 1)]
        for i, s in enumerate(segs) if s["motion_ratio_p90"] >= args.active_threshold
    ]
    result["shots"] = named
    result["active_shots"] = active
    result["params"]["active_threshold"] = args.active_threshold

    if args.shots_out:
        with open(args.shots_out, "w", encoding="utf-8") as fp:
            json.dump(named, fp, ensure_ascii=False)
    if args.active_out:
        with open(args.active_out, "w", encoding="utf-8") as fp:
            json.dump(active, fp, ensure_ascii=False)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fp:
            json.dump(result, fp, ensure_ascii=False, indent=1)

    if not args.quiet:
        m = meta
        print("%s  %dx%d  %.2ffps  %.1fs  %s帧" % (
            m["file"], m["width"], m["height"], m["fps"], m["duration"], total or "?"))
        print("切点 %d 个，共 %d 段（采样 %dx%d，切点阈值 %.0f，最短段 %d 帧）" % (
            len(segs) - 1, len(segs), w, h, args.cut_threshold, args.min_seg))
        print("全片最大帧差 %.1f，p99 %.1f，%s" % (
            float(diffs.max()), float(np.percentile(diffs, 99)),
            "有硬切" if diffs.max() >= 100 else "没有硬切，全是渐变"))
        print()
        print("%-8s %-8s %6s %7s %9s %9s %8s" % (
            "起(秒)", "止(秒)", "帧数", "静止%", "每帧变化%", "曾变过%", "段内峰值"))
        for s in segs:
            print("%-8.2f %-8.2f %6d %7.1f %9.1f %9.1f %8.1f" % (
                s["t0"], s["t1"], s["frames"], s["static_ratio"],
                s["motion_ratio"], s["area_changed"], s["peak_diff"]))
        print()
        print("看数须知：")
        print("  静止%%    帧差小于 %.1f 的帧比例，判「整段停没停」。" % args.static_threshold)
        print("  每帧变化% 单帧里变了多少面积的中位数，判「人物占多大面积在动」，这条最接近肉眼。")
        print("  曾变过%  整段里曾经变过的像素面积，段越长越容易高，别拿它当单帧运动量。")
        if args.shots_out or args.active_out:
            print()
            if args.shots_out:
                print("全量分段 %d 段 -> %s" % (len(named), args.shots_out))
            if args.active_out:
                print("有动作的段 %d 段（每帧变化 >= %.1f%%）-> %s" % (
                    len(active), args.active_threshold, args.active_out))
            print("下一步：把这两个文件传给 moodreel 的 --shots，别让它自己再算一遍切点。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
