# LiveFind 的 Dify 接入与面试交付手册

当前 Demo 使用 43 条 [公开天猫商品记录](catalog.md)、规则找货、会话状态、商品卡和定位交互。Dify 补充口语需求提取，规则和模型可以在同一商品池上做对照。模型调用状态可通过接口和评测报告查看。

## 1. 先定义产品行为

| 项目 | V1 决策 | 验收要点 |
| --- | --- | --- |
| 范围 | 已进入某个服装直播间、有找货意图的观众 | 仅从当前直播间商品池找货 |
| 模型职责 | 从本轮文字提取有用条件，补充系统能理解的标签 | 哪些表述能归一为通勤、防晒、小个子；哪些信息较弱、不能推断 |
| 硬条件 | 当前房间、价格、在售、商品级库存、尺码和颜色 | 检查预算边界和商品资格。指定颜色尺码的库存通过 SKU 接口查询 |
| 多轮 | 同品类追问复用上一轮条件。明确换品类时，保留预算，清除上个品类的颜色、尺码和偏好，再应用本轮条件。 | 改预算、取消颜色、切换品类和重开任务的可预期行为 |
| 失败 | Dify 不可用时按规则查找；合格商品为空时给出放宽条件的提示 | 哪些情况需要下一轮澄清，怎样区分没商品和系统没理解 |
| 防晒 | 「大太阳穿」等场景优先推荐有防晒依据的商品；缺证据时展示满足其余条件的商品并提示防晒待确认。明确要求防晒时仍筛除没有防晒依据的商品。 | 运动上衣仅有运动依据时，场景问法可以返回候选，明确要求防晒的问法应返回无结果 |
| 成功 | 找货返回至少一件满足已识别条件的商品 | 核对商品卡和对应依据 |

刷新网页可开启新会话。 [产品说明与验收结果](product-brief.md)

## 2. 在 Dify 建立 Chatflow

使用 [Parameter Extractor 节点配置](parameter-extractor.md) 搭建「用户输入 → Parameter Extractor → Code → Answer」。下面保留兼容现有 LLM 文本抽取应用的配置方式，其中旧 Prompt 的价格由规则直接解析。

