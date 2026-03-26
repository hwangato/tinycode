# TinyCode

一个轻量级 AI 编程 Agent（Vibe Coding 工具），灵感来自 [Learn Claude Code](https://learn.shareai.run/zh/)。

完整实现了全部 12 个阶段（s01-s12），并增加了 **Tavily 搜索**、**MCP 协议**、**skills.sh 技能生态**、**分层记忆系统** 支持。

核心是 **while 循环 + 工具调度** 的 Agent Loop 架构，支持 OpenAI 兼容协议和 Google Gemini 接口，提供类似 Claude Code 的 CLI 交互体验。

```
  ╔╦╗╦╔╗╔╦ ╦  ╔═╗╔═╗╔╦╗╔═╗
   ║ ║║║║╚╦╝  ║  ║ ║ ║║║╣
   ╩ ╩╝╚╝ ╩   ╚═╝╚═╝═╩╝╚═╝
  AI Coding Agent
```

## 功能全景

| 模块 | 说明 | 文件 |
|------|------|------|
| **工具与执行** | | |
| s01 Agent 循环 | while loop + tool dispatch 核心架构 | `agent.py` |
| s02 工具系统 | bash, read, write, edit, ls 五个基础工具 | `tools.py` |
| **规划与协调** | | |
| s03 TodoWrite | 内存任务追踪 + 3 轮未更新自动提醒 | `todo.py` |
| s04 子 Agent | 隔离上下文的子 Agent，仅返回摘要文本 | `subagent.py` |
| s05 技能系统 | skills.sh 生态兼容，`/skill-name` 调用 | `skills.py` |
| s07 任务系统 | 持久化任务图，支持依赖关系 | `tasks.py` |
| **内存管理** | | |
| s06 上下文压缩 | 三层策略：微压缩 + 自动压缩 + 手动压缩 | `compact.py` |
| **并发** | | |
| s08 后台任务 | 守护线程异步执行，结果队列注入 | `background.py` |
| **协作** | | |
| s09 Agent 团队 | JSONL 邮箱通信，持久化 teammate 管理 | `team.py` |
| s10 团队协议 | Shutdown 握手 + 计划审批协议 | `team.py` |
| s11 自主 Agent | 空闲轮询 + 任务板自动认领 | `team.py` |
| s12 Worktree 隔离 | Git worktree 隔离执行，任务绑定 | `worktree.py` |
| **搜索** | | |
| Tavily 搜索 | web_search + web_extract 联网工具 | `search.py` |
| **外部工具** | | |
| MCP 协议 | 连接任意 MCP Server，动态加载外部工具 | `mcp_client.py` |
| **技能** | | |
| Skills 生态 | 兼容 skills.sh，支持安装/卸载/slash 调用 | `skills.py` |
| **记忆** | | |
| 项目指令 | TINYCODE.md 项目规则注入 | `memory.py` |
| 结构化记忆 | 4 种类型 (user/feedback/project/reference) | `memory.py` |
| 情景记忆 | 任务历史自动保存，关键词检索 | `memory.py` |

---

## 快速开始

### 1. 安装依赖

```bash
cd tinycode
pip install -r requirements.txt
```

依赖很少，仅 `httpx`、`python-dotenv`、`rich`、`prompt_toolkit`。

### 2. 配置 API Key

```bash
cp .env.example .env
# 编辑 .env 填入你的 API Key
```

或直接设环境变量：

```bash
# OpenAI / OpenAI 兼容
export OPENAI_API_KEY=sk-xxx

# Google Gemini
export GEMINI_API_KEY=AIza...

# Tavily 搜索（可选）
export TAVILY_API_KEY=tvly-xxx
```

### 3. 运行

```bash
# 默认 OpenAI (gpt-4o)
python main.py

# Gemini
python main.py -p gemini -m gemini-2.0-flash

# DeepSeek（OpenAI 兼容协议）
python main.py -p openai -m deepseek-chat --base-url https://api.deepseek.com/v1

# Groq
python main.py -p openai -m llama-3.1-70b-versatile --base-url https://api.groq.com/openai/v1

# 本地 vLLM / Ollama
python main.py -p openai -m my-model --base-url http://localhost:8000/v1

# 管道模式（非交互）
echo "create a hello.py that prints hello world" | python main.py
```

### 4. 创建项目指令（推荐）

在项目根目录创建 `TINYCODE.md`，Agent 每次启动都会读取：

```markdown
# 项目规则

- 这是一个 Python + FastAPI 项目
- 使用 PostgreSQL + SQLAlchemy
- 测试用 pytest，不要用 unittest
- 代码风格：black + ruff
- 提交信息用英文
```

---

## CLI 交互

TinyCode 提供类似 Claude Code 的终端交互体验。

### 快捷键

| 按键 | 功能 |
|------|------|
| `Enter` | 提交输入 |
| `Esc + Enter` | 插入换行（多行输入） |
| `Tab` | 文件路径 / 命令自动补全 |
| `Ctrl+C` | 中断当前生成（保留部分回复） |
| `Ctrl+D` | 退出程序 |
| `↑` / `↓` | 浏览输入历史 |

### Slash 命令

#### 通用

| 命令 | 功能 |
|------|------|
| `/help` | 显示所有命令和已安装技能 |
| `/clear` | 清空对话历史和权限 |
| `/compact` | 压缩历史（LLM 总结上下文，节省 token） |
| `/model` | 显示当前 Provider / Model / 工具数 |
| `/tools` | 列出全部工具（按类别分组） |
| `/perms` | 查看已授权的工具 |
| `/quit` | 退出（也可用 `/exit`、`/q`） |

#### 规划

| 命令 | 功能 |
|------|------|
| `/todo` | 显示当前待办列表 |
| `/tasks` | 显示任务板（依赖图） |
| `/bg` | 显示后台任务状态 |
| `/team` | 显示 teammate 团队状态 |

#### 搜索 & 外部工具

| 命令 | 功能 |
|------|------|
| `/mcp` | 显示 MCP server 连接状态和工具 |
| `/mcp restart` | 重启所有 MCP server |

#### 技能

| 命令 | 功能 |
|------|------|
| `/skills` | 列出已安装的技能（名称 + 描述 + 位置） |
| `/skill-add owner/repo` | 从 GitHub 安装技能 |
| `/skill-add owner/repo -g` | 全局安装技能 |
| `/skill-remove name` | 卸载技能 |
| `/<skill-name> [args]` | 调用技能（如 `/code-review main.py`） |

#### 记忆

| 命令 | 功能 |
|------|------|
| `/memory` | 显示记忆统计和索引 |
| `/remember <text>` | 要求 Agent 记住某事（如 `/remember 我喜欢 pytest`） |
| `/forget <name>` | 删除一条记忆 |

### 权限系统

执行写操作时展示详情并请求确认：

```
╭─ ? bash ─────────────────────────────╮
│ npm install express                  │
╰──────────────────────────────────────╯
  Allow? [y]es / [n]o / [a]lways
```

- **自动允许（只读/无副作用）**：`read_file`、`list_files`、`todo`、`task_list`、`task_get`、`load_skill`、`check_background`、`list_teammates`、`read_inbox`、`web_search`、`web_extract`、`memory_*` 等
- **需要确认**：`bash`、`write_file`、`edit_file`、`subagent`、`background_run`、`spawn_teammate`、`worktree_create` 等
- 选择 **always** 后当前会话内该工具不再询问

---

## 架构

```
┌──────────────┐
│   用户输入    │  prompt_toolkit (历史/补全/多行)
└──────┬───────┘
       │
       ▼
┌──────────────────────────────────────────────────┐
│                Agent Loop (agent.py)              │
│                                                   │
│  ┌───────────┐  ┌───────────┐  ┌───────────┐    │
│  │ s06 压缩   │  │ s08 后台   │  │ s03 提醒   │    │
│  │micro/auto │  │ 通知注入   │  │ todo nag  │    │
│  └─────┬─────┘  └─────┬─────┘  └─────┬─────┘    │
│        └───────────────┼───────────────┘          │
│                        ▼                          │
│  ┌─────────────────────────────────────────────┐ │
│  │  System Prompt (ContextBuilder)              │ │
│  │  = base + TINYCODE.md + MEMORY.md index      │ │
│  │    + recent episodes + memory instructions   │ │
│  └─────────────────────┬───────────────────────┘ │
│                        ▼                          │
│               ┌──────────────┐                    │
│               │   LLM 调用    │  OpenAI / Gemini  │
│               │   (流式输出)   │  (streaming)      │
│               └──────┬───────┘                    │
│                      ▼                            │
│               ┌──────────────┐                    │
│               │   权限检查    │                    │
│               └──────┬───────┘                    │
│                      ▼                            │
│  ┌─────────────────────────────────────────────┐ │
│  │          Tool Dispatch (tools.py)            │ │
│  ├──────────┬──────────┬──────────┬────────────┤ │
│  │ 基础工具  │ 规划协调  │ 并发协作  │ 扩展功能   │ │
│  │ bash     │ todo     │ bg_run   │ web_search │ │
│  │ read     │ subagent │ spawn    │ mcp__*     │ │
│  │ write    │ skill    │ message  │ memory_*   │ │
│  │ edit     │ task_*   │ worktree │            │ │
│  │ ls       │          │          │            │ │
│  └──────────┴──────────┴──────────┴────────────┘ │
│       循环直到 stop_reason != "tool_use"           │
│                                                   │
│  对话结束 → auto_save_episode → 重建 system prompt │
└──────────────────────────────────────────────────┘
```

---

## 工具列表

### 基础工具 (s01/s02) — 5 个

| 工具 | 说明 |
|------|------|
| `bash` | 执行 Shell 命令，返回 stdout+stderr |
| `read_file` | 读取文件内容（带行号） |
| `write_file` | 创建或覆盖文件 |
| `edit_file` | 精确替换文件中的文本片段 |
| `list_files` | 列出目录下的文件和子目录 |

### 规划工具 (s03/s04/s05/s07) — 7 个

| 工具 | 说明 |
|------|------|
| `todo` | 更新待办列表，追踪多步任务进度 |
| `subagent` | 启动子 Agent（隔离上下文，仅返回摘要） |
| `load_skill` | 按需加载技能的完整指令 |
| `task_create` | 创建任务到持久化任务板 |
| `task_update` | 更新任务状态/依赖关系 |
| `task_list` | 列出所有任务（含依赖图） |
| `task_get` | 获取单个任务详情 |

### 后台工具 (s08) — 2 个

| 工具 | 说明 |
|------|------|
| `background_run` | 后台异步执行长时间命令（如 `npm install`） |
| `check_background` | 检查后台任务执行状态 |

### 团队工具 (s09/s10/s11) — 8 个

| 工具 | 说明 |
|------|------|
| `spawn_teammate` | 创建持久化 teammate（独立线程运行） |
| `list_teammates` | 查看团队成员和状态 |
| `send_message` | 发送消息给 teammate |
| `read_inbox` | 读取并清空收件箱 |
| `broadcast` | 广播消息给所有 teammate |
| `idle` | 进入空闲轮询模式（自动认领任务） |
| `shutdown_teammate` | 发送关闭请求（协议握手） |
| `shutdown_response` | 响应关闭请求 |

### 隔离工具 (s12) — 6 个

| 工具 | 说明 |
|------|------|
| `worktree_create` | 创建 Git worktree 隔离环境 |
| `worktree_run` | 在 worktree 中执行命令 |
| `worktree_status` | 查看 worktree 的 git 状态 |
| `worktree_list` | 列出所有 worktree |
| `worktree_remove` | 移除 worktree（可同时完成任务） |
| `worktree_events` | 查看 worktree 生命周期事件 |

### 搜索工具 (Tavily) — 2 个

| 工具 | 说明 |
|------|------|
| `web_search` | 搜索网页，返回 AI 优化的摘要 + 来源链接 |
| `web_extract` | 提取指定 URL 的完整文本内容 |

> 需要设置 `TAVILY_API_KEY`，未设置时这两个工具不注册。

### 记忆工具 — 4 个

| 工具 | 说明 |
|------|------|
| `memory_save` | 保存记忆（LLM 主动或 `/remember` 触发） |
| `memory_read` | 读取记忆的完整内容 |
| `memory_search` | 搜索记忆和历史任务 |
| `memory_delete` | 删除过时或错误的记忆 |

### MCP 工具（动态）

通过 `mcp.json` 连接的 MCP Server 提供的工具会动态注册，名称格式：`mcp__<server>__<tool>`。

---

## Tavily 搜索

设置 `TAVILY_API_KEY` 即可启用联网搜索能力：

```bash
export TAVILY_API_KEY=tvly-xxx
python main.py
```

Agent 在需要时会自动调用：
- `web_search` — 搜索问题，获取实时信息
- `web_extract` — 阅读指定 URL 的完整内容

```
tinycode > 帮我查一下 FastAPI 最新版本是多少
  ╭─ search ──────────────────────────────────────╮
  │ FastAPI latest version 2026                   │
  ╰───────────────────────────────────────────────╯
  Answer: FastAPI 最新版本是 0.115.x...
```

---

## MCP (Model Context Protocol)

TinyCode 内置 MCP Client，可连接任意 MCP Server 动态获取外部工具。

### 配置

创建 `mcp.json`（项目级）或 `~/.tinycode/mcp.json`（全局）：

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
      "env": {}
    },
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": { "GITHUB_TOKEN": "${GITHUB_TOKEN}" }
    }
  }
}
```

也可通过 CLI 指定：

```bash
python main.py --mcp-config path/to/mcp.json
```

### 使用

```
tinycode > /mcp                    # 查看已连接的 server 和工具
tinycode > /mcp restart            # 重启所有 server
tinycode > 列出 /tmp 下的文件       # Agent 自动调用 MCP 工具
```

启动时 TinyCode 会自动搜索配置文件（`mcp.json` → `.tinycode/mcp.json` → `~/.tinycode/mcp.json`），连接所有 server 并注册它们的工具。

---

## 记忆系统 (Memory)

三层持久化记忆，让 Agent 跨对话记住项目上下文和用户偏好。类似 Claude Code 的记忆机制，**由 LLM 自主决定记什么、取什么**。

### 第一层：项目指令 (TINYCODE.md)

在项目根目录创建 `TINYCODE.md`，内容每次启动自动注入系统提示：

```markdown
# 项目规则

