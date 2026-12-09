#!/usr/bin/env python3
"""
shots_from_origin.py — 把 moodreel origin.json 的镜头边界转成 --shots 格式。

为什么要这个：
    origin、dossier、compare、diff 每个命令都有自己的切点检测。
    跑三次就是算三遍切点，三套切点还可能不一样，比出来的数就对不上。
    以 origin 为准，转一份 shots.json，后面全部复用。

用法：
    python3 shots_from_origin.py 项目目录/origin.json --out 项目目录/shots.json
    python3 shots_from_origin.py 项目目录/origin.json          # 直接打印

产出格式（moodreel 的标准 --shots 格式）：
    [[0.0, 10.667, "S001"], [10.667, 15.5, "S002"], ...]
"""

import argparse
import json
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("origin_json", help="moodreel origin 输出的 origin.json")
    ap.add_argument("--out", help="写到这个文件；不给就打印到屏幕")
    ap.add_argument("--prefix", default="S", help="镜头名前缀，默认 S")
    args = ap.parse_args()

    with open(args.origin_json, encoding="utf-8") as fp:
        data = json.load(fp)

    shots = data.get("shots") or []
    if not shots:
        sys.exit("origin.json 里没有 shots 字段，确认这是 origin 的产出")

    out = []
    for i, s in enumerate(shots, 1):
        name = s.get("name") or "%s%03d" % (args.prefix, i)
        t0 = round(float(s["t0"]), 3)
        t1 = round(float(s["t1"]), 3)
        out.append([t0, t1, name])

    text = json.dumps(out, ensure_ascii=False)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fp:
            fp.write(text)
        dur = float(data.get("duration") or 0)
        print("%d 镜 -> %s（源片 %.2f 秒，%.2f 秒/镜）" % (
            len(out), args.out, dur, dur / len(out) if out else 0))
    else:
        print(text)

    return 0


if __name__ == "__main__":
    sys.exit(main())
