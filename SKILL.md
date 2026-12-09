---
name: video-teardown
display_name: "VRA · 逆影万物"
description: VRA（Video Reverse Anything，逆影万物）——AI 视频逆向工程与智能复刻系统。2.0 提供可运行闭环：intake（链接/本地导入）→ analyze（八维测量分析）→ learn（风格 DNA）→ knowledge（版本化知识库）→ replicate（新文案迁移旧风格）→ render（FFmpeg/Hypit 适配器）→ qc（质量评估纠偏）→ feedback（经验沉淀），命令入口 python -m vra。1.x 的「测量 + 四轮拆解 + 复刻」三层流程完整保留：第一层用 moodreel 量真实数值（切点、静止占比、运动面积、逐镜判型），第二层按固定的四轮提示词拆出画面结构、四项规矩和分镜制作单，第三层用 hypit 出 SVML 工作流或按制作单直接出片，最后用 compare/diff 做数值纠偏。当用户说要拆解视频、扒片、拆片、逐帧分析、对标一条爆款、复刻、克隆、抄结构、换口播重制、做分镜制作单、双片对比纠偏、问差几帧、从参考片反推可复用规矩、把一条片子彻底拆开、A-roll/B-roll 结构分析、要一条片子的节奏表和开工表、提取风格 DNA、建风格知识库、用旧风格生成新视频时使用。也用于只拆不复刻（只要结构和规矩）、只比不拆（已有初版要和参考对比）。技能本身可持续加功能，扩展方式见 references/进化与扩展.md。
---

# VRA · 逆影万物（视频拆解复刻）

把一条参考视频拆成能照着做的规矩，再换成自己的素材复刻一条。拆的过程有数值，不靠印象。

版本 2.0 2026-12-09（2.0：可运行系统闭环 vra 包 + 知识库 + 渲染质检；1.2 加：本机 Windows 跑法、shim 反噬的坑；1.1 加：分辨率分级实测、ffmpeg shim、hypit check 验证、两条新禁令）

## VRA 2.0 系统闭环（新增，优先用）

需要「拆完存下来、下次直接用」时走系统闭环，不再只出一次性报告：

```bash
python3 -m vra run 参考片.mp4 --project ./项目 --knowledge ./知识库 --text 新文案.txt
```

分步命令：intake / analyze / learn / styles / assets / replicate / render / qc / feedback / backends，
详见 `python3 -m vra <命令> --help` 与 docs/使用教程.md。

### 2.x 元素级逆向（2.1.0 新增）

```bash
python3 -m vra reverse --project ./项目        # 元素追踪/动画测量/证据假设/调查循环/时间轴
python3 -m vra replicate ... --element-level --reference ./项目   # 动画参数迁移
python3 -m vra render --project ./新项目 --backend element        # 元素级逐帧渲染
python3 -m vra correct --project ./新项目      # 成片再逆向→偏差表→v2（不覆盖原片）
python3 scripts/measure_synthetic.py          # 合成真值测量误差表
```

2.x 规矩：
- 元素有独立 ID、归一化+像素双坐标、跨帧轨迹；scale/opacity 是代理测量，随产物标注。
- 缓动是曲线拟合估计，报 RMSE+置信度；测不到标 unknown/pending，不伪造工程参数。
- 调查循环有硬预算（轮数/补采帧数/超时），全程日志，失败保留部分结果。
- 规则分五类（稳定/弹性/场景/单片/冲突），带支持数/频率/参数区间；颜色聚类合并，禁算术平均。
- 知识库可回滚/撤销/导入导出；纠偏只生成 v2，原成片永不覆盖。
- 验收见 docs/2.x验收报告.md 与 docs/2.x测量误差表.md。

规矩：
- 每条规则带证据等级（observed/derived/inferred/pending）、来源镜头、置信度；推断置信度强制 ≤0.5。
- 镜头表唯一来源 analysis/shots.json（moodreel origin 优先，内置检测器兜底）。
- 渲染失败保留分镜/时间轴/manifest；缺 ASR/TTS/LLM 标 NOT_AVAILABLE，不编造。
- 不默认读取个人 IP、私人知识库、私有素材；素材走 assets 导入。
- 验收以真实运行 + 测试为准：`python3 -m pytest tests/ -q`（48 项）。

以下 1.x 三层流程继续有效，适合人机协作逐轮拆解、或只要 SVML 工作流的场景。

## 先确认跑在哪台机器上