- 这是一个 FastAPI + PostgreSQL 项目
- 测试用 pytest，代码风格 black + ruff
- 不要使用 class-based views
- API 返回格式统一用 {"code": 0, "data": ...}
```

这是最简单也最有效的记忆层——告诉 Agent 你的项目是什么。

### 第二层：结构化记忆 (.tinycode/memory/*.md)

LLM 通过 `memory_save` 工具自主管理，4 种类型：

| 类型 | 存什么 | 什么时候存 |
|------|--------|-----------|
| `user` | 用户角色、技能、偏好 | 了解到用户信息时 |
| `feedback` | 用户纠正或确认的行为 | "不要这样做"、"对就这样" |
| `project` | 项目决策、截止日期、架构变更 | 了解到项目动态时 |
| `reference` | 外部资源位置（文档、仓库、看板） | 了解到外部系统时 |

**使用方式**：

```
# 显式要求记忆
tinycode > /remember 我是后端工程师，主要用 Python 和 Go

# Agent 自动记忆（检测到偏好/纠正时）
tinycode > 不要用 print 调试，用 logging
  ╭─ memory save ──────────────────────────────────╮
  │ [feedback] debugging-preference: 用户要求...    │
  ╰────────────────────────────────────────────────╯
  Saved memory 'debugging-preference' (feedback)

