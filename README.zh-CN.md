# 📚 学术论文下载 Skill

[English README](./README.md)

这是一个实用的 AI Skill，用于**通过 Elsevier/Scopus、SerpAPI 谷歌学术、Crossref 和 Springer Nature 检索论文**，并根据 DOI/标题**自动下载全文**，流程如下：

1. 未指定搜索源时，先向用户列出 Scopus（Elsevier）、谷歌学术（SerpAPI）、Crossref 和 Springer Nature，搜索四个来源并合并去重 DOI；指定来源时仅使用指定来源。
2. 优先走 Unpaywall（合法 OA）下载。
3. 普通下载先尝试 Unpaywall。未取得 PDF 时，自动按 DOI 核对 PMC 官方记录并尝试下载全文；只有文章页时保留链接，再按配置决定是否调用 Sci-Hub。

> 适用于 AI 对话场景（如“下载一批”“下载最新论文”）以及自动化 Agent 流程。

## ✨ 功能特点

- 🔎 按关键词/标题/原始查询语句检索 Scopus
- 🔎 通过 SerpAPI 检索谷歌学术、提取 DOI；默认搜索四个来源并记录来源信息
- 🧾 返回结构化条目（DOI/title/year/source/cited_by）
- ⬇️ 基于 DOI 自动下载
- 🟢 Unpaywall 优先（开放获取优先）
- 🛟 可选 Sci-Hub fallback
- 🧠 支持自然语言意图映射：
  - `few`（几篇/一些）
  - `batch`（一批）
  - `max`（尽可能多）
  - `latest`（最新/近几年）

## 🧩 仓库结构

- `SKILL.md` - Skill 行为与策略映射
- `agents/openai.yaml` - Agent 界面元信息
- `scripts/search_crossref.py` - Crossref 元数据检索与 DOI 导出（无需 API Key）
- `scripts/search_scopus.py` - Scopus 检索脚本
- `scripts/search_google_scholar.py` - SerpAPI 谷歌学术检索与 DOI 导出
- `references/multi-source-search.md` - 智能体多源搜索、合并 DOI、调用原下载流程的操作说明
- `scripts/download_open_access.py` - DOI 下载脚本（Unpaywall + fallback）
- `scripts/retry_failed_downloads.py` - 按上一轮报告重试失败 DOI
- `scripts/topic_batch_download.py` - 主题检索 + 数量/最新策略一体化下载

## 🚀 快速开始

### 1）获取 API 访问能力

#### Springer Nature

Springer Nature Meta v2 需要配置 `SPRINGER_NATURE_API_KEY`。

#### Crossref

只搜某个出版商时可用 `--publisher Wiley`，也支持其他 Crossref 会员名称或编号。只搜某本期刊时用 `--journal Science` 或 ISSN，再用 `--keywords` 指定论文主题。

下表是出版商快捷名称；单本期刊的编号见[完整刊名与 ISSN 表（CSV）](references/crossref-journals.csv)。

| `--publisher` | Crossref 会员编号 |
| --- | --- |
| Wiley | 311 |
| ACS | 316 |
| RSC | 292 |
| AAAS | 221 |


可以直接说“只用 Crossref 搜索钙钛矿太阳能电池论文”。搜索无需注册或配置 Key；可选设置 `CROSSREF_MAILTO` 向 Crossref 提供联系邮箱。下载全文沿用原有配置。[Crossref 官方 API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)

#### Elsevier / Scopus API Key

1. 注册 Elsevier 开发者账号：<https://dev.elsevier.com/>
2. 在账号中创建 API Key。
3. 确认该账号/API Key 具备 Scopus Search API 权限（通常依赖机构订阅授权）。

#### SerpAPI API Key

在 <https://serpapi.com/> 获取 API Key，用于谷歌学术搜索。Crossref 无需搜索 Key。

#### Unpaywall 邮箱

Unpaywall API 需要 email 参数，真实邮箱或虚拟邮箱均可。

### 2）配置环境变量

```bash
export ELSEVIER_API_KEY="你的_elsevier_api_key"
export SERPAPI_API_KEY="你的_serpapi_api_key"
export UNPAYWALL_EMAIL="你的真实或虚拟邮箱@example.com"
```

