"""色彩与构图分析。方案 §6.3 / §6.4。

输出可执行参数（HEX/RGB/占比/坐标），不输出"高级黑"这类抽象词。
全部为直接测量，evidence_level=observed。
"""

import numpy as np
from PIL import Image


def _kmeans(pixels, k=5, iters=12, seed=0):
    """轻量 k-means，够用于主色提取。pixels: (N,3) float32。"""
    rng = np.random.default_rng(seed)
    if len(pixels) == 0:
        return np.zeros((0, 3)), np.zeros(0)
    idx = rng.choice(len(pixels), size=min(k, len(pixels)), replace=False)
    centers = pixels[idx].copy()
    for _ in range(iters):
        d = ((pixels[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        labels = d.argmin(axis=1)
        for j in range(len(centers)):
            members = pixels[labels == j]
            if len(members):
                centers[j] = members.mean(axis=0)
    d = ((pixels[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    labels = d.argmin(axis=1)
    counts = np.bincount(labels, minlength=len(centers)).astype(float)
    return centers, counts / max(1.0, counts.sum())


def hex_of(rgb):
    return "#%02X%02X%02X" % tuple(int(round(c)) for c in rgb)


def luminance(rgb):
    r, g, b = [c / 255.0 for c in rgb]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(c1, c2):
    l1, l2 = luminance(c1), luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def analyze_color(image_path, k=5):
    """单帧色彩：主色板 + 占比 + 背景色（边缘众数）+ 明度对比。"""
    im = Image.open(image_path).convert("RGB")
    im.thumbnail((320, 320))
    arr = np.asarray(im, dtype=np.float32)
    h, w, _ = arr.shape
    pixels = arr.reshape(-1, 3)
    step = max(1, len(pixels) // 20000)
    centers, shares = _kmeans(pixels[::step], k=k)
    order = np.argsort(-shares)
    palette = [{"hex": hex_of(centers[j]), "rgb": [int(round(c)) for c in centers[j]],
                "share": round(float(shares[j]), 4),
                "luminance": round(luminance(centers[j]), 4)} for j in order]
    border = np.concatenate([arr[0:3].reshape(-1, 3), arr[-3:].reshape(-1, 3),
                             arr[:, 0:3].reshape(-1, 3), arr[:, -3:].reshape(-1, 3)])
    bc = border.mean(axis=0)
    bg = palette[0]
    fg = max(palette[1:], key=lambda p: contrast_ratio(p["rgb"], bg["rgb"])) if len(palette) > 1 else bg
    return {
        "palette": palette,
        "background_hex": hex_of(bc),
        "dominant_hex": bg["hex"],
        "text_candidate_hex": fg["hex"],
        "text_bg_contrast": contrast_ratio(fg["rgb"], bg["rgb"]),
        "mean_luminance": round(float(arr.mean() / 255.0), 4),
        "evidence_level": "observed",
    }


def analyze_composition(image_path, grid=8):
    """单帧构图：视觉重心、三分线命中、留白、对称性、边缘密度网格。"""
    im = Image.open(image_path).convert("L")
    im.thumbnail((320, 320))
    g = np.asarray(im, dtype=np.float32)
    h, w = g.shape
    gy, gx = np.gradient(g)
    edge = np.hypot(gx, gy)
    total = edge.sum() + 1e-6
    ys, xs = np.mgrid[0:h, 0:w]
    cx = float((edge * xs).sum() / total) / w
    cy = float((edge * ys).sum() / total) / h
    # 三分线命中：重心离最近三分线的归一化距离
    thirds = [1 / 3, 2 / 3]
    dx = min(abs(cx - t) for t in thirds)
    dy = min(abs(cy - t) for t in thirds)
    # 留白：低边缘密度面积占比
    quiet = float((edge < 3.0).mean())
    # 左右对称性
    flip = np.abs(g - g[:, ::-1]).mean() / 255.0
    symmetry = round(1.0 - float(flip) * 4, 3)
    # 边缘密度网格（信息密度分布）
    gh, gw = h // grid, w // grid
    density = []
    for r in range(grid):
        row = []
        for c in range(grid):
            block = edge[r * gh:(r + 1) * gh, c * gw:(c + 1) * gw]
            row.append(round(float(block.mean()), 2))
        density.append(row)
    return {
        "visual_center": [round(cx, 3), round(cy, 3)],
        "thirds_distance": [round(dx, 3), round(dy, 3)],
        "on_thirds": bool(dx < 0.08 and dy < 0.08),
        "negative_space_ratio": round(quiet, 3),
        "symmetry_score": max(0.0, symmetry),
        "edge_density_grid": density,
        "evidence_level": "observed",
    }