# 查看所有记忆
tinycode > /memory
  ╭─ Memory ───────────────────────────────────────╮
  │   Memories: 3                                  │
  │     user: 1                                    │
  │     feedback: 2                                │
  │   Episodes: 12 entries in 3 file(s)            │
  │   TINYCODE.md: found                           │
  ╰────────────────────────────────────────────────╯

# 删除过时记忆
tinycode > /forget old-decision
  Deleted memory 'old-decision'
```

**存储格式**：每条记忆是一个 `.md` 文件，带 YAML frontmatter：

```markdown
---
name: debugging-preference
description: 用户不喜欢用 print 调试
type: feedback
updated: 2026-03-24T10:30:00
---

用户要求不要用 print() 调试代码，应该使用 logging 模块。
Why: 用户认为 print 调试不专业，且容易遗留在代码中。
How to apply: 所有调试输出使用 logging.debug()，不要添加 print 语句。
```

`MEMORY.md` 索引始终加载到系统提示中，LLM 据此判断是否需要 `memory_read` 获取完整内容。

### 第三层：情景记忆 (.tinycode/memory/episodes/)

每次有意义的对话结束后**自动保存**任务摘要（无需用户干预）：

```json
{
  "timestamp": "2026-03-24T10:30:00",
  "task": "实现用户登录功能",
  "summary": "创建了 auth.py，使用 JWT，添加了 login/register 路由",
  "files_changed": ["auth.py", "models.py", "requirements.txt"],
  "tools_used": ["write_file", "bash", "edit_file"],
  "rounds": 8
}
```

通过 `memory_search` 可检索历史任务：

```
tinycode > 我之前是怎么实现登录的？
  ╭─ memory search ────────────────────────────────╮
  │ 登录                                           │
  ╰────────────────────────────────────────────────╯
  --- Episodes ---
  [2026-03-24T10:30] 实现用户登录功能
