# video-teardown

> 一条命令装完，把片子丢进来说「拆解视频」，它就量出切点、算出发时长、出风格令牌，最后渲一帧给你看。

![输入 8 秒参考片 → moodreel 量完渲染的一帧](demo/compare.png)

左边是输入，右边不是重画，是量完之后渲出来的。底色、字色、字号、留白都是从左边读出来的数。

---

## 它到底是什么

一个 skill。它不是软件，是一层"调用顺序 + 判断规矩 + 报错避坑"。

真正干活的是两个开源工具，skill 只负责把它们串对顺序、把踩过的坑写清楚。

| 层 | 工具 | 干什么 |
|---|---|---|
| 量 | [moodreel](https://github.com/gnipbao/moodreel) | 把片子变成数：切点、静止占比、运动面积、配色、版面、字号、时长 |
| 拆 | 四轮提示词 | 把数变成人能读的规矩：结构表、四项规矩、分镜制作单 |
| 复刻 | [hypit](https://github.com/hypit-ai/hypit) | 把规矩变成片子，画面锚在词上，换口播自动跟着走 |

拆的过程有数，不靠印象。每条结论都得能看出是"量出来的"还是"猜的"。

## 一条命令

**装：**

macOS / Linux
```bash
bash install.sh --install-deps
```

Windows
```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDeps
```

**用：**

说出或输入 `$video-teardown`，然后把参考片给它。也可以直接说"拆解这个视频"。

## 六个阶段

顺序不能调。测量在拆解之前，是为了让第 1 轮的表格填真数，而不是让模型看着缩略图猜。

```
0 备料 → 1 测量 → 2 声音 → 3 四轮拆解 → 4 复刻 → 5 纠偏
```

不用每次跑完。只想知道这片子怎么做的，跑到阶段 3 停；只想换口播，从阶段 3 开始。

详细规矩在 [SKILL.md](SKILL.md)，工具层实测数据在 [references/工具层.md](references/工具层.md)。

## A-roll 卡片套框

拆完要出 A-roll 成片帧，用 [`aroll-frame/`](aroll-frame/README.md)：一套横屏固定框版式，框位、圆角、描边都可调。参数来自两条参考片逐帧实测，其中最要紧的一条是**描边必须贴完画面再画**，画在贴图之前会被蒙版整条吃掉。见 [aroll-frame/README.md](aroll-frame/README.md)。

## 依赖

| 依赖 | 版本 | 不装会怎样 |
|---|---|---|
| Python | ≥ 3.11 | 跑不了 |
| ffmpeg | 任意 | 读不了帧 |
| Node | ≥ 18 | 渲不出图 |
| moodreel | 官方仓库 | 退化成只出粗扫数表 |
| 渲染依赖（three / puppeteer） | 随 moodreel | 渲不出图 |

`install.sh` 只装 Python 和 npm 侧的包。系统级的 Python、ffmpeg、Node 它会检查并告诉你装什么命令，不擅自改你的系统。

**第一次装大概 5–10 分钟**，其中 npm 那步要下 Chromium（约 150MB）。

## 几个已经踩过的坑

这些写在技能里，也是这个仓库最值钱的部分：

- 降帧率到 15fps 省 33% 时间，但切点漏一个、密度差 38%、缓动识别归零。**时间不能动，只能降画面尺寸。**
- 2 核机器上三路并行只快 1.19 倍，单条反而翻倍。并行受核数限制。
- 4GB 内存跑整片 `measure` 必 OOM，峰值 3.55GB。切片到 8 秒才跑得动。
- ffmpeg 5.1 以上别挂 shim。新版删了 `-vsync`，挂了反而报错。

## 许可

这个仓库**不打包** moodreel 和 hypit 的源码，只写依赖和仓库链接。所以不用承担它们的许可义务。

- 本仓库自己的代码：随便用。
- moodreel：MIT，版权归 gnipbao。
- hypit：改良版 Apache 2.0，自用和 fork 公开可以，禁止做多租户服务、禁止商业再分发。
- 四轮提示词：作者自己的。

如果你想把 moodreel 一起打包进来，记得带上它原来的 `LICENSE` 和 `NOTICE`。

---

## English

A skill that tears a reference video down to measured rules, then rebuilds it with your own content.

Measure with [moodreel](https://github.com/gnipbao/moodreel), break down with a fixed four-round prompt, rebuild with [hypit](https://github.com/hypit-ai/hypit). Every number has a source; guesses are labelled as guesses.

```bash
bash install.sh --install-deps
```

Then say "tear down this video" and hand it the file. It writes the cut sheet, the motion table, and a style frame.

This repo does **not** bundle moodreel or hypit. It only points at them.