### 3）通过脚本或 AI 对话使用

#### 方式 A：直接运行原有 Scopus 脚本

下面的 `topic_batch_download.py` 命令仍只使用 Scopus。默认多源搜索由智能体按照 `SKILL.md` 和多源操作说明协调，再调用原来的 DOI 下载脚本。

```bash
# 下载某方向“最新一批”论文
python3 scripts/topic_batch_download.py \
  --keywords "pedestrian simulation" \
  --quantity-mode batch \
  --latest \
  --outdir ./downloads
```

```bash
# 下载“最新 5 篇”
python3 scripts/topic_batch_download.py \
  --keywords "pedestrian simulation" \
  --latest \
  --target 5 \
  --outdir ./downloads_latest_5
```

#### 方式 B：与 AI 对话（示例）

- “帮我下载一批行人仿真论文”
- “帮我下载 5 篇建筑疏散仿真最新论文”
- “帮我尽可能多下载最新人群仿真论文”

Skill 会把这些词自动映射成可执行策略（`few`/`batch`/`max` + `latest` 年份过滤）。

## 🤖 自动化 Agent 流程

原有 Scopus 单源脚本可使用 JSON 输出接入流水线：

```bash
python3 scripts/topic_batch_download.py \
  --keywords "building pedestrian evacuation simulation" \
  --latest \
  --quantity-mode batch \
  --json --out ./summary.json \
  --outdir ./downloads
```

后续可解析 `summary.json` 获取下载路径、状态和 DOI 列表。

## 重试失败的论文

上传上一次下载的 JSON 报告，输入 **“重试上次失败的论文”**。已成功的 DOI 会跳过，重试无需重新搜索，也不消耗 SerpAPI 额度。只有失败 DOI 清单时也可以直接提供。重试默认只查开放副本。

```bash
python3 scripts/retry_failed_downloads.py --retry-report ./summary.json --outdir ./downloads --json --out ./retry-results.json
```

若一次运行生成了多份下载报告，可重复传入 `--retry-report`。若只有每行一个 DOI 的文本文件，用 `--doi-file ./dois.txt`。给重试结果使用新文件名，以便与上轮报告核对。

## 🧷 可选：安装 Sci-Hub fallback 工具

```bash
uv tool install git+https://github.com/Oxidane-bot/scihub-cli.git
```

`download_open_access.py` 的 fallback 解析顺序：

1. 自定义 `--scihub-cmd`
2. PATH 中本地 `scihub-cli`
3. `uvx --from git+https://github.com/Oxidane-bot/scihub-cli.git scihub-cli`

## 🔌 打包、安装和调用

Skill 压缩包的根目录包含 `SKILL.md`，并附带脚本、操作说明、智能体配置、公共 CA 证书包及相应许可证。

**WorkBuddy：** 在“技能 → 添加技能 → 上传技能”选择该 ZIP，安装并启用。通过宿主提供的技能选择入口选中它，再输入“帮我下载一批行人仿真论文”。具体斜杠调用名称以当前客户端显示为准，`openai.yaml` 不会注册跨产品通用的斜杠命令。[官方安装说明](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)

**Codex：** 将包内文件解压到用户级技能目录 `~/.agents/skills/sci-papers-downloder/`，使该目录下直接包含 `SKILL.md`。也可以在支持附件的客户端上传 ZIP，明确要求智能体解压并安装到技能目录；仅附加压缩包不代表已经安装。CLI/IDE 可用 `/skills` 选择，或输入：

```text
$sci-papers-downloder 帮我下载一批行人仿真论文
```

