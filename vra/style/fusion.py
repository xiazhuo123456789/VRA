"""风格融合。方案 §7.6。

组合多个风格的不同维度（A 的配色 + B 的字幕 + C 的节奏）。
保留来源、权重和冲突记录；冲突给选择建议，不静默覆盖。
"""

from .model import make_rule


def fuse(styles, dimension_map):
    """styles: {style_id: {"rules": [...]}}；dimension_map: {category: style_id}。

    未指定的维度：取所有风格中该维度置信度最高的规则，并记录冲突。
    """
    fused, conflicts, provenance = [], [], []
    cats = sorted({r["category"] for s in styles.values() for r in s["rules"]})
    for cat in cats:
        candidates = []
        for sid, s in styles.items():
            for r in s["rules"]:
                if r["category"] == cat:
                    candidates.append((sid, r))
        if not candidates:
            continue
        chosen_sid = dimension_map.get(cat)
        if chosen_sid:
            pool = [(sid, r) for sid, r in candidates if sid == chosen_sid]
            if not pool:
                conflicts.append({"category": cat, "issue": "指定的风格 %s 没有该维度规则" % chosen_sid,
                                  "resolution": "回退到置信度最高的候选"})
                pool = candidates
        else:
            pool = candidates
        best_sid, best = max(pool, key=lambda sr: sr[1]["confidence"])
        others = [(sid, r) for sid, r in candidates if sid != best_sid]
        if others and not chosen_sid:
            conflicts.append({
                "category": cat,
                "chosen": {"style_id": best_sid, "rule_id": best["rule_id"]},
                "alternatives": [{"style_id": sid, "rule_id": r["rule_id"],
                                  "confidence": r["confidence"]} for sid, r in others],
                "resolution": "按置信度选 %s；可用 dimension_map 显式指定" % best_sid,
            })
        r = dict(best)
        r["source_style_id"] = best_sid
        fused.append(r)
        provenance.append({"category": cat, "style_id": best_sid,
                           "rule_id": best["rule_id"],
                           "explicit": bool(chosen_sid)})
    return {"rules": fused, "conflicts": conflicts, "provenance": provenance}