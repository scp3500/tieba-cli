# tieba-cli

百度贴吧进吧查找 CLI 工具，专注**进吧找东西、并发翻页筛选、看帖、展开楼中楼、查用户**。  
**免登录开箱即用**（纯只读查询，无需配置 Cookie/BDUSS），支持人类可读文本和 `--json` 结构化输出。

## 安装

需要 Python 3.10+：

```bash
# 方式 1：直接从 GitHub 安装（推荐）
pip install git+https://github.com/scp3500/tieba-cli.git

# 方式 2：使用 uvx 免安装直接运行
uvx --from git+https://github.com/scp3500/tieba-cli.git tieba --help

# 方式 3：克隆到本地安装
git clone https://github.com/scp3500/tieba-cli.git
cd tieba-cli
pip install .
```

安装完成后即可直接使用 `tieba` 命令。

如果安装时提示 `Scripts` 目录未在 `PATH` 中，无需手动改环境变量，直接用模块方式运行即可：

```bash
python -X utf8 -m tieba_finder --help
```

## 接入 AI Agent / QQ 机器人（含 DSH）

仓库内置了现成的 Agent Skill 文件：**[`skills/tieba/SKILL.md`](skills/tieba/SKILL.md)**。

1. 在机器人运行的同一个 Python 环境里安装本包（或用 `uv tool install git+https://github.com/scp3500/tieba-cli.git`）。
2. 将 `skills/tieba/` 复制到你的 Agent / DSH 技能目录中。
3. Skill 内已写明：优先调用 `tieba`，找不到命令时自动回落到 `python -X utf8 -m tieba_finder`，默认读取省 token 的文本输出，并约束了群聊防刷屏与 `scan`/`search` 兜底策略。

## 常用命令速查

### 1. 进吧本地翻页找东西（推荐：`scan`）

贴吧官方搜索经常漏新帖或搜不到冷门词，`scan` 直接并发翻页并在本地按关键词、正则、作者、分区、时间和回复数筛选，还支持深度扫楼层：

```bash
# 在指定吧扫最近 5 页，找标题或正文含关键词的帖子
tieba scan python -k 爬虫 --pages 5

# 支持正则表达式，且只看回复数 >= 10 的帖子
tieba scan python -k "报错|环境" --regex --min-replies 10 --pages 8

# 深度模式：主楼没命中时，自动再查前 15 楼正文
tieba scan python -k 源码 --pages 3 --deep 15

# 只看某个作者在最近 5 页发的帖（支持花体字昵称规范化）
tieba scan python --author 昵称片段 --pages 5

# 结合分区和时间过滤（支持 24h / 7d / 2026-01-01）
tieba scan python --tab 吧友互助 --after 7d --pages 10
```

### 2. 看贴吧帖子列表（`threads`）

```bash
# 看最新回复的前 20 帖
tieba threads python -n 20

# 按发帖时间排序、跳过置顶帖、只看近 24 小时
tieba threads python -s 1 --no-top --after 24h

# 只看精品帖或指定分区
tieba threads python --good -n 30
tieba threads python --tab 吧友互助 -n 20
```

### 3. 贴吧官方吧内搜索（`search`）

适合翻更早的历史旧帖与回复：

```bash
# 吧内搜关键词（含回复），并发抓 2 页
tieba search python 教程 --pages 2

# 只搜主题帖
tieba search python 教程 --only-thread -n 20
```

### 4. 看帖详情 & 展开楼中楼（`post` / `comments`）

```bash
# 支持直接传 tid 或完整贴吧链接，--comments 带每楼前 5 条楼中楼预览
tieba post 8651017931 --comments
tieba post "https://tieba.baidu.com/p/8651017931" --only-lz

# 翻页 / 倒序看楼
tieba post 8651017931 -p 2 -s 1

# 某楼楼中楼超过 5 条时，用输出里的 pid 展开全部楼中楼
tieba comments 8651017931 149257171387 -p 1
```

### 5. 查看贴吧信息与分区（`forum` / `tabs`）

```bash
tieba forum python
tieba tabs python
```

### 6. 查用户 & 吧内找人（`user` / `user-search` / `find-user`）

```bash
# 按昵称或用户名全站模糊搜人拿 uid
tieba user-search 关键词

# 花体字/特殊符号昵称全站搜不到时，去 TA 活跃的吧里扫最近发帖者
tieba find-user python 昵称片段 --pages 3

# 用 uid / 用户名 / 贴吧号查用户画像（吧龄、IP、最近主题帖/回复、关注的吧）
tieba user 575446390
tieba user 40802171 --tieba-uid
```

## 通用参数（任意命令均可追加）

| 参数 | 说明 |
| --- | --- |
| `--json` 或 `-f json` | 输出结构化 JSON（方便脚本处理或喂给 AI 分析） |
| `-o 文件名` | 将结果保存到本地文件（UTF-8 编码） |
| `--bduss <值>` | 可选，临时传入 BDUSS（也支持环境变量 `TIEBA_BDUSS` 或 `~/.tieba_bduss`） |
| `-h` / `--help` | 查看某个子命令的全部参数，如 `tieba scan --help` |

## License

MIT
