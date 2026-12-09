<p align="center">
  <img src="assets/logo.png" alt="VRA — Video Reverse Anything" width="320">
</p>

# VRA · 逆影万物

**Video Reverse Anything — AI 视频逆向工程与智能复刻系统**

> 看懂视频如何诞生，再让 AI 创造新的作品。

[![Stars](https://img.shields.io/github/stars/xiazhuo123456789/VRA?style=flat&logo=github&label=stars)](https://github.com/xiazhuo123456789/VRA/stargazers)
[![Forks](https://img.shields.io/github/forks/xiazhuo123456789/VRA?style=flat&logo=github&label=forks)](https://github.com/xiazhuo123456789/VRA/forks)
[![License](https://img.shields.io/github/license/xiazhuo123456789/VRA?style=flat)](LICENSE)
[![Last Commit](https://img.shields.io/github/last-commit/xiazhuo123456789/VRA?style=flat)](https://github.com/xiazhuo123456789/VRA/commits/main)
[![Issues](https://img.shields.io/github/issues/xiazhuo123456789/VRA?style=flat)](https://github.com/xiazhuo123456789/VRA/issues)
![Python](https://img.shields.io/badge/python-%E2%89%A53.11-blue?style=flat&logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-48%20passed-brightgreen?style=flat)
![Version](https://img.shields.io/badge/version-2.1.0-orange?style=flat)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat)](https://github.com/xiazhuo123456789/VRA/pulls)

**[简体中文](#vra--逆影万物)** · **[English](#english)**

[![Get Started](https://img.shields.io/badge/GET%20STARTED-快速开始-2ea44f?style=for-the-badge)](docs/使用教程.md)
[![Acceptance](https://img.shields.io/badge/验收报告-9%2F9%20PASS-blue?style=for-the-badge)](docs/验收报告.md)

`视频拆解` `视频逆向` `爆款拆解` `风格复刻` `风格DNA` `镜头分析` `分镜制作单` `换口播重制` `AI视频` `video teardown` `video reverse engineering` `style replication`

传统视频分析：输入视频 → 分析画面 → 输出报告。
VRA：**逆向观察 → 证据提取 → 规律推导 → 风格建模 → 独立复现 → 结果验证 → 知识沉淀。**

每一条重要结论都锚定时间戳、关键帧或音频证据。推断明确标 `inferred`，不伪装成事实。

![输入参考片 → 量完渲染的一帧](demo/compare.png)

---

## 闭环长什么样

```
参考视频 ──intake──▶ 项目 ──analyze──▶ 八维分析产物 ──learn──▶ 风格 DNA（规则五类）
                              │                            │
                              └──reverse──▶ 元素/动画/证据/假设/时间轴
                                                        │
新文案 ──replicate──▶ 分镜+元素级动画参数迁移+渲染清单 ◀──检索── 知识库（版本化，可回滚/导入）
              │
              ▼
        render（FFmpeg/元素级/Hypit 适配器）──▶ 成片 ──qc──▶ 质量报告
              │                                    │
              └──────────correct──▶ 成片再逆向→偏差表→自动修复→v2（不覆盖原片）
                                                   └──feedback──▶ 知识库新版本
```

## 快速开始

```bash
# 依赖：Python≥3.11、ffmpeg（含 libx264）、numpy、Pillow、requests；OCR 可选 tesseract
pip install numpy pillow requests

# 端到端一条命令（本地参考片 + 新文案）
python3 -m vra run 参考片.mp4 --project ./项目 --knowledge ./知识库 --text 新文案.txt

# 或分步
python3 -m vra intake 参考片.mp4 --project ./项目
python3 -m vra analyze --project ./项目            # 有 moodreel 自动用 origin 判型
python3 -m vra learn ./项目 --knowledge ./知识库 --name 我的风格
python3 -m vra replicate --knowledge ./知识库 --style <ID> --text 新文案.txt --project ./新项目
python3 -m vra render --project ./新项目 --backend ffmpeg
python3 -m vra qc --project ./新项目 --knowledge ./知识库 --style <ID>
python3 -m vra feedback --knowledge ./知识库 --style <ID> --rule <RULE_ID> --confirm

# 2.x 元素级逆向与纠偏
python3 -m vra reverse --project ./项目                 # 元素追踪/动画测量/调查循环/时间轴
python3 -m vra replicate --knowledge ./知识库 --style <ID> --text 新文案.txt \
    --project ./新项目 --element-level --reference ./项目   # 动画参数迁移
python3 -m vra render --project ./新项目 --backend element  # 元素级逐帧渲染
python3 -m vra correct --project ./新项目               # 成片再逆向→偏差表→v2（不覆盖原片）
```

Windows 同样可跑（路径、字体、ffmpeg 版本差异见 [SKILL.md](SKILL.md)）。

## 模块一览

| 模块 | 干什么 | 关键产物 |
|---|---|---|
| intake | 抖音/B站/通用链接识别、合规获取、本地导入、SSRF 防线 | source.json（SHA-256） |
| media/frames | 探测、真实 PTS 时间戳（VFR 正确）、关键帧 | media_info.json、keyframes/ |
| analysis | 镜头/构图/色彩/文字/动效/运镜/音频/叙事 八维 | analysis/*.json + INDEX.md |
| reverse | 元素级逆向：跨帧追踪、动画测量、证据/假设、调查循环、统一时间轴 | reverse/*.json + REVERSE.md |
| style | 风格 DNA、证据等级、规则五类（稳定/弹性/场景/单片/冲突）、颜色聚类禁平均 | rules/*.json |
| knowledge | 文件+SQLite 索引、版本、检索、回滚/撤销/导入导出 | index.sqlite、styles/ |
| assets | 用户导入素材、标签匹配（不碰私人目录） | assets.json |
| replication | 新内容解析、风格迁移、元素级分镜、动画参数迁移、自动纠偏 | storyboard.json、render_manifest.json、correction/ |
| render | RenderAdapter：FFmpeg / 元素级逐帧 / Hypit 可选 | output/new_video.mp4（纠偏出 v2） |
| qc | 技术检查+风格一致性+可执行纠偏 | quality_report.json、QC.md |
| taskmgr | 阶段状态、断点续跑、日志 | task.json、logs/ |

## 2.x 新增：元素级逆向

- **元素独立追踪**：每个元素有 ID、归一化+像素双坐标、生命周期、跨帧轨迹（遮挡容忍）。
- **动画测量**：方向/时长/缓动/速度，缓动用候选曲线拟合并报 RMSE 与置信度；测不到标 unknown，不编。
- **调查循环**：证据不足自动加密采样，有最大轮数/帧数/超时预算，全程日志，失败保留部分结果。
- **合成真值验收**：生成参数已知的动画视频，测量后与真值对比误差（见 [docs/2.x测量误差表.md](docs/2.x测量误差表.md)）。
- **规则五类**：稳定/弹性/场景/单片特例/冲突，带支持视频数、频率、参数区间；黑底白底不平均成灰底。
- **元素级复刻**：参考片动画参数迁移到新文案，元素级逐帧渲染（任意位置/透明度/缩放/缓动）。
- **自动纠偏**：成片再逆向→偏差表→可修复项自动生成 v2，原成片永不覆盖。

## 证据纪律

| 等级 | 含义 | 约束 |
|---|---|---|
| observed | 工具测量 | 保留原始数据与证据位置 |
| derived | 多观察归纳 | 记录推导依据与样本范围 |
| inferred | 推断 | 置信度强制 ≤0.5，不当硬规则 |
| pending | 未测 | 不用于高置信度结论 |

## 与 1.x 的关系

1.x 的「moodreel 量 + 四轮提示词拆 + hypit 复刻」skill 流程**完整保留**（`scripts/`、`references/`、SKILL.md 后半部分）。
2.0 把它升级为可运行系统：moodreel 仍是首选测量层（origin 判型自动复用），四轮提示词仍是人机协作拆解的参考，hypit 降为可选渲染适配器。

P0 底层修复：VFR 真实时间戳、切点转换失败不再被吞、子进程超时、shim 不再写死路径、SSRF 核心层拦截。

## 边界

- 不默认调用任何个人 IP、私人知识库或私有素材；素材全部用户导入。
- 不绕过登录、DRM、访问控制；获取失败给错误码并引导本地导入。
- 不承诺未验证的性能倍数；以测试集和量化指标说话。
- ASR/TTS/LLM 通过适配器接入；引擎不在就标 `NOT_AVAILABLE`，不编造。

## 测试与验收

```bash
python3 -m pytest tests/ -q     # 48 项：单元 + 集成 + 合成真值 + 元素级复刻 + 纠偏 + Provider
python3 scripts/measure_synthetic.py   # 重新生成测量误差表
```

端到端验收记录见 [docs/验收报告.md](docs/验收报告.md)（2.0）与 [docs/2.x验收报告.md](docs/2.x验收报告.md)（2.x）。示例产物在 `examples/e2e_demo/`，复刻成片在 `demo/vra_replica.mp4`。

## 许可

本仓库自己的代码：MIT（见 LICENSE）。不打包 moodreel / hypit 源码，只写依赖与链接。

- moodreel：MIT，版权归 gnipbao。
- hypit：改良版 Apache 2.0，自用和 fork 公开可以，禁止多租户服务、禁止商业再分发。
- 四轮提示词：作者自己的。

---

## English

**VRA — Video Reverse Anything.** An AI video reverse-engineering and style-replication system.

It closes the loop: observe → extract evidence → derive rules → model style → reproduce with new content → verify → accumulate knowledge. Every claim carries timestamps, keyframes or audio evidence; inferences are labelled, never disguised as facts.

```bash
python3 -m vra run reference.mp4 --project ./proj --knowledge ./kb --text new_script.txt
```

This repo does **not** bundle moodreel or hypit. It only points at them.