```

### 工作原理

```
启动时
  │
  ├─ 读取 TINYCODE.md → 注入系统提示
  ├─ 读取 MEMORY.md 索引 → 注入系统提示
  └─ 读取最近 3 条情景 → 注入系统提示
        │
对话中   │
  │      │
  ├─ LLM 看到 MEMORY.md 索引
  │  → 判断当前任务是否需要某条记忆
  │  → 如需要则调用 memory_read 获取完整内容
  │
  ├─ LLM 检测到用户偏好/纠正/项目信息
  │  → 自动调用 memory_save 保存
  │
  └─ 用户输入 /remember
     → 触发 Agent 执行 memory_save
        │
对话结束  │
  │
  ├─ 自动保存情景摘要到 episodes/
  └─ 重建系统提示（反映新增记忆）
```

---

## 技能系统 (Skills)

兼容 [skills.sh](https://skills.sh/) 生态——同一套技能可同时用于 Claude Code、Cursor、TinyCode。

技能是包含 `SKILL.md` 的目录，通过 `/skill-name` 调用。

### 安装技能

```bash
# 从 GitHub 安装（CLI 模式，安装后退出）
python main.py --install-skill vercel-labs/agent-skills
python main.py --install-skill vercel-labs/agent-skills --install-skill-global

# 交互模式中
tinycode > /skill-add vercel-labs/agent-skills
tinycode > /skill-add vercel-labs/agent-skills -g    # 全局安装
```

### 使用技能

```
tinycode > /skills                              # 列出已安装技能
tinycode > /code-review review main.py          # 调用技能 + 参数
tinycode > /frontend-design 做一个登录页          # 技能 + 参数
```

调用技能时，`SKILL.md` 全文 + 附带的 `reference.md` 和 `scripts/` 路径会注入到 LLM 上下文。

### 技能目录

按优先级搜索（项目级 > 全局 > 内置）：

```
.tinycode/skills/             # 项目级（默认安装位置，随项目走）
~/.tinycode/skills/           # 全局（-g 安装，跨项目通用）
skills/                       # 内置（随代码分发）
```

### 创建自定义技能

```
my-skill/
├── SKILL.md          # 核心指令（必须）
├── scripts/          # 辅助脚本（可选，Agent 可通过 bash 调用）
│   └── helper.py
├── reference.md      # 参考文档（可选，调用时自动附加）
└── LICENSE.txt       # 许可证（可选）
```

SKILL.md 格式：

```markdown
---
name: my-skill
description: 简短描述（显示在系统提示和 /help 中）
---

