"""单视频 / 多视频学习。方案 §7.4 / §7.5。

多视频：共同规律需要统计支持（至少半数样本），偶然设计不升级为整体规则。
输出共同规则、各视频特有规则、冲突项和样本覆盖。
"""

from collections import defaultdict

import numpy as np

from .dna import extract_rules
from .model import make_rule


def learn_single(project_dir, video_id):
    rules = extract_rules(project_dir, video_id)
    for r in rules:
        r["rule_class"] = "one_off"
        r["support_videos"] = [video_id]
    return rules


def _numeric_leaves(params, prefix=""):
    out = {}
    for k, v in params.items():
        path = prefix + k
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[path] = float(v)
        elif isinstance(v, dict):
            out.update(_numeric_leaves(v, path + "."))
    return out


def _param_range(param_list):
    """数值参数的区间（min/max）。弹性规律用区间表达，不塌缩成单点。"""
    leaves = [_numeric_leaves(p) for p in param_list]
    paths = set.intersection(*[set(l) for l in leaves]) if leaves else set()
    out = {}
    for path in sorted(paths):
        vals = [l[path] for l in leaves]
        out[path] = {"min": round(min(vals), 4), "max": round(max(vals), 4)}
    return out


def _spread(param_list):
    rng = _param_range(param_list)
    if not rng:
        return 0.0
    s = 0.0
    for path, mm in rng.items():
        base = max(abs(mm["min"]), abs(mm["max"]), 1e-6)
        s = max(s, (mm["max"] - mm["min"]) / base)
    return s


def _classify(support_ratio, spread, conflict):
    if conflict:
        return "conflict"
    if support_ratio >= 0.7:
        return "stable" if spread <= 0.25 else "elastic"
    return "scene"


def _param_close(a, b, rel_tol=0.25):
    """数值参数容差比较；非数值要求相等。"""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        base = max(abs(a), abs(b), 1e-6)
        return abs(a - b) / base <= rel_tol
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return False
        return all(_param_close(a[k], b[k], rel_tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_param_close(x, y, rel_tol) for x, y in zip(a, b))
    return a == b


def learn_multi(projects, video_ids):
    """projects: [project_dir]；video_ids 一一对应。

    返回 {"common": [...], "per_video": {vid: [...]}, "conflicts": [...], "coverage": {...}}
    """
    assert len(projects) == len(video_ids)
    per_video = {}
    for p, vid in zip(projects, video_ids):
        per_video[vid] = learn_single(p, vid)

    # 按 (category, name) 分组
    groups = defaultdict(list)  # key -> [(vid, rule)]
    for vid, rules in per_video.items():
        for r in rules:
            groups[(r["category"], r["name"])].append((vid, r))

    n = len(video_ids)
    min_support = max(2, (n + 1) // 2)
    common, conflicts = [], []
    for (cat, name), items in groups.items():
        vids = {vid for vid, _ in items}
        if len(vids) < min_support:
            continue
        # 参数聚类：以第一条为基准找相近的
        base = items[0][1]
        agree = [(vid, r) for vid, r in items if _param_close(r["parameters"], base["parameters"])]
        disagree = [(vid, r) for vid, r in items if (vid, r) not in agree]
        if len({vid for vid, _ in agree}) >= min_support:
            # 数值参数取中位数；颜色等离散值聚类取代表，不做算术平均
            agree_params = [r["parameters"] for _, r in agree]
            params = _merge_params(agree_params)
            shots = sorted({s for _, r in agree for s in r["source_shots"]})
            level = "derived"  # 多视频归纳
            agree_vids = sorted({vid for vid, _ in agree})
            disagree_vids = sorted({vid for vid, _ in disagree})
            conf = min(0.95, 0.5 + 0.1 * len(agree_vids))
            support_ratio = len(agree_vids) / n
            conflict = len(disagree_vids) >= 2 or (disagree_vids and len(disagree_vids) / n >= 0.3)
            rclass = _classify(support_ratio, _spread(agree_params), conflict)
            desc = base["description"] + "（%d/%d 条视频支持，%s）" % (len(agree_vids), n, rclass)
            common.append(make_rule(cat, name, desc, params, level, conf, shots,
                                    agree_vids, rule_class=rclass,
                                    support_videos=agree_vids,
                                    frequency=support_ratio,
                                    parameter_range=_param_range(agree_params)))
        if disagree and len({vid for vid, _ in disagree}) >= 1 and len({vid for vid, _ in agree}) >= min_support:
            conflicts.append({
                "category": cat, "name": name,
                "majority_videos": sorted({vid for vid, _ in agree}),
                "outliers": [{"video_id": vid, "parameters": r["parameters"]} for vid, r in disagree],
                "resolution": "默认采用多数派参数；离群值保留为视频特有规则，不静默覆盖",
            })
    # 特有规则：没进共同组的
    common_keys = {(r["category"], r["name"]) for r in common}
    unique = {}
    for vid, rules in per_video.items():
        unique[vid] = [r for r in rules if (r["category"], r["name"]) not in common_keys]
    coverage = {
        "videos": n,
        "min_support": min_support,
        "categories_covered": sorted({r["category"] for r in common}),
        "common_rules": len(common),
        "conflicts": len(conflicts),
    }
    return {"common": common, "per_video_unique": unique,
            "conflicts": conflicts, "coverage": coverage}


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _merge_palettes(palettes):
    """颜色聚类合并：相近色归一簇取代表色，权重相加。

    禁止算术平均——黑底和白底平均成灰底是错误结论。
    """
    entries = []
    for pal in palettes:
        for p in pal:
            if isinstance(p, dict) and "hex" in p:
                entries.append((p["hex"], float(p.get("weight", 1.0))))
    clusters = []  # [(rgb, [(hex, weight)])]
    for h, w in entries:
        rgb = _hex_rgb(h)
        for c in clusters:
            if sum(abs(a - b) for a, b in zip(rgb, c[0])) < 60:
                c[1].append((h, w))
                break
        else:
            clusters.append((rgb, [(h, w)]))
    merged = []
    for _, items in clusters:
        total = sum(w for _, w in items)
        rep = max(items, key=lambda x: x[1])[0]
        merged.append({"hex": rep, "weight": total})
    merged.sort(key=lambda p: -p["weight"])
    total = sum(p["weight"] for p in merged) or 1.0
    return [{"hex": p["hex"], "weight": round(p["weight"] / total, 3)} for p in merged[:5]]


def _merge_params(param_list):
    """数值取中位数，离散值取众数/聚类代表。不做跨样本算术平均。"""
    if not param_list:
        return {}
    keys = param_list[0].keys()
    out = {}
    for k in keys:
        vals = [p[k] for p in param_list if k in p]
        if not vals:
            continue
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            out[k] = round(float(np.median(vals)), 4)
        elif all(isinstance(v, dict) for v in vals):
            out[k] = _merge_params(vals)
        elif all(isinstance(v, list) and v and all(isinstance(x, dict) and "hex" in x for x in v)
                 for v in vals):
            out[k] = _merge_palettes(vals)
        elif all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in vals):
            from collections import Counter
            cnt = Counter(x for v in vals for x in v)
            kkeep = max(1, int(np.median([len(v) for v in vals])))
            out[k] = [x for x, _ in cnt.most_common(kkeep)]
        else:
            from collections import Counter
            out[k] = Counter(vals).most_common(1)[0][0] if all(
                isinstance(v, (str, bool)) for v in vals) else vals[0]
    return out