1. 在 Dify 工作区打开 **Integrations → Model Provider**（不同版本入口名称可能略有差异），选一个已授权、能稳定处理中文且支持普通聊天输出的模型。若需要自带提供商 Key，在提供商设置页配置。记下提供商、模型全名、版本和配置时间。模型提供商 Key 用于 Dify 调模型，下面生成的应用 API Key 用于 LiveFind 调 Dify。 [模型提供商配置](https://docs.dify.ai/en/cloud/use-dify/workspace/model-providers)
2. 在 **Studio** 中从空白创建 **Chatflow**，命名 `LiveFind 条件抽取 v1`。画布连成 **用户输入 → LLM → 回答**。LiveFind 的服务调用 Chatflow 的 `/chat-messages`，自定义输入保持为空。 [Chatflow 应用类型](https://docs.dify.ai/en/cloud/use-dify/build/workflow-chatflow) · [Chatflow API](https://docs.dify.ai/en/api-reference/guides/chatflow)
3. 把 LLM 节点命名为「抽取本轮条件」，选择上一步验证的模型。初始用低温度（如果模型提供此参数，可先用 `0` 或 `0.2`），关闭记忆和视觉。System 粘贴 [Prompt 初稿](dify-prompt-v1.txt)。在 User 消息里通过变量选择器选 **用户输入的 `query`**，变量通常显示为 `userinput.query`，部分版本显示 `sys.query`。避免手写节点 ID。 [LLM 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/llm)
4. 在「回答」节点中选择「抽取本轮条件 → `text`」，回答内容只保留这一个变量。当前使用纯文本 JSON，后端检查字段和值。 [Answer 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/answer)
5. 在 Preview 中逐条调试下方的样例。打开运行详情，核对 LLM 节点确实收到了原话，Answer 没有多余文案。点击 **Publish**，进入 **API Access / Service API**，使用页面给出的 API Base URL，并生成该应用的 API Key。保存一张工作流截图与一个测试运行截图，避免截入密钥。 [发送消息接口](https://docs.dify.ai/en/api-reference/chat-messages/send-chat-message)

| 预览输入 | 要检查的结果 |
| --- | --- |
| 在太阳底下排队不容易晒着的外套，200元以内 | `category=外套`，`terms` 包含 `防晒`，没有价格字段 |
| 我一米五出头，坐办公室穿的裤子，150元以内 | `category=裤装`，`terms` 含 `小个子` 和 `通勤`，没有猜测尺码 |
| 有没有浅色、适合夏天的？ | `color_group=浅色`，`terms` 包含 `夏天`，没有猜品类和预算 |
| 颜色不限，预算改成100 | `{}`，预算改为 100、清除颜色由 LiveFind 后端执行 |
| 20元以内的外套 | 只需 `category=外套`。是否有货由商品池决定 |

V1 的产品链路为「网页输入 → Python 调 Dify → 校验模型输出 → 更新会话 → 过滤商品 → 标签排序 → 卡片定位」。后端只把当前一句发给 Dify，自己维护会话中的预算等约束。Dify 回包合法时也可能没有新增信息。例如单独修改预算返回 `{}`。验收时同时检查模型状态和商品结果。

## 3. 连接本地 Demo

下面命令以 Bash 为例。`DIFY_BASE_URL` 用你在应用 API Access 看见的值，Cloud 常用 `https://api.dify.ai/v1`。请在终端的隐藏输入提示中粘贴 Key。

```bash
cd /root/projects/LiveFind
export DIFY_BASE_URL=https://api.dify.ai/v1
read -rsp 'Dify 应用 API Key: ' DIFY_API_KEY
export DIFY_API_KEY
printf '\n'
python3 -m livefind.server
```

另开终端执行下面两条，再打开 `http://localhost:8765` 重现同一个任务并点击「定位商品」。

```bash
curl -sS http://127.0.0.1:8765/api/health
curl -sS http://127.0.0.1:8765/api/chat \
  -H 'Content-Type: application/json' \
  --data '{"query":"想要一件在太阳底下排队不容易晒着的外套，200元以内"}' \
  | python3 -m json.tool --no-ensure-ascii
```

验收时 `/api/health` 的 `dify_configured` 应为 `true`，`/api/chat` 的 `dify.status` 应为 `ok`，并核对 `state.terms` 是否包含 `防晒`，商品中是否出现 6 号优衣库便携防紫外线连帽外套。第二轮 curl 在请求 JSON 加上首轮响应中的 `session_id`，或者直接在网页同一会话追问。记录初次带预算、下一轮追问保留预算、明确改预算和无结果各一次。

| 状态 | 检查方法 |
| --- | --- |
| `not_configured` | Key 和 URL 必须在启动 Python 的同一 shell 环境可见。修改变量后重启服务 |
| `http_401` / `http_403` | 检查应用 Key 是否由该应用生成、权限是否有效 |
| `http_404` | 检查 Base URL、`/v1` 是否缺少或重复，以及是不是误建成 Workflow |
| `http_429` / `http_5xx` | 看 Dify 运行日志、供应商额度和限流。保留本地兜底结果 |
| `network_error` | 检查 Demo 主机能否访问 Dify、代理和超时。一轮 HTTP 请求的超时参数为 8 秒 |
| `invalid_response` | 在 Preview 检查 Answer 变量与 JSON 字段。不要在 Answer 里拼问候语或商品文案 |

## 4. 用同一批题比较规则版与 Dify 版

仓库提供 [种子评测题](../data/dify_eval_seed.json)，用于在演示商品池上复现规则与 Dify 抽取的对照。`D02` 和 `D03` 对应 Prompt 里的示例，属于开发题。运行对照时使用同一商品快照，记录模型全名、Prompt 版本、测试文件和日期。

1. 在表格里为每题填写原话、类别、硬约束、可接受商品 ID、需要覆盖的偏好、标注依据。无结果题用空 ID 列表。多轮题为每轮分别标注。需要人工逐条审核；能找到多件合格商品时可标多个 ID。避免用待评系统自己筛出的商品当标准答案。
2. 用不带凭据的规则模式跑基线。在有凭据的 shell 运行双组比较。脚本复用网页背后的检索与抽取函数，记录每轮实际状态、模型字段、返回商品和耗时。对照试验只改是否调用 Dify。

   ```bash
   python3 evaluate_dify.py --output /tmp/livefind-rules.json
   python3 evaluate_dify.py --mode both --output /tmp/livefind-comparison.json
   # 自己标注的冻结题集可用 --cases /path/to/holdout.json 传入
   ```

3. 查看汇总和逐条明细。有任何 `status` 不是 `ok` 时脚本返回非零，报告仍会保存。观察兜底表现时可单独列出这些轮次；做模型能力对比时，先修复连接故障或披露混合了规则兜底。

| 指标 | 算法与用途 |
| --- | --- |
| 硬条件状态正确率 | 期望字段都正确的轮次 ÷ 总轮次。看预算、品类、尺码、多轮继承等是否处理正确 |
| 预期偏好覆盖 | 所有标注偏好都出现在搜索状态的轮次 ÷ 标有偏好的轮次。误加偏好另人工抽查 |
| Hit@3 | 前三中至少一件命中人工标注的轮次 ÷ 有正例轮次。无结果题单列 |
| 无结果正确率 | 正确返回空列表的轮次 ÷ 标注无结果的轮次 |
| 商品卡约束符合率 | 满足人工标注硬约束、在售、有库存且字段与快照一致的卡 ÷ 返回总卡数。与无结果率联读 |
| 延迟与成本 | 脚本统计后端核心处理 P95，包含模型调用，未包含页面渲染。若 Dify 回包含 token 则汇总。成本用后台计费或模型单价核对；缺少数据记缺失 |

## 5. 做一次能在面试中复盘的迭代

1. 选一例真实失败，将 `query → Dify 输出 → 合并后的状态 → Top-3 → 原始商品资料` 抄成一行。标明使用的商品快照与版本。
2. 判断根因。模型没输出 `防晒` 属于理解问题；输出有 `防晒`，商品没有对应资料属于数据问题；资料有且符合硬条件但商品不在前三属于排序问题；没生成卡片可能是资格过滤或编号映射；`network_error` 属于依赖异常。
3. 一次只改一项。对于理解问题可以添加一个真实反例和边界，例如“身高可以影响版型偏好，不能直接推断尺码”。对于后端误解析“预算改成 100”，应修改本地解析并回归检查。当前支持两位小数金额，并区分「低于」和「以内」。归因时单独记录本地规则的改进。
4. 跑原失败题、同类开发题和未参与调参的保留题。记录修复次数、原来正确变成错误的次数、约束错误和耗时。延迟不能接受时，用证据决定是否只把复杂问题分流给模型。当前为控制对照变量，配置后每轮都尝试调用 Dify。

## 6. 何时做 RAG，怎么做

仓库现在有独立的 RAG Workflow 接入和三组对照，实际搭建按 [RAG 接入指南](rag.md) 操作。

先检查是否反复出现一类失败：抽取正确，商品资料里有依据，标签排序仍找不到合适商品。例如用户说「走路衣摆不拖地」，描述写有「短款」或「九分」，但现有标签没有能召回的词。这类失败需要先逐条查商品描述，再决定是否加入语义召回。这个规模可以直接对合格候选做向量排序，Dify 知识库是可比较的一种实现。

| 次序 | Dify 配置 | 后端要求 |
| --- | --- | --- |
| 1. 准备文档 | 输出短文本文件，一件商品一份，内容含 `product_id`、名称、类目、版型、材质、描述与可核实标签 | 与网页商品共用同一 ID。记录商品快照版本 |
| 2. 创建索引 | 创建 Classic Knowledge Base，上传文档。选通用分段，预览确认一件商品只有一个可读记录。选支持中文的文本 Embedding 与高质量索引 | 对多房间数据增加 `room_id` 与 `snapshot_version` 文档元数据。演示只有一个房间，也可直接使用专属知识库 |
| 3. 建检索试验 | 在单独的试验 Chatflow 加 Classic Knowledge Retrieval 节点，查询来自本轮偏好或后端整理过的需求，知识库绑定房间。预览对比向量与混合检索，Top K 可从 10 起试，先看漏召回再调阈值和重排 | 保持 Dify 条件抽取版不变作为对照。在报告中分开记录过滤前召回和过滤后可用召回 |
| 4. 接入候选 | 读取检索节点的 `result`，从返回的商品文档提取已有 `product_id`，去重。可用可解析文本递交给测试客户端 | 先计算符合买家硬条件的商品集合，再与候选取交集。若过少，从合格集合按原规则补候选，并记录变化。用现价、库存、房间和编号渲染商品卡 |
| 5. 验证生成 | 如果增加解释生成节点，只传后端已核验的商品名称和可引用属性。输出推荐理由并保留引用依据 | 校验理由与快照。只引入候选召回时，可准确称为语义检索。检索内容进入 LLM 并用于生成理由后，才构成这条链路中的 RAG |

RAG 候选和原文证据通过独立 Workflow 返回。条件抽取 Chatflow 的 JSON 合约保持为筛选字段。预算、库存和在售从当前商品快照读取。 [Dify Classic Knowledge Retrieval](https://docs.dify.ai/en/cloud/use-dify/nodes/knowledge-retrieval)

## 7. 准备面试证据和 GitHub Demo

公开岗位和候选人自述可作为练习方向。微信小店的公开岗位提到真实诉求、反馈与数据驱动的策略迭代。字节候选人公开分享过工作流成功标准、模型选择、交付前验证、Prompt 优化和 Bad Case。以下是用 LiveFind 准备这些追问的办法。 [腾讯招聘](https://careers.tencent.com/jobdesc.html?postId=2097166275703910400) · [字节公开面经](https://www.nowcoder.com/feed/main/detail/7d7af163fe824bdc9ef7a393e93f37b1) · [另一份字节公开面经](https://www.nowcoder.com/discuss/799355161985531904)

| 面试追问 | 对应交付物 |
| --- | --- |
| 用户现在怎么找货？为什么值得做？ | 访谈观察、购物任务回放、产品假设和 MVP 范围 |
| 为什么选这个模型和 Workflow？ | 工作流截图、输入输出契约、模型版本、测试题和投入产出记录 |
| 怎么避免价格或库存错误？模型挂了怎么办？ | 业务规则、无结果用例、挂载和库存样例及调用故障的复测结果 |
| 哪个 Bad Case 是你解决的？怎么知道修好了？ | 一张改动前后表，从用户原话一直追到原因、改动和复测 |
| 为什么要或不要 RAG？ | 有数据依据的召回错误、消融对照和耗时；没有实验时将它列为后续假设 |
| 怎么证明用户价值？ | 分开呈现离线指标和有参与者的任务测试。样本小就把结论限定在此次测试 |

建议最终仓库包含可复现的 README、Prompt、规则基线和评测样例、公开可使用的演示数据说明，以及有实际运行证据的项目复盘。已配置 Dify 后，从 Studio 导出应用供版控。新版 Cloud 的导出文件可能是 `.ifpkg`，包内含 `app.yaml` DSL，旧版可能直接导出 YAML。记录 Dify 版本，检查导出未包含 Secret 值，注明复现者须另配模型和应用 Key。录一段短演示，覆盖复杂口语需求、追问保留条件、点击定位、无结果。GitHub 仓库用于复现代码，运行版需要可运行 Python 的环境。 [Dify 导出与导入](https://docs.dify.ai/en/cloud/use-dify/workspace/export-import-apps)