详细指令内容...
Agent 调用 /my-skill 时会看到这些内容。
可以包含规则、清单、代码模板、工作流程等。
```

---

## 支持的 Provider

### OpenAI 兼容协议

任何实现了 OpenAI Chat Completions API（含 function calling）的服务都可以使用：

| Provider | Base URL | 示例模型 |
|----------|----------|----------|
| OpenAI | `https://api.openai.com/v1`（默认） | `gpt-4o` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| Together | `https://api.together.xyz/v1` | `meta-llama/...` |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.1-70b-versatile` |
| 本地 vLLM | `http://localhost:8000/v1` | 自定义 |
| Ollama | `http://localhost:11434/v1` | `qwen2.5-coder` |

### Google Gemini

直接调用 Gemini API，支持原生 Function Calling：

```bash
python main.py -p gemini -m gemini-2.0-flash
python main.py -p gemini -m gemini-2.5-pro-preview-05-06
```

---

## 项目结构

```text
tinycode/
├── main.py            # CLI 入口、prompt_toolkit、Slash 命令、记忆集成
├── agent.py           # Agent 循环、Rich UI、权限、Spinner、中断处理
├── providers.py       # LLM Provider（OpenAI + Gemini，流式输出）
├── tools.py           # 工具聚合（注册所有模块的工具）
├── todo.py            # s03 TodoWrite（内存任务追踪）
├── subagent.py        # s04 子 Agent（隔离上下文）
├── skills.py          # s05 技能系统（skills.sh 兼容）
├── compact.py         # s06 上下文压缩（三层策略）
├── tasks.py           # s07 任务系统（持久化依赖图）
├── background.py      # s08 后台任务（守护线程）
├── team.py            # s09-s11 团队/协议/自主 Agent
├── worktree.py        # s12 Worktree 隔离
├── search.py          # Tavily 搜索（web_search + web_extract）
├── mcp_client.py      # MCP 协议客户端（JSON-RPC over stdio）
├── memory.py          # 记忆系统（结构化 + 情景 + 上下文构建）
├── skills/            # 内置技能目录
│   └── code-review/
│       └── SKILL.md
├── .tinycode/         # 运行时数据（自动创建）
│   ├── memory/        # 记忆存储
│   │   ├── MEMORY.md  # 记忆索引
│   │   ├── *.md       # 各条记忆
│   │   └── episodes/  # 情景记忆
│   └── skills/        # 项目级技能安装
├── mcp.json.example   # MCP 配置模板
├── .env.example       # 环境变量模板
├── requirements.txt   # Python 依赖
├── TINYCODE.md        # 项目指令（用户创建，可选）
└── README.md
```

