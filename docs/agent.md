# LiveFind 购物 Agent

项目有三层能力。SQLite 规则决定商品资格。固定 Workflow 负责抽取需求和查资料。Agent 根据用户目标和工具返回的结果决定下一步，调用这些现有能力。三个层次可以独立描述和测试。

例如「先帮我找 150 元以内的上衣，再对比前两件」。第一轮模型只能选择找货。Python 完成价格筛选、返回商品后，才把实际排在前面的 ID 交给模型判断是否继续对比。第二次模型选择对比，Python 查这两件当前商品，再返回价格和规格。对于「6 号详情」，模型可直接选详情工具，省去找货。

## 1. 在 Dify 新建一个决策 Workflow

建一个 Workflow，命名 `LiveFind Agent 决策`。连 `用户输入 → LLM → 输出`。实际工具调用在 LiveFind 后端，这让本机的 Python 和 SQLite 可以继续运行在本机网络。

| 节点 | 填法 |
| --- | --- |
| 用户输入 | 添加 `context_json`，长文本、必填。如果有长度上限，设为 `12000` 字符。 |
| LLM | 选能稳定输出 JSON 的聊天模型。System 粘贴 [决策提示词](dify-agent-prompt.txt)。User 通过变量选择器插入 `用户输入 → context_json`。低温度可从 `0` 或 `0.2` 试。 |
| 输出 | 输出变量命名为 `decision_json`，绑定 `LLM → text`。 |

在 Dify 点试运行，把下面内容粘到 `context_json`。这次只测试「模型决定下一步」，后端工具会在网页联调时执行。

```json
{"query":"先帮我找150元以内的上衣，再对比前两件","current_filters":{},"previous_results":[],"explicitly_mentioned_products":[],"observations":[]}
```

预期 `decision_json` 的内容是 `{"action":"search_products","product_ids":[],"done":false}`。试运行通过后，发布 Workflow，在它的 API Access 创建一把应用 Key。 [Dify Workflow 发布与运行接口](https://docs.dify.ai/en/api-reference/workflow-runs/run-workflow)

如果它返回 `clarify`，先把这段测试 JSON 暂时直接粘贴到 LLM 的 User 消息里，试运行后查看 LLM 节点输出的 `text`。固定输入成功但变量方式失败时，清空 User 消息，使用变量选择器重新绑定 Start 的 `context_json`，然后从整个 Workflow 的试运行面板填入同一个 JSON。固定输入也失败时，使用本页最新版 System 提示词再试。核对 LLM 实际返回的 `text` 与输出节点的 `decision_json` 是否一致。

## 2. 接回同一个 LiveFind 网页

在配置好原有 Chatflow 和可选 RAG Workflow 的 Bash 终端里，设置 Agent 新 Key。已有服务先停止，再用同一个终端重启。

```bash
cd /root/projects/LiveFind
export DIFY_BASE_URL=https://api.dify.ai/v1
read -rsp 'Agent 决策 Workflow 的应用 Key: ' DIFY_AGENT_API_KEY
printf '\n'
export DIFY_AGENT_API_KEY
python3 -m livefind.server
```

如果刚打开一个新终端，按 [原有 Dify 启动配置](rag.md#3-先在-dify-预览再接网页) 一并设置 `DIFY_API_KEY` 和 `DIFY_RAG_API_KEY`。SQLite 支持直接按规则筛选，所以可以先验证 Agent 的工具调用，再测找货工具中的 RAG 部分。

打开 `http://localhost:8765`，试下面四个场景。第二个场景在第一次找货后继续同一个网页会话。

| 问题 | 期望工具轨迹 |
| --- | --- |
| 先帮我找 150 元以内的上衣，再对比前两件 | `search_products → compare_products`。只对比刚找到的前两件。 |
| 第一件和第三件有什么区别 | `compare_products`。引用上一轮的排序位置。 |
| 6 号的商品详情是什么 | `read_product`。查 6 号的当前商品资料。 |
| 这两件有什么区别（新会话） | `clarify`。提示指定商品。 |

在 `/api/chat` 的 `agent.steps` 查看工具名、执行状态和实际返回的商品 ID。`agent.status: ok` 说明该轮成功执行了模型选择的工具。HTTP 成功且有商品时仍要看轨迹，决策失败会回退到原来找货流程。网页已用原有商品卡显示对比和详情。

## 3. 控制范围和证明效果

每轮最多请求模型决策三次，同一个动作与参数组合只能执行一次。工具只能读取当前房间的商品。模型要查看或比较的 ID 必须来自上一轮结果、当轮搜索结果或用户明确写出的商品编号。实际库存、参考价和规格由 SQLite 提供，代码检查掉缺货、未在售或无依据的引用。

若在 Dify 另建 Agent，通过 HTTP 找货工具生成最终自然语言回复，可把下面的规则加到该 Agent 的指令中。上面用于选择工具的决策 Workflow 仍只返回动作 JSON。

> 汇总时引用找货工具的 `search_result.reply` 或分别复述 `verified_count` 与 `candidate_count`。只把 `verified_match` 计入已核实的数量，并限定为工具已识别的条件。单独展示 `unverified_candidate`，用 `missing_evidence` 说明待核实属性。`products` 列表长度是返回卡总数，不能用来表示符合全部要求的数量。用户提出的细节若不在返回证据中，应说明资料未确认。

> 复述材质、颜色或尺码前，查看商品的 `simulated_fields`。其中列出的字段都要称为演示规格。若 `match_uses_demo_specs` 为 true，说明这次匹配用了演示规格。具体颜色和尺码的库存仍查 `check_stock`，按其 `is_demo` 标记说明结果。

> 报本场价格时取 `demo_live_price`，称为「本场模拟价」。`price` 是历史参考价。「这件比平时便宜多少」先确定上轮商品 ID，再用该商品的 `price_comparison`。按字段复述差额和比例，明确比较基准是这条历史参考价。只有一条历史记录时不要称为平时平均价或历史最低价。没有 `demo_live_price` 时，说明当前直播价无法核验。

试跑「120 元以内、能折起来塞进包的外套」，6 号的本场模拟价应为 119 元，历史参考价 137 元。接着追问「这件比平时便宜多少？」，期望回复「比这条历史参考价低 18 元，约 13.1%」。现有找货工具 URL 和 Workflow 输入可以继续使用。

面试可以用同一句话现场跑一条两步轨迹，再讲为什么价格筛选仍用规则。Agent 的收益是支持组合动作与指代追问，成本是新增一次或多次模型决策。找货场景沿用 RAG 的命中率和事实校验，Agent 场景单独测**工具选择、引用商品是否正确以及兜底行为**。

在服务运行时另开终端执行。题集有 8 项任务、9 轮，是供复测的开发样例。

```bash
python3 evaluate_agent.py --output /tmp/livefind-agent-report.json
```

报告会逐轮记录实际执行的工具和商品编号。建议把错误按选错工具、指代错误、数据库资格校验、搜索结果、失败兜底分类。面试展示真实的失败和复测记录。云端 Agent 决策需要在你的 Dify 工作区发布后验证。
