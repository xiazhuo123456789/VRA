"""动画属性逆向与分类。方案 2.x §4.3 / §4.4。

从元素轨迹测量：进入/退出/持续阶段、方向、时长、缩放、透明度、缓动。
缓动用候选曲线拟合，报告残差与置信度；测不到就标 unknown，不伪造工程参数。
"""

import numpy as np

ENTER_TYPES = ["fade_in", "slide_in", "scale_in", "pop_in", "spring", "mask_reveal",
               "type_on", "draw_on", "particle_assemble"]
EXIT_TYPES = ["fade_out", "slide_out", "scale_out", "mask_wipe", "dissolve", "particle_disperse"]
SUSTAINED_TYPES = ["static", "float", "pulse", "parallax", "orbit", "wave", "loop",
                   "camera_pan", "camera_zoom"]
TRANSITION_TYPES = ["cut", "crossfade", "wipe", "match_cut", "whip_pan", "glitch", "morph_like"]

# 候选缓动曲线（归一化时间 u → 归一化进度）
EASINGS = {
    "linear": lambda u: u,
    "ease_out_quad": lambda u: 1 - (1 - u) ** 2,
    "ease_out_cubic": lambda u: 1 - (1 - u) ** 3,
    "ease_in_quad": lambda u: u ** 2,
    "ease_in_cubic": lambda u: u ** 3,
    "ease_in_out_quad": lambda u: np.where(u < 0.5, 2 * u ** 2, 1 - 2 * (1 - u) ** 2),
}


def _stable_index(track, pos_eps=0.012, scale_eps=0.06, op_th=0.88):
    """找到进入动画结束点：此后位置/缩放/透明度都稳定。"""
    final = track[-1]["position"]
    for k in range(len(track)):
        rest = track[k:]
        ok = all(
            np.hypot(o["position"][0] - final[0], o["position"][1] - final[1]) < pos_eps
            and abs(o.get("scale_proxy", 1) - 1) < scale_eps
            and o.get("opacity_proxy", 1) > op_th
            for o in rest)
        if ok:
            return k
    return len(track) - 1


def fit_easing(ts, progress):
    """候选曲线最小 RMSE 拟合。返回 (name, rmse, confidence, overshoot)。"""
    ts = np.asarray(ts, dtype=float)
    p = np.asarray(progress, dtype=float)
    if len(ts) < 3 or ts[-1] <= ts[0]:
        return "unknown", None, 0.2, False
    u = (ts - ts[0]) / (ts[-1] - ts[0])
    overshoot = bool(p.max() > 1.06)
    best, best_rmse = "linear", 1e9
    for name, fn in EASINGS.items():
        rmse = float(np.sqrt(np.mean((fn(u) - p) ** 2)))
        if rmse < best_rmse:
            best, best_rmse = name, rmse
    if overshoot:
        best = "spring_like"
    conf = float(np.clip(1.0 - best_rmse * 4, 0.15, 0.95)) * min(1.0, len(ts) / 6.0)
    return best, round(best_rmse, 4), round(conf, 2), overshoot


def _direction(dx, dy):
    if abs(dy) >= abs(dx):
        return "bottom_to_top" if dy < 0 else "top_to_bottom"
    return "right_to_left" if dx < 0 else "left_to_right"