同一个技能，两台机器的工具位置和依赖都不一样。跑错一台，第一步就报找不到工具。

| 项 | 云主机 Linux | 本机 Windows |
|---|---|---|
| moodreel 仓库 | `/home/user/Doubao/chats/38457920706054146/ref-tools/moodreel` | `E:\个人AI知识库\tools\moodreel` |
| 怎么调 moodreel | `PYTHONPATH=<仓库根> python3 /tmp/mr.py …`，cwd 要在仓库根 | 直接 `E:\个人AI知识库\tools\moodreel\.venv\Scripts\moodreel.exe …` |
| 哪个 python 有 numpy | `python3` 就有 | 只有 `.venv` 里那个有，系统 `python` 没有 |
| ffmpeg 版本 | 4.4.2，缺 `-fps_mode`，**要**加 shim | 9.0.2，认 `-fps_mode`，**不要**加 shim |
| 内存 | 4 GB，整片 measure 必 OOM | 看机器，先按 8 秒采样跑最稳 |
| three（渲 still 要用） | 已 `npm install three` | 默认没装，先装 |

本机自查两条，都要 True：

```powershell
Test-Path "E:\个人AI知识库\tools\moodreel\.venv\Scripts\moodreel.exe"
Test-Path "E:\个人AI知识库\tools\moodreel\node_modules\three"
```

第二条 False 就先装一次：

```powershell
cd "E:\个人AI知识库\tools\moodreel"; npm install three
```

**shim 只在 ffmpeg 5.1 以下用。** 5.1 起官方改用 `-fps_mode`，同时把 `-vsync` 删了。所以新版本 ffmpeg 挂上 shim 反而是坏事：shim 会把 `-fps_mode` 翻成 `-vsync`，新版直接报 `Unrecognized option 'vsync'`。本机实测 ffmpeg 9.0.2 就是这个反应。**本机不要加 shim。**

## 一句话分工

**moodreel 量，四轮提示词拆，hypit 复刻。** 三层各管一段，缺一层就有一块是猜的。

| 层 | 干什么 | 交什么 | 判据 |
|---|---|---|---|
| 测量层 moodreel | 把片子变成数 | 切点表、静止占比、运动面积、逐镜判型 | 有数值，可复核 |
| 拆解层 四轮提示词 | 把数变成人能读的规矩 | 结构表、四项规矩、制作单 | 有格式，可照做 |
| 复刻层 hypit | 把规矩变成片子 | SVML 工作流或成片 | 能跑，能改 |

## 主流程六个阶段

顺序不要调。测量在拆解之前，是为了让第 1 轮的表格填真数，而不是让模型看着缩略图猜。

| 阶段 | 做什么 | 主要动作 | 交出什么 |
|---|---|---|---|
| 0 备料 | 把片子和环境准备好 | `ffprobe`、建项目目录 | 基础信息表 |
| 1 测量 | 全片量化 | `probe_video.py` 或 moodreel | 切点表 + 运动表 |
| 2 声音 | 单独拆音轨 | 见 `references/声音那一轮.md` | 声音落点表 |
| 3 四轮拆解 | 逐字发原文提示词 | 见 `references/四轮拆解提示词.md` | 结构表 / 四项规矩 / 制作单 |
| 4 复刻 | 出初版 | hypit clone 或按制作单出帧 | 初版视频或工程 |
| 5 纠偏 | 用数值改 | `compare`、`diff`、`probe` | 差几帧 + 改哪层 |

### 阶段 0：备料

把视频放进项目目录，先拿硬参数：

```bash
ffprobe -v error -select_streams v:0 -show_entries \
stream=width,height,r_frame_rate,nb_frames,duration -of json reference.mp4
```

算出总帧数和平均镜长（总帧数 ÷ 镜数）。这两个数决定后面能不能对到帧。

**交出**：文件名、分辨率、帧率、总帧数、时长。少一个都不往下走。

### 阶段 1：测量

**一条命令跑完（首选）**：

```bash
python3 scripts/run_teardown.py reference.mp4 --out ./拆解
```

本机 Windows 换成这个（用 venv 的 python，并指明仓库在哪）：

```powershell
& "E:\个人AI知识库\tools\moodreel\.venv\Scripts\python.exe" `
  scripts\run_teardown.py "参考片.mp4" --out ".\拆解" `
  --moodreel "E:\个人AI知识库\tools\moodreel"
```

