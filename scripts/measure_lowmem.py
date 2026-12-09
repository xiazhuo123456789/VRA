#!/usr/bin/env python3
"""
measure_lowmem.py — 在 4GB 小机器上跑 moodreel measure，不 OOM。

问题：
    measure 内部调用 motion.extract.measure()，默认 width=640。
    一整片按 640 宽解成 numpy 数组，一万帧要 7 GB，直接被系统杀掉。
    而 measure 的五个 json 全在最后才写，中途崩了什么都不剩。

办法：
    measure() 的 width 是参数，只是 run.py 调它时没传。这里包一层，强制传小宽度。
    不用改仓库源码，也不影响 origin / dossier。

用法：
    PYTHONPATH=<moodreel 仓库> python3 measure_lowmem.py <项目目录> --width 160

跑完在项目目录里得到 measure/{palette,texture,layout,type,motion,rhythm,shots}.json 和 MEASURE.md。
拿到这些，`moodreel kit <项目>` 就能写出可执行的风格令牌。
"""

import argparse
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--width", type=int, default=160,
                    help="运动分析用的降采样宽度，默认 160（640 会 OOM）")
    args = ap.parse_args()

    try:
        from moodreel.measure import run as mrun
        from moodreel.motion import extract as mext
    except ImportError:
        sys.exit("导入失败：把 PYTHONPATH 指到 moodreel 仓库根目录")

    orig = mext.measure

    def patched(path, out, width=args.width):
        return orig(path, out, width=width)

    mrun.measure_motion = patched
    print("[lowmem] motion 宽度 %d" % args.width, flush=True)
    out = mrun.measure(Path(args.project))
    print("[lowmem] 完成，%d 个测量项" % len(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
