#!/usr/bin/env python3
"""
build_measure_stub.py — 只做 kit 需要的那五项测量，绕开 measure 的 OOM 环节。

moodreel measure 会跑六件事：palette、texture、layout、type、motion、rhythm，最后还有一遍全片 dossier。
在 4GB 机器上，motion（默认 640 宽）和后面那步会把进程撑爆，而五个 json 是最后才一起写的，
一崩全空。

但 `moodreel kit` 只读五项：palette、texture、layout、type、motion。rhythm 和 shots 它不读。

这个脚本就只算这五项，写法照抄 measure/run.py，另外把 motion 固定到 160 宽。
内存峰值两百多兆，二十秒的片三十秒内跑完。

用法：
    PYTHONPATH=<moodreel 仓库> python3 build_measure_stub.py <项目目录> [--width 160]

跑完项目里就有 measure/{palette,texture,layout,type,motion}.json，
接着 `moodreel kit <项目目录>` 就能写出可执行的风格令牌。
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--width", type=int, default=160, help="运动分析的降采样宽度，默认 160")
    args = ap.parse_args()

    try:
        from moodreel import sheet
        from moodreel.intake import samples
        from moodreel.measure import layout, palette, texture, typeset
        from moodreel.motion.extract import measure as measure_motion
    except ImportError:
        sys.exit("导入失败：把 PYTHONPATH 指到 moodreel 仓库根目录")

    project = Path(args.project)
    intake = json.loads((project / "intake.json").read_text())
    items = intake["refs"]
    (project / "measure").mkdir(exist_ok=True)

    t0 = time.time()

    # ---- 每片抽 4 帧（和 measure 一样） ----
    pictures = {it["id"]: samples(it, project) for it in items}
    flat = [(it["id"], p) for it in items for p in pictures[it["id"]]]
    print("[stub] %d 张采样帧  %.1fs" % (len(flat), time.time() - t0), flush=True)

    # ---- palette：先把扫描线填平，否则配色会被隔行压暗 ----
    tex = {it["id"]: [texture.texture(p) for p in pictures[it["id"]]] for it in items}
    scan = {}
    for rid, ts in tex.items():
        ps = [t["scanlines"]["period_px"] * max(p.shape[:2]) / texture.WORK
              for t, p in zip(ts, pictures[rid]) if t.get("scanlines")]
        scan[rid] = float(np.median(ps)) if len(ps) * 2 >= len(ts) else None

    pals = []
    for it in items:
        descd = [typeset.descan(p, scan[it["id"]]) if scan[it["id"]] else p for p in pictures[it["id"]]]
        pals.append(palette.image_palette(sheet.stack(descd)))

    openings = {}
    for it in items:
        if it["kind"] != "video":
            continue
        for f in [sheet.video_frames(str(project / it["file"]), [0.05])]:
            if f:
                openings[it["id"]] = palette.opening_ground(f[0])
    hint = next(((vid, h) for vid, h in openings.items() if h), None)
    pal = {**palette.pooled(pals, hint and hint[1]),
           "per_ref": {it["id"]: p for it, p in zip(items, pals)},
           "unity": intake.get("unity"),
           "ground_from": "opening frame of %s" % hint[0] if hint else "border"}
    ground = pal["roles"]["ground"]
    print("[stub] palette  %.1fs" % (time.time() - t0), flush=True)

    # ---- 带上 ground 重算纹理，再算版面、字号 ----
    tex_all = [texture.texture(p, ground) for _, p in flat]
    lay = [layout.layout(p, ground) for _, p in flat]
    lines = [typeset.text_lines(p, (t.get("halftone") or {}).get("period_px"),
                                (t.get("scanlines") or {}).get("period_px"))
             for (_, p), t in zip(flat, tex_all)]
    (project / "evidence").mkdir(exist_ok=True)
    typeset.crops_sheet([p for _, p in flat], lines, project / "evidence" / "type-lines.jpg")
    print("[stub] texture/layout/type  %.1fs" % (time.time() - t0), flush=True)

    out = {
        "palette": pal,
        "texture": {**texture.pooled(tex_all), "per_picture": tex_all},
        "layout": {**layout.pooled(lay), "per_picture": lay},
        "type": {**typeset.pooled(lines), "per_picture": lines},
    }

    # ---- motion：单独跑，宽度可调，这是唯一会吃内存的一步 ----
    per_video = {}
    for it in items:
        if it["kind"] != "video":
            continue
        m = measure_motion(str(project / it["file"]),
                           project / "evidence" / ("motion-%s" % it["id"]),
                           width=args.width)
        per_video[it["id"]] = m
    if per_video:
        if len(per_video) == 1:
            gram = next(iter(per_video.values()))["grammar"]
        else:
            gram = {"videos": list(per_video),
                    "shots": {vid: m["grammar"]["shots"] for vid, m in per_video.items()}}
        out["motion"] = {"grammar": gram,
                         "per_video": {vid: {k: m[k] for k in ("source", "shots", "transitions", "camera", "grammar")}
                                       for vid, m in per_video.items()}}
    print("[stub] motion  %.1fs" % (time.time() - t0), flush=True)

    for k, v in out.items():
        (project / "measure" / ("%s.json" % k)).write_text(
            json.dumps(v, indent=1, ensure_ascii=False, default=float))
    print("[stub] 写好 %d 项：%s  %.1fs" % (len(out), ", ".join(sorted(out)), time.time() - t0), flush=True)
    print("[stub] 下一步：moodreel kit %s" % project, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
