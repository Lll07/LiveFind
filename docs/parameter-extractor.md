# 在 Dify 加入需求解析

在 Dify Studio 的 Chatflow 画布连这四个节点：**用户输入 → Parameter Extractor → Code → Answer**。现有 LiveFind 调用同一个 `/chat-messages` 接口。配置好后，网页服务会读取 Answer 里的 JSON。

## 第一步是配置 Parameter Extractor

输入变量选用户的 `query`，模型选你已经配置的中文聊天模型。关闭 Memory。若模型支持工具调用，可选 Function Call；也可用 Prompt-based 模式试跑。把 [抽取说明](dify-parameter-instructions.txt) 粘贴到 Instructions。添加下列参数，并全部设置为非必填。 [Dify 参数提取器文档](https://docs.dify.ai/en/cloud/use-dify/nodes/parameter-extractor)

| 参数名 | 类型 | 描述 |
| --- | --- | --- |
| `max_price` | Number | 本轮明确表达的人民币最高预算，可将中文数字转成数字 |
| `price_operator` | String | 严格小于填 `<`，小于或等于填 `<=`，没有预算则填空字符串 |
| `category` | String | 裤装、外套、上衣、裙装 |
| `color` | String | 明确颜色，如白、深灰归灰。只填允许值 |
| `color_group` | String | 浅色、深色。具体颜色优先 |
| `size` | String | 明确的尺码，如 M、4XL、160/66A |
| `terms` | Array[String] | 用途、风格或版型，例如通勤、防晒、高腰。枚举详见抽取说明 |

## 第二步是把字段转成 JSON

在 Code 节点选择 Python3，粘贴 [转换代码](dify-parameter-code.py)。在 Input Variables 添加上表的七个同名参数，各自选择 Parameter Extractor 同名输出。再加一个本地参数 `is_success`，选择 Parameter Extractor 输出的 `__is_success`。在输出区域添加一个名为 `answer` 的 String。 [Dify Code 节点文档](https://docs.dify.ai/en/cloud/use-dify/nodes/code)

建议再加一个输入 `reason`，绑定 Parameter Extractor 的 `__reason`。抽取失败时，Code 节点错误会带上原因。参数提取器需要输出七个有类型的字段，未提及的预算用 `0`，文本用 `""`，标签用 `[]`。Code 节点会去掉这些占位符，所以最终 Answer 仍只包含有值的条件。文本参数选择 String，而非 Select，才能使用空字符串占位。

Answer 节点只插入 `Code → answer`。可以先在 Preview 跑「办公室穿的衣服，预算一百以内」，期望有 `max_price=100`、`terms=["通勤"]`，品类留空。再跑「100元以内的白色上衣」检查颜色和品类。发布后按 [本机联调说明](dify.md#3-连接本地-demo) 用应用 Key 连接网页。

升级时先部署支持新字段的后端，再发布 Chatflow。用「找一件不到 200 元的外套」和「找一件 200 元以内的外套」预览，`max_price` 都应为 `200`，`price_operator` 应分别为 `<` 和 `<=`。

后端校验比较符和价格范围，并在 SQLite 执行比较。原句中明确的预算优先。对「预算一百以内」这类有预算措辞但本地规则未解析出金额、且会话当前没有预算的表达，可以采用提取结果。后端也接受旧版仅有 `max_price` 的输出。价格筛选使用历史参考价，模糊风格用于排序。

本地仓库包含配置和转换代码。真实节点运行需在你的 Dify 工作区发布测试。

## 如果出现 Parameter Extractor did not complete

打开 Preview 的运行详情或 Tracing，点参数提取器节点，检查输入 `query` 和输出 `__is_success`、`__reason`。节点在画布上显示执行成功时，也要检查 `__is_success` 的值。

- `Invalid number of parameters`。检查参数表是否正好有上面七项，再替换为最新的[抽取说明](dify-parameter-instructions.txt)。旧版示例要求省略字段，可能触发参数数量校验。
- 字段类型错误。检查 `max_price` 是 Number，`terms` 是 Array[String]，其余是 String。预览输入应有实际用户原话。
- `Failed to invoke model` 或供应商错误。检查模型配置和额度。预览中若当前推理模式返回不合规数据，先用支持对应模式的模型复试。
- 参数提取器输出 `__is_success: 1`，但 Code 仍报错。检查 Code 的 `is_success` 是否绑定了 `参数提取器 → __is_success`，并且 Code 实际收到的是数字 `1`。

参数数量校验与状态字段可在 [Dify 的节点实现](https://github.com/langgenius/graphon/blob/main/src/graphon/nodes/parameter_extractor/parameter_extractor_node.py)与[Dify 文档](https://docs.dify.ai/en/cloud/use-dify/nodes/parameter-extractor)核对。
