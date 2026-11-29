# LiveFind RAG 接入

已有 Chatflow 负责抽取预算、类目和偏好。后端查 SQLite 得到符合硬条件的候选，Workflow 可同时检索商品资料与独立主播讲解，从合格候选的来源原文中摘录依据。这样可以对比三种方案：规则检索、Dify 抽取加标签排序、Dify 抽取加 RAG。

以「200 元以内的外套，想能叠起来塞进包里方便带走」为例。现有标签有「轻薄」「防晒」，没有「可收纳」。6 号外套的资料写了「带帽檐的连帽轻便款，可折叠收纳。」用这条任务看知识检索能否补回标签没表达的特点。

```text
用户问题 → 已有 Chatflow 抽取条件 → Python 查当前直播间的合格商品
       → Dify 知识检索 → 与合格商品取交集 → LLM 选商品并摘录已有描述
       → Python 校验 ID 和证据 → 网页商品卡与来源链接
```

## 1. 在 Dify 建商品知识库

1. 在仓库目录运行 `python3 export_rag_catalog.py --output /tmp/livefind-rag-catalog.txt`。脚本从网页所用的 SQLite 导出 43 条商品记录。源文档开头是 `product_id`，后面是类目、描述、标签、已知规格和来源。价格与库存由 SQLite 管理。若通过 `LIVEFIND_DB_PATH` 启动网页，导出时使用相同的配置。
2. 打开 Dify 的 **Knowledge / 知识库**，创建 **Classic Knowledge Base / 经典知识库**，命名 `LiveFind 商品资料`，上传这一个 `.txt` 文件。选通用分段和自定义分隔符，填 `===LIVEFIND_PRODUCT===`，最大分段长度先设 `800`，重叠设 `0`。在分段预览确认**每段是一件商品，每段保留 `product_id:` 那一行**。如果当前界面合并不同商品，改用 `python3 export_rag_catalog.py --output /tmp/livefind-rag-products.zip`，解压后分批上传单品文件，一件一份。
3. 索引选择 **High Quality / 高质量**，选你工作区可用、支持中文的文本 Embedding 模型。检索先用 **向量检索** 或 **混合检索**，Top K 从 `10` 开始，分数阈值先关闭。首轮记下模型和配置，调参时一次只改一个项。只有一个房间，使用该房间专属知识库。多房间时可再加 `room_id` 文档元数据。
4. 索引完成后到知识库的检索测试页，输入「能折起来塞进包的外套」。查看返回内容里是否有 `product_id: uniqlo-485671` 和「可折叠收纳」。如果这一步没找到，先看文档是否完整入库、是否被切掉了 ID，再调整检索配置。