def analyze_element(element):
    """元素轨迹 → 动画描述。全部带证据等级与置信度。"""
    track = element["track"]
    if len(track) < 2:
        return {"element_id": element["element_id"],
                "animation": {"type": "unknown", "evidence_level": "pending",
                              "note": "观测点不足"}}
    k = _stable_index(track)
    # 运动起点：去掉进入动画前的静止前缀（保留一个锚点）
    p_init = np.array(track[0]["position"])
    op_init = track[0].get("opacity_proxy", 1)
    sc_init = track[0].get("scale_proxy", 1)
    j = k
    for q in range(k + 1):
        o = track[q]
        if (np.hypot(o["position"][0] - p_init[0], o["position"][1] - p_init[1]) > 0.012
                or abs(o.get("opacity_proxy", 1) - op_init) > 0.08
                or abs(o.get("scale_proxy", 1) - sc_init) > 0.06):
            j = q
            break
    entry = track[max(0, j - 1):k + 1]
    if len(entry) < 2:
        entry = track[:k + 1] if k >= 1 else track[:2]
    sustained = track[k:]
    t0, t1 = entry[0]["t"], entry[-1]["t"]
    dur = round(t1 - t0, 3)
    p0 = np.array(entry[0]["position"])
    p1 = np.array(entry[-1]["position"])
    delta = p1 - p0
    dist = float(np.hypot(*delta))
    op0 = entry[0].get("opacity_proxy", 1)
    op1 = entry[-1].get("opacity_proxy", 1)
    sc0 = entry[0].get("scale_proxy", 1)
    sc1 = entry[-1].get("scale_proxy", 1)

    anim = {"duration": dur, "samples": len(entry)}
    types = []
    # 位移
    if dist > 0.03 and dur > 0.02:
        direction = _direction(float(delta[0]), float(delta[1]))
        proj = [float((np.array(o["position"]) - p0) @ delta) / (dist * dist) for o in entry]
        name, rmse, conf, overshoot = fit_easing([o["t"] for o in entry], proj)
        anim["slide"] = {"direction": direction, "distance_norm": round(dist, 4),
                         "easing": {"name": name, "fit_rmse": rmse, "confidence": conf},
                         "overshoot": overshoot, "evidence_level": "observed"}
        types.append("spring" if overshoot else "slide_in")
        # 速度/加速度（归一化单位/秒）
        ts = np.array([o["t"] for o in entry])
        poss = np.array([o["position"] for o in entry])
        if len(ts) >= 3:
            dt = np.diff(ts)
            dt[dt == 0] = 1e-6
            vel = np.linalg.norm(np.diff(poss, axis=0), axis=1) / dt
            anim["peak_velocity_norm_per_sec"] = round(float(vel.max()), 3)
            if len(vel) >= 2:
                acc = np.diff(vel) / dt[1:]
                anim["peak_acceleration_norm_per_sec2"] = round(float(np.abs(acc).max()), 3)
    # 透明度
    if op1 - op0 > 0.25:
        anim["opacity"] = {"from": op0, "to": op1, "type": "fade_in",
                           "evidence_level": "derived",
                           "note": "对比度代理估计，非真实 alpha"}
        types.append("fade_in")
    # 缩放
    if abs(sc1 - sc0) > 0.08:
        anim["scale"] = {"from": sc0, "to": sc1,
                         "type": "scale_in" if sc1 > sc0 else "scale_out",
                         "evidence_level": "derived",
                         "note": "面积代理估计"}
        types.append("scale_in" if sc1 > sc0 else "scale_out")
    if not types:
        types = ["appear_no_motion"] if dur < 0.15 else ["unknown"]
    anim["type"] = "+".join(types) if len(types) > 1 else types[0]
    anim["direction"] = anim.get("slide", {}).get("direction")
    anim["evidence_level"] = "observed" if "slide" in anim else "derived"

    # 持续阶段
    if len(sustained) >= 3:
        poss = np.array([o["position"] for o in sustained])
        wander = float(np.std(poss, axis=0).max())
        anim["sustained"] = {"type": "float_like" if wander > 0.01 else "static",
                             "position_std": round(wander, 4),
                             "evidence_level": "observed"}
    # 退出：元素在镜头结束前消失且末段透明度下降
    last = track[-1]
    if last.get("opacity_proxy", 1) < 0.5 and len(track) >= 3:
        anim["exit"] = {"type": "fade_out_candidate", "evidence_level": "derived",
                        "note": "末段对比度下降；也可能是遮挡，需调查确认"}
    if anim["type"] == "unknown":
        anim["confidence"] = 0.25
    else:
        anim["confidence"] = round(min(0.95, 0.4 + 0.1 * len(entry)), 2)
    return {"element_id": element["element_id"], "shot_id": element["shot_id"],
            "animation": anim}