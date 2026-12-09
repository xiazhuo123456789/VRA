"""单视频 / 多视频学习。方案 §7.4 / §7.5。

多视频：共同规律需要统计支持（至少半数样本），偶然设计不升级为整体规则。
输出共同规则、各视频特有规则、冲突项和样本覆盖。
"""

from collections import defaultdict

import numpy as np

from .dna import extract_rules
from .model import make_rule


def learn_single(project_dir, video_id):
    return extract_rules(project_dir, video_id)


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
            # 数值参数取中位数
            params = _merge_params([r["parameters"] for _, r in agree])
            shots = sorted({s for _, r in agree for s in r["source_shots"]})
            level = "derived"  # 多视频归纳
            conf = min(0.95, 0.5 + 0.1 * len({vid for vid, _ in agree}))
            common.append(make_rule(cat, name, base["description"] + "（%d/%d 条视频支持）"
                                    % (len({vid for vid, _ in agree}), n),
                                    params, level, conf, shots,
                                    sorted({vid for vid, _ in agree})))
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


def _merge_params(param_list):
    """数值取中位数，非数值取众数。"""
    if not param_list:
        return {}
    keys = param_list[0].keys()
    out = {}
    for k in keys:
        vals = [p[k] for p in param_list if k in p]
        if not vals:
            continue
        if all(isinstance(v, (int, float)) for v in vals):
            out[k] = round(float(np.median(vals)), 4)
        elif all(isinstance(v, dict) for v in vals):
            out[k] = _merge_params(vals)
        else:
            from collections import Counter
            key = lambda v: str(v)
            out[k] = Counter(vals).most_common(1)[0][0] if all(
                isinstance(v, (str, bool)) for v in vals) else vals[0]
    return out