[Dify 经典知识检索的输入、Top K 和输出](https://docs.dify.ai/en/cloud/use-dify/nodes/knowledge-retrieval)

## 2. 新建 Workflow 并配置五个节点

在 **Studio → 创建应用**里选 **Workflow**，命名 `LiveFind 商品证据 RAG`。按下表配置。已有条件抽取 Chatflow 是另一个应用。

| 节点 | 你要填写的内容 |
| --- | --- |
| **用户输入 / Start** | 新增必填的 `query` 和 `eligible_json`，两项都选 **Paragraph / 长文本**。如果有最大长度设置，`query` 至少 `800` 字符，`eligible_json` 至少 `12000` 字符。后端会将筛过的商品编码成 JSON 文本。 |
| **Classic Knowledge Retrieval / 经典知识检索** | Query Text 选 `Start → query`。知识库选刚建的 `LiveFind 商品资料`。 |
| **Code / 候选校验** | 选择 Python，粘贴 [代码](dify-rag-code.py)。输入 `retrieved` 绑定知识检索的 `result`，`eligible_json` 绑定 Start 的同名变量。声明四个 **String** 输出：`retrieved_ids_json`、`candidates_json`、`retrieved_evidence_refs_json`、`retrieved_synthetic_ids_json`。最后一项供模拟规格测试库使用。 |
| **LLM / 商品排序与依据** | System 粘贴 [排序提示词](dify-rag-prompt.txt)。User 消息写两行，第一行标签「顾客需求」后用变量选择器插入 `Start → query`，第二行标签「合格候选资料」后插入 `Code → candidates_json`。选支持中文的聊天模型，输出使用文本。 |
| **Output / 输出** | 添加 `retrieved_ids_json` 和 `retrieved_evidence_refs_json`，绑定 Code 的同名输出。添加 `recommendations_json`，选 `LLM → text`。仅检索商品描述的旧版 Workflow 可以继续只返回原来的两个输出。 |

「候选校验」先取检索 ID 和合格商品 ID 的交集，再把最多 8 件商品的描述，以及检索到的独立讲解片段交给 LLM。价格、库存、在售由本地代码判定。Python 在各自的原始来源里核验摘录：商品资料回查 SQLite 描述，主播讲解回查讲解原文与 `evidence_id`。遇到无召回或输出格式错误时，规则排序仍可用。

LLM 优先摘录相关的完整原句。若返回不足 8 个字符的短摘录，后端可在同一商品的原文里唯一定位时补回所在句子。空摘录、重复出现或截去否定词的短摘录仍会被拒绝。找货结果的 `rag.expanded_evidence_count` 记录补回了几条。现有 Workflow 的输入和输出字段不需要改。

[Dify Code 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/code) · [Dify Output 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/output)

## 3. 先在 Dify 预览，再接网页

在 Workflow 的试运行里，把这句填到 `query`：

```text
200元以内的外套，想能叠起来塞进包里方便带走
```

把这一行填到 `eligible_json`：

```json
[{"product_id":"uniqlo-485671","name":"优衣库 便携防紫外线连帽外套","description":"带帽檐的连帽轻便款，可折叠收纳。品牌目录列有防紫外线及防泼水特性，货号 485671。"}]
```

在输出里检查 `retrieved_ids_json` 含 `uniqlo-485671`，`recommendations_json` 含此 ID 和描述中的连续原文。再把 `eligible_json` 改成 `[]`，检索仍可能找到它，但最终模型结果应该是 `[]`。

发布 Workflow，在它的 **API Access** 创建这一个 Workflow 的应用 Key，然后在运行 LiveFind 的同一个 Bash 终端配置两把 Key。输入时终端不会回显。`DIFY_API_KEY` 给需求抽取 Chatflow，`DIFY_RAG_API_KEY` 给新 Workflow。

```bash
cd /root/projects/LiveFind
export DIFY_BASE_URL=https://api.dify.ai/v1
read -rsp 'Chatflow 应用 Key: ' DIFY_API_KEY; printf '\n'
read -rsp 'RAG Workflow 应用 Key: ' DIFY_RAG_API_KEY; printf '\n'
export DIFY_API_KEY DIFY_RAG_API_KEY
python3 -m livefind.server
```

在网页发上面的便携外套问题，检查 6 号是否进前三、商品卡是否出现「查看依据」。也可从另一个终端调用 `/api/chat`，检查实际的 `rag.status`、`rag.retrieved_ids`、`rag.eligible_retrieved_ids` 和 `rag.evidence`。`/api/health` 的 `rag_configured` 只表示启动时有配置。`rag.status=ok` 且有已验证证据，才说明 RAG 确实影响了这轮。

| 结果 | 下一步 |
| --- | --- |
| `no_eligible_products` | 本地没有符合硬条件的商品，本轮未调用 Workflow |
| `no_eligible_retrieval` | 看检索结果里是否没有目标商品，或者所有目标都在硬筛选时被排除 |
| `no_verified_evidence` | 检索到了合格商品，但模型未给出可使用的依据。检查模型是否忽略原文或引用了错误的商品 |
| `invalid_generation` | 检索结果仍可用于诊断。检查 LLM 返回是否为合法 JSON 数组 |
| `http_401` / `workflow_failed` / `invalid_response` | 检查是否使用新 Workflow 的 Key、是否已发布、Output 字段名和 Dify 运行详情 |
| `network_error` | 检查网络与工作流耗时。Python 客户端设置了 18 秒请求超时参数，前置 Chatflow 另有一次调用 |

[Dify Workflow 发布运行接口](https://docs.dify.ai/en/api-reference/workflow-runs/run-workflow)

## 4. 做规则、抽取、RAG 三组对照

在已经配置两把 Key 的 Bash 终端运行。可以停掉网页进程后执行，脚本不依赖网页。

```bash
python3 evaluate_dify.py --mode all \
  --cases data/rag_eval_seed.json \
  --output /tmp/livefind-rag-comparison.json
```

三组共用商品快照和硬条件。规则组用本地解析和标签排序。抽取组调用 Chatflow 后做标签排序。RAG 组复用同轮 Chatflow 的输出，再调用 Workflow。这样 B 和 C 的差值能更直接反映 RAG 的作用。对比时记录模型和 Prompt 版本。脚本将缓存的抽取耗时计入 RAG 核心耗时，结果不含浏览器渲染。

| 指标 | 怎样读 |
| --- | --- |
| 命中率 Hit@3 | 在有可接受商品的任务里，前三至少命中一件的比例 |
| 检索命中和合格检索命中 | 目标是否进入知识检索结果，经过商品资格过滤后是否仍保留。两项只在有正例且拿到检索输出的轮次统计 |
| 约束符合率 | 返回卡是否满足人工标注的预算、品类、规格等条件。与无结果正确率一起看 |
| 依据与拒绝 | 多少张卡经原文校验获得依据，多少条生成的候选被丢弃。原文一致性由程序检查，依据是否真正回答需求需要人工抽查 |
| P95、模型 token 数、失败次数 | 评估两次模型调用增加的等待、所计 token 和失败情况。小样本 P95 只能作开发参考，不能用于承诺线上延迟 |

目前的 `rag_eval_seed.json` 是开发样例。面试前建议另外标注 20～30 个任务，留一批未用于调参的题。每道题写下可接受商品及页面依据。包括带口袋、可收纳、裤脚长度等细节题，也包括精确品类、无货、预算边界及追问。

## 5. 用独立测试库验证补充规格

`data/rag_synthetic_evidence.json` 给当前 43 件商品各补一条模拟规格。它们是虚构测试数据。原商品事实、价格、库存和来源保持原样，默认导出与公网找货接口不使用这些规格。

```bash
python3 export_rag_catalog.py --include-synthetic --output /tmp/livefind-rag-synthetic.txt
python3 evaluate_rag_synthetic.py
```

第一条命令生成完整导入文件，每件商品仍分成一段，新增字段为「模拟补充规格（仅测试）」。第二条用预设召回与摘录验证候选交集、引用核验和展示标签。脚本分别统计前三命中、预期测试事实覆盖，以及超预算目标是否被排除。这个离线结果不衡量实际模型的召回率。

实测 Dify 时，把导出的文件加到新的测试知识库，复制现有 RAG Workflow 并把检索节点切到该库。复制此页链接的 Code 和提示词到测试 Workflow，确认 Code 节点声明了 String `retrieved_synthetic_ids_json`，在最终 Output 中绑定这个同名结果。保留原有的 `retrieved_ids_json` 与 `recommendations_json`。发布测试 Workflow 后，用专用的应用 Key 运行：

```bash
export DIFY_BASE_URL=https://api.dify.ai/v1
read -rsp '测试 RAG Workflow Key: ' DIFY_TEST_RAG_API_KEY; printf '\n'
export DIFY_TEST_RAG_API_KEY
python3 evaluate_rag_synthetic.py --live
```

两组使用同一 SQLite 快照和规则解析。测试补充规格只有在知识库检索到对应商品、且逐字摘录通过后端校验时才显示。测试依据标为「仅测试」，不会附上真实品牌链接。实测结果仅用于说明在合成资料上补充证据的效果。

## 6. 接入独立主播讲解

主播讲解可以提供商品目录没有的细节，例如纽扣能否全部解开、口袋怎么使用、收纳袋尺寸。首版知识库导出的是商品目录资料，包含商品介绍、已知规格、标签和来源。`--include-synthetic` 版本曾给目录追加模拟规格，用于测试证据补充。

`data/rag_anchor_evidence.json` 为当前 43 件商品各保留一段模拟主播讲解。每段使用 `product_id` 绑定商品、分配稳定的 `evidence_id`，并通过 `is_demo` 标注演示数据。文案按商品特点编写，包含镜头演示、穿搭场景或对观众提问的回答。其中的尺寸、结构和穿着感受均按演示讲解处理。接入真实转写时，可配置 `LIVEFIND_RAG_ANCHOR_EVIDENCE_PATH`，让后端和导出脚本读取同一份原文。可选 `source_url` 应链接到具体视频或转写记录。

1. 运行 `python3 export_rag_catalog.py --anchor-only --output /tmp/livefind-rag-anchor-evidence.txt`。把文件上传到 Dify 的「主播讲解」知识库。如果该库已有三条试用记录，用这份完整文件替换试用文档。通用分段的分隔符填 `===LIVEFIND_PRODUCT===`，最大长度设为 800，重叠设为 0。预览确认共 43 段，每段都有 `product_id:`、`evidence_id:` 和 `讲解原文 JSON:`。
2. 在现有商品证据 RAG Workflow 的**同一个知识检索节点**选中商品资料库和主播讲解库。更新上面链接的 Code 和 LLM 提示词，并把 `retrieved_evidence_refs_json` 从 Code 绑定到最终 Output。Start 继续只接收 `query` 和 `eligible_json`。
3. 预览「160 元以内找外套，纽扣能从领口到下摆都解开」。如果召回 `uniqlo-447411` 的讲解，预期 `recommendations_json` 带回 `host-demo-447411-buttons` 及讲解原文。发布后在找货工具确认 `rag.source_evidence` 和商品卡的 `reason_source_type: host_transcript`。

后端只采用这次已召回、属于同一 `product_id`、且逐字属于已登记讲解的摘录。模型漏填推荐项的 `evidence_id` 时，如果原有资料无法核验引文，后端可从本轮已召回的讲解中唯一匹配并补上 ID。`retrieved_evidence_refs_json` 仍需传给后端。商品卡标明讲解来源及是否演示。若希望讲解补证一个已有的匹配标签，可在记录里用 `term_evidence` 将标签映射到一段精确原文；只有当最终摘录覆盖该文本，才会消除对应的待核实状态。讲解不会影响预算或在售过滤。库里没有相关讲解时，继续使用已有商品资料。
