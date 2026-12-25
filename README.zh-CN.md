# Antigravity Bridge

[English](README.md)

**让 Codex 或 Claude Code 继续做你的编程 Agent，把选定的分析和审查任务交给 Antigravity，用上已有的模型额度。**

## 为什么做这个项目

你可能已经习惯让 Codex 或 Claude Code 读懂代码库、拆解需求、跨文件修改代码，再运行测试、根据失败结果继续修复。同时，你的 Antigravity 账号还有可用的模型额度。为了用上这些额度，你得切换工具、重新交代背景，再把分析结果搬回原来的对话。

Antigravity Bridge 把这几步放回当前对话。你决定哪部分工作交出去，主 Agent 通过本机 `agy` 把必要的文本发给 Antigravity 中可用的 Gemini 或 Claude，再结合项目上下文核实回答、修改代码并运行测试。无需把整个项目搬到另一个编辑器，也无需手动复制登录令牌。

## 一个例子：排查重复扣款

在 Codex 或 Claude Code 中提出请求：

> 先在本地检查支付重试逻辑。只把脱敏后的重试函数和两条模拟日志交给 Antigravity 的 Gemini 和 Claude 分别审查，找出可能重复扣款的路径。你在本地写一个能复现问题的测试，修复后运行回归测试。

| 谁负责 | 完成的工作 | 使用的额度 |
|---|---|---|
| Codex 或 Claude Code | 理解项目、选择片段、核实结论、修改代码和验证 | 当前主 Agent 自身的模型额度 |
| Antigravity | 让两个模型独立分析收到的片段，返回风险和触发条件 | Antigravity 账号对应的模型额度 |

**这里的 Token 指模型用量额度。** 只有经 `agy` 委派的请求使用 Antigravity 额度。主 Agent 的规划、调度和结果处理仍消耗自身额度，实际能节省多少取决于任务。账号只开放一个模型时，也可以只委派给它。

## 在 macOS 上安装

1. 安装 [uv](https://docs.astral.sh/uv/)，运行 `uv python install 3.12`。
2. 安装 [Antigravity CLI](https://antigravity.google/docs/cli/headless/)，运行 `agy` 登录。需要反向调用时，用 ChatGPT 账号登录 Codex CLI。
3. [下载 ZIP](https://github.com/ai-tools-share/antigravity-bridge-skill/archive/refs/heads/main.zip) 并解压进入项目目录，或运行以下命令克隆仓库。

```sh
git clone https://github.com/ai-tools-share/antigravity-bridge-skill.git
cd antigravity-bridge-skill
```

阅读 `install.sh`，从下面两条命令中选一条运行。

```sh
sh install.sh         # 只装到 Codex
sh install.sh --all   # 同时为 Claude Code 和 Antigravity 创建链接
```

使用 Claude Code 请选择 `--all`。安装目录为 `~/.agents/skills/antigravity-bridge`。遇到同名安装会停止，避免覆盖已有版本。

## 怎么用

在新对话中试试以下请求。

- 使用 $antigravity-bridge 查一下本周还剩多少 Antigravity 额度。
- 切换模型，使用 Antigravity 的 Claude Opus。
- 让 Neon 和 Opus 分别审查下面这段函数，只发送我贴出的代码。

客户端是否提供可点击的选项取决于宿主环境。也可以直接说出模型名。命令行示例见 [英文说明](README.md#cli-examples)。

## 可选：额度感知的自动路由

仅在同一段文本获准发给 Antigravity 的 Gemini 和 Claude 两个来源时使用 `auto`。只授权一个来源时请用 `ask`。以下示例将发送虚构文本：

```sh
printf '%s\n' '给出空 CSV 导出的两条验收条件。' | uv run --no-project --python 3.12 scripts/bridge.py auto analysis --reserve 10 --deadline 100
```

可选任务类型：`simple / analysis / code / architecture / review`。自动模式检查可用模型、五小时与周额度；窗口未知或余额不高于预留线会跳过该池。在同一个总时限内最多发出两个推理请求。权限或安全拒绝、未知错误不会改换来源。路由顺序与默认时限见 [SKILL.md](SKILL.md)。标准输出含回答及记录；如需留痕，只保存 `record`。若返回 `handoff_needed`（退出码 2），由调用方决定，不会自动开启 Codex。

## 数据和额度

本工具是独立项目，通过本机 CLI 分别使用已有登录，不提取登录令牌、不转移额度，也不修改原生模型菜单。每个目标都将收到所提供的文本。请先移除敏感数据，仅发送有权分享的材料。工具权限限制和临时目录无法保证完全隔离。

模型请求可能消耗额度或额外积分。使用前请核对服务条款、套餐及超额设置。返回结果不能独立证明服务端实际模型和扣费。可选型号取决于账号和脚本允许列表。CLI 升级可能改变命令参数和额度格式。目前仅在 macOS 上测试。

## 测试与卸载

在项目目录运行 `uv run --no-project --python 3.12 -m unittest discover -s tests` 可执行离线测试。卸载前备份修改，先移除安装程序在 `~/.claude/skills/` 和 `~/.gemini/config/skills/` 创建的同名链接，再移除安装目录。

## 开源许可

[MIT 许可证](LICENSE)