---

## 配置项

### 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `TINYCODE_PROVIDER` | LLM Provider | `openai` |
| `TINYCODE_MODEL` | 模型名称 | `gpt-4o` / `gemini-2.0-flash` |
| `OPENAI_API_KEY` | OpenAI 兼容 API Key | — |
| `OPENAI_BASE_URL` | 自定义 Base URL | `https://api.openai.com/v1` |
| `GEMINI_API_KEY` | Google Gemini API Key | — |
| `TAVILY_API_KEY` | Tavily 搜索 API Key（可选） | — |
| `TINYCODE_MAX_ROUNDS` | 单次查询最大循环轮数 | `30` |

### CLI 参数

```bash
python main.py [OPTIONS]

  -p, --provider {openai,gemini}    LLM provider
  -m, --model MODEL                 模型名称
  --base-url URL                    API base URL
  --api-key KEY                     API key
  --max-rounds N                    最大循环轮数
  --mcp-config PATH                 MCP 配置文件路径
  --install-skill SOURCE            安装技能后退出
  --install-skill-global            全局安装技能
```

### 项目文件

| 文件 | 位置 | 说明 |
|------|------|------|
| `TINYCODE.md` | 项目根目录 | 项目指令，每次启动注入系统提示 |
| `mcp.json` | 项目根目录 | MCP server 配置 |
| `.tinycode/` | 项目根目录 | 运行时数据（记忆、技能、任务等） |

---

## 致谢

- 架构参考 [Learn Claude Code](https://learn.shareai.run/zh/)（从 0 到 1 构建 AI 编程 Agent）
- CLI 交互灵感来自 [Claude Code](https://docs.anthropic.com/en/docs/claude-code)
- 技能生态兼容 [skills.sh](https://skills.sh/)
- 搜索能力由 [Tavily](https://tavily.com/) 提供
- 外部工具集成基于 [MCP](https://modelcontextprotocol.io/) 协议
