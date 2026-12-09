# 风格档案：深色金字风格

来源视频：video_566200974505
规则数：11

| 规则 | 类别 | 证据 | 置信度 | 状态 | 说明 |
|---|---|---|---|---|---|
| RULE_bff2f88366 | camera | derived | 0.70 | candidate | 全局位移估计的运镜类型分布 |
| RULE_188de1e612 | color | observed | 0.95 | candidate | 全片出现频率最高的颜色及占比 |
| RULE_2c999319cb | color | observed | 0.90 | candidate | 画面边缘测得的背景色 |
| RULE_0e3ebaa561 | color | observed | 0.85 | candidate | 文字候选色与背景的对比度（WCAG 比值） |
| RULE_581bd98994 | composition | observed | 0.85 | candidate | 视觉重心、留白与对称性（逐帧测量汇总） |
| RULE_8dac735400 | motion | observed | 0.90 | candidate | 以静止为主的镜头占比与典型运动面积 |
| RULE_307b1fa645 | motion | derived | 0.60 | candidate | 运动量首尾对比粗判的缓动类型 |
| RULE_85dcafa2d8 | narrative | inferred | 0.40 | candidate | 钩子/高潮/收束位置（规则推断） |
| RULE_c5c3ac38f3 | rhythm | observed | 0.95 | candidate | 平均/中位镜长与切点密度 |
| RULE_8140272848 | typography | observed | 0.85 | candidate | 字幕相对字号、垂直位置、颜色（OCR 测量） |
| RULE_1f7547feb2 | typography | observed | 0.80 | candidate | 标题相对字号与颜色 |

证据纪律：observed=测量；derived=归纳；inferred=推断（置信度≤0.5）；pending=未测。
推断类规则不得当作事实使用；候选规则需用户确认或测试后升级。