---
name: tieba
description: 百度贴吧进吧查找与只读浏览工具。用户想看某个贴吧最近聊什么、进吧找特定帖子/资源/话题、查看贴吧帖子链接和楼中楼、或查贴吧用户画像（含花体字昵称）时使用。
---

# 贴吧进吧查找 Skill (`tieba-cli`)

纯只读命令行工具，免登录即可查询百度贴吧内容。

## 调用方式

优先直接运行 `tieba`；如果当前 shell 找不到 `tieba` 命令（未在 `PATH` 中），立刻改用模块方式兜底：

```bash
tieba <子命令> [参数]
# 兜底（Windows 推荐带 -X utf8 防止编码报错）：
python -X utf8 -m tieba_finder <子命令> [参数]
```

默认输出为紧凑人类可读文本（已包含 `tid`、`pid`、`uid`、时间和链接），**直接读默认文本即可，无需加 `--json`**（更省 token，便于连续追查）。

## 场景路由

| 用户意图 | 推荐命令 | 说明 |
| --- | --- | --- |
| 看看某吧最近在聊什么 / 最新帖 | `tieba threads <吧名> -n 15 -s 1 --no-top` | `-s 0` 按最新回复，`-s 1` 按发帖时间；可加 `--good`、`--tab <分区>`、`--after 24h` |
| **进吧找某类东西 / 搜新帖 / 冷门词** | `tieba scan <吧名> -k <关键词> --pages 5 -n 15` | 并发翻页本地过滤，不漏新帖；支持 `--regex`、`--author`、`--min-replies`、`--tab`、`--after` |
| 关键词可能在回复楼层里 | `tieba scan <吧名> -k <关键词> --pages 3 --deep 15 -n 10` | 主楼未命中时自动抽查前 N 楼正文 |
| 翻更早的历史旧帖或回复 | `tieba search <吧名> <关键词> -n 15 --pages 2` | 官方吧内搜索；只看主题帖加 `--only-thread` |
| 细看某个帖子 / 用户发了贴吧链接 | `tieba post <tid或链接> -n 20 --comments` | 直接传 `https://tieba.baidu.com/p/xxx` 即可；只看楼主加 `--only-lz` |
| 展开某楼的全部楼中楼 | `tieba comments <tid> <pid> -p 1` | `pid` 从 `post` 输出中获取 |
| 查看贴吧基础信息与分区名 | `tieba forum <吧名>` / `tieba tabs <吧名>` | 筛选 `--tab` 前可先查分区名 |
| 查某人背景画像 | `tieba user <用户名或uid或贴吧号>` | 贴吧名片里的「贴吧号」需加 `--tieba-uid` |
| 只知道昵称想查人 | `tieba user-search <昵称>` → 拿 `uid` 再 `tieba user <uid>` | 常规昵称用这个 |
| 花体字 / 特殊符号昵称搜不到 | `tieba find-user <吧名> <可读片段> --pages 3` | 本地 NFKC 规范化扫该吧最近发帖者 |

## 聊天机器人（QQ 群 / 私聊）输出规范

1. **控制抓取规模，避免响应过慢**：
   - `threads` / `search` 默认 `-n 15` 左右即可；
   - `scan` 默认 `--pages 3`~`5`，不要一上来扫几十页；确实没找到再扩大页数或补 `search`。
2. **禁止原始输出直接刷屏**：
   - 拿到命令结果后，按用户问题**提炼重点**回复（如精选 3–5 条最相关的帖子，给出标题、核心内容摘要和 `https://tieba.baidu.com/p/<tid>` 链接）。
   - 如果需要确认细节（例如主楼太短、答主在楼里给了方案），先顺手调用一次 `tieba post <tid> --comments` 看清内容再回复用户。
3. **搜不到时的标准兜底**：
   - `search` 搜不到新帖 → 立刻补一次 `scan <吧名> -k <词> --pages 5`。
   - `user-search` 搜不到花体昵称 → 问或推断活跃贴吧，用 `find-user <吧名> <词>`。
4. **纯只读限制**：本工具不支持发帖、回帖、删帖或封禁；如用户要求执行写操作，直接说明当前工具仅支持只读查询。