它依次做四件事：粗扫出数表 → `origin` 定切点 → 切点转标准格式 → 只对有动作的段跑 `dossier`，最后写一页 `INDEX.md` 汇总。

跑过的步骤会自动跳过，改完一处再跑只补缺的那步（第二次起 0.07 秒）。五种要单独控场的情况：

```bash
--force           全部重跑
--skip-dossier    只要切点和判型
--moodreel 路径    moodreel 仓库不在默认位置时指定
--active-threshold 3   活跃段判得更严（默认 2.0）
```

找不到 moodreel 仓库时，脚本会自动跳过 origin 和 dossier，只出粗扫数表，不报错。

**要分步自己控**，按这个顺序跑，顺序不能改：

```bash
# 1 粗扫，顺带出两套分段
python3 scripts/probe_video.py reference.mp4 --json 测量.json \
        --shots-out 全部段.json --active-out 活跃段.json

# 2 定切点（只算这一次）
uv run moodreel intake ./项目 reference.mp4
uv run moodreel origin reference.mp4 --out ./origin

# 3 切点转标准格式
python3 scripts/shots_from_origin.py ./origin/origin.json --out ./origin/shots.json

# 4 只对活跃段读画面
uv run moodreel dossier reference.mp4 --shots ./origin/shots.json --out ./dossier
```

**别用 `--every` 当默认**，它按固定秒数硬切。214 秒的片会切 107 段，真实切点只有 10 个上下，多出来的 97 段全是白跑的图，还会把一段本该连续的内容切成两段半。

`origin.json` 给每镜的判型（code 画 / 实拍）和切点，`dossier.json` 给每镜关键帧和运动箭头。

**交出**：一张切点表，每条带起止帧号和该段的静止占比。禁止手打时间。

### 阶段 2：声音

四轮原文第 2 步不许重看画面却要拆声音。所以声音必须提前做，做成表，后面当已知信息喂进去。

完整做法见 `references/声音那一轮.md`。最低要求：静音区间、口播词边界、明显音效点。

**交出**：声音落点表，每行带证据类型。

### 阶段 3：四轮拆解

打开 `references/四轮拆解提示词.md`，按原样逐轮发送。原文一个字不改。

两处要提前喂料，都不算改原文：

- 第 1 轮之前，把阶段 1 的切点表贴上，加一句「以下是已测出的分段，请直接采用，不必重测」。
- 第 2 轮之前，把阶段 2 的声音表贴上，加一句「以下是已测的声音信息，可直接引用，不必重听」。

第 3 轮需要两样输入：新口播、已有素材清单。用户没给就问，不要自己编台词。

**交出**：三段东西——画面结构表、四项规矩（动效/声音/人物/画面元素各一条）、分镜制作单。

### 阶段 4：复刻

两条路，按条件选：

- **要完整工作流**：`/hypit Clone this video: <路径>, and replace <旧内容> with <新内容>.` 产出 SVML，画面锚在词上，换口播自动跟着走。
- **只要成片帧**：照阶段 3 的制作单，一镜一镜出图、套版式、按切点拼。

选哪条看一次要改多少。只换一两句口播，走 SVML 快。整支重画，走制作单稳。

### 阶段 5：纠偏

第 4 轮原文说「只挑最影响观感的 3 处毛病」。这三处不要靠感觉挑，先让工具排序：

```bash
uv run moodreel compare reference.mp4 初版.mp4 --sheet 对比.jpg
uv run moodreel diff reference.mp4 初版.mp4 --out ./diff
uv run moodreel probe reference.mp4 --at 12.4 --against 初版.mp4 --json 那一刻.json
```

`compare` 按差异大小排窗口，取前 3 个填进第 4 轮的三列表格。`diff` 给每个切点早或晚几帧。`probe` 给指定那一刻两版的数值差。

**交出**：三列表格（第几秒｜差在哪层｜怎么改），每条带数值。没有数值的条目只能写「待确认」。

## 只做一半的用法

不是每次都要跑完六个阶段。

| 用户要什么 | 从哪开始 | 到哪停 |
|---|---|---|
| 只想看这片子怎么做的 | 阶段 1 | 阶段 3 |
| 已经会做，只想换口播 | 阶段 3 | 阶段 4 |
| 初版做完了，觉得不对味 | 阶段 5 | 阶段 5 |
| 问某几秒到底差几帧 | 阶段 5 的 `diff` / `probe` | — |

## 证据纪律

每条结论后面必须能看出它是哪种：