显示名称与技能标识均设置为 `sci-papers-downloder`。`agents/openai.yaml` 用于读取该配置的宿主；核心行为由 `SKILL.md` 决定。[官方技能说明](https://learn.chatgpt.com/docs/build-skills)

首次运行需要可用的 Python 3。按主题检索时，配置所选搜索源的 API Key，下载需要 Unpaywall 邮箱。Windows PowerShell 可设置：

```powershell
$env:ELSEVIER_API_KEY = "你的_elsevier_api_key"
$env:SERPAPI_API_KEY = "你的_serpapi_api_key"
$env:SPRINGER_NATURE_API_KEY = "<your_springer_nature_key>"
$env:UNPAYWALL_EMAIL = "你的邮箱@example.com"
```

凭证必须在智能体执行脚本的环境中生效，仅在另一个终端设置可能不会传给已打开的客户端。若凭证缺失或来源失败，智能体会列明原因并继续可用的已选来源；不能把这种情况声称为“全部来源已搜索”。Sci-Hub fallback 保持原来的可选配置及默认行为。

默认执行时，智能体先说明：“本次将使用 Scopus（Elsevier）、谷歌学术（SerpAPI）、Crossref 和 Springer Nature 搜索，合并去重 DOI 后使用原有下载流程。”无需用户再次选择来源。

## ⚖️ 合规与伦理说明

- 默认优先使用 Unpaywall 合法开放资源。
- 如启用 fallback，请确保符合本地法律、机构政策与出版商条款。
- 本仓库仅用于科研流程自动化。

## 📄 许可证

Skill 源码使用 MIT 许可证。公共 CA 证书的来源和许可随包提供。[源码许可证](./LICENSE) · [证书包说明](./certificates/NOTICE.md)

## 新增：通过 SerpAPI 搜索谷歌学术并提取 DOI

`scripts/search_google_scholar.py` 用于搜索和提取 DOI。默认多源搜索通过原有 DOI 下载入口获取全文。

无需额外 Python 依赖。在 [SerpAPI](https://serpapi.com/) 获取 API Key 后，
在 Windows PowerShell 中设置（当前窗口有效）：

```powershell
$env:SERPAPI_API_KEY = "你的_serpapi_api_key"
```

macOS/Linux 使用 `export SERPAPI_API_KEY="你的_serpapi_api_key"`。
仅搜索不需要 Elsevier Key 或 Unpaywall 邮箱；下载仍按上面的原有方式配置。
以下命令中的 `python` 请换成你环境中可用的 Python 3 命令。

```bash
# 1. 搜索谷歌学术，输出元数据和 DOI 文件
python scripts/search_google_scholar.py --keywords "pedestrian simulation" --count 20 --json --out scholar_results.json --doi-out scholar_dois.txt

# 2. 将 DOI 文件交给原来的下载脚本，使用其原有下载流程
python scripts/download_open_access.py --doi-file scholar_dois.txt --outdir ./downloads --scihub-fallback auto
```

搜索脚本本身不会下载或调用下载器。`--doi-out` 导出每行一个 DOI，过滤缺失值并按大小写不敏感去重；JSON 仍保留无 DOI 的论文。如果 DOI 文件为空，先检查搜索结果，无需执行下载命令。

明确要求谷歌学术时只使用该搜索入口；未指定来源时使用 Scopus、谷歌学术、Crossref 和 Springer Nature，按 `references/multi-source-search.md` 合并去重 DOI 后交给原下载流程。数量上限针对整个任务，重复 DOI 只下载一次。

搜索参数说明：

- `--keywords`、`--title`、`--doi`、`--query` 四选一。`--query` 使用谷歌学术语法，不接收 Scopus 表达式；标题引号搜索不保证严格匹配。
- `--count` 是跨页扫描上限，不是成功下载篇数；每页最多 20 条，分页会增加 SerpAPI 请求及可能的配额消耗。
- `--latest` 默认筛选最近三年，`--from-year` 优先。默认按已取回结果的年份降序排列，不保证覆盖全库最新论文；普通搜索按相关性排列。可选 `--sort date` 还会限制为最近一年新增的文章，不适合完整的多年检索。
- DOI 只从明确的字段或结果/资源链接中提取，不猜测、不额外调用 DOI 补全服务。资源链接仅保留为元数据。
- `--doi-out` 可独立使用，不要求 `--json`；不要与元数据的 `--out` 使用同一路径。

离线验证：`python -m unittest discover -s tests -v`。
接口说明见 [SerpAPI 官方文档](https://serpapi.com/google-scholar-api)。