| 标签 | 什么时候用 |
|---|---|
| observed | 有测量输出，能报数 |
| derived | 从多个 observed 推出来的关系 |
| inferred | 判断，没测 |
| 待确认 | 测不到也推不出 |

三条硬规矩：

1. **不许用全画面平均帧差判"人物动没动"。** 人物只占两成面积，动一下整帧平均只变 1–2，会被洗成静止。要按像素算时间标准差，或只看人物所在区域。这条踩过坑。
2. **报数字必须说来源。** "差 4 帧"要有 `diff` 的输出；没有输出就说"慢一点"，不说具体数。
3. **测不到就标出来。** 观众第一眼先看哪里、人物姿态代表什么情绪，机器测不到，见 `references/拆不到的地方.md`。

## 能力登记表

新增能力在这里追加一行，四列填满。状态只有 `生效` / `候选` / `已弃用`。

| 能力 | 输入 | 产出 | 证据 | 状态 |
|---|---|---|---|---|
| 全片量化（切点、静止占比、运动面积） | mp4 | json + 表 | 多片实测 | 生效 |
| 逐镜判型（code 画 / 实拍） | mp4 | origin.json | moodreel origin 跑通 | 生效 |
| 声音三层（口播/音乐/音效） | mp4 | 声音落点表 | 方法已验证，样本未满 2 条 | 候选 |
| 双版数值纠偏 | 两版 mp4 | 差几帧 + 差异排序 | compare/diff 有输出格式 | 生效 |
| 复刻出 SVML | mp4 + 新内容 | reference.svml | 本机 `check` 通过，87 Outputs；`build` 待凭证 | 生效 |
| 切点一次算、四处复用 | origin.json | shots.json | 实测 4 镜边界与 origin 完全一致 | 生效 |
| 只精扫活跃段 | 测量 json | 活跃段 shots | 实测 67 s → 12.4 s | 生效 |
| 一键跑完 + 断点续跑 | mp4 | INDEX.md + 全套产物 | 实测第二次跑 0.07 s | 生效 |
| 多条并行 | 多个 mp4 + --jobs | 每条一个子目录 | 2 核实测只有 1.19 倍 | 生效（低收益） |
| 从拆到渲（kit 令牌） | 8 秒参考片 | tokens.js + motion.js + 首帧 jpg | 实测出图，底色字色与参考一致 | 生效 |
| 换内容复用 | 已有 kit + 新文案 | 同风格新片 | 理论 31 倍，未实跑 | 候选 |

## 文件导航

| 文件 | 什么时候读 |
|---|---|
| `references/四轮拆解提示词.md` | 阶段 3 开始前，必须逐字照发 |
| `references/工具层.md` | 要跑 moodreel 或 hypit，或遇到安装、报错 |
| `references/声音那一轮.md` | 阶段 2，或第 2 轮要拆声音时 |
| `references/拆不到的地方.md` | 要下结论但没数时，或用户追问"你怎么知道" |
| `references/进化与扩展.md` | 要给这个技能加功能时 |

## 加功能

加新工具、加新轮次、加新验收指标、加新场景分支，四种改法写在 `references/进化与扩展.md`。三条最要紧的：

1. 只增不删，作废的标 `[已弃用 · 原因 · 日期]`。
2. 新规矩先进 `候选`，用一条片子实测通过才升 `生效`。
3. 三处副本（云主机、本机活动目录、E 盘留档）各写一次，改完跑 `quick_validate.py`。

## 禁令

- 不许跳过阶段 1 直接下结论。没有数表的拆解就是猜。
- 不许改四轮原文的措辞。要补充就用前置喂料，不改原文。
- 不许把 `inferred` 写成事实。
- 不许在没有 `diff` 输出的情况下报"差几帧"。
- 不许在 4GB 内存机器上跑整片 `measure`，会 OOM，切片或用自带脚本。
- **不许对 `motion` 降帧率。** 实测 15fps：切点漏一个、密度差 38%、停留时长差 78%、缓动识别归零。省 33% 时间，赔掉全部节奏判断。要快只能降画面尺寸（`--width 160`），时间是绝对不能动的。
- 这条只针对分析节奏。`dossier` 内部本来就按 15 fps 读帧（`video.window` 里写死 `fps=fps=15`），它只要画面长相和运动方向，不需要逐帧。别拿同一个标准去卡两个目的不同的环节。
- 不许用默认 640 宽跑整片。先 160 宽出结构，只对要看细节的那一镜单独重跑 640。
