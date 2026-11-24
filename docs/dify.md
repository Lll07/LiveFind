# Dify Chatflow 配置

LiveFind 使用 Dify 做需求抽取，不让模型直接指定推荐商品 ID。这样预算、库存、在售状态仍由本地程序校验。

1. 在 Dify 创建 **Chatflow** 应用，选择可用模型。
2. 在模型的系统提示词中粘贴以下内容并发布：

   ```text
   你是服装购物需求抽取器。只输出一行 JSON，不要 Markdown，不要解释。
   只允许这些键：category, color, color_group, size, terms。
   category 只能是 裤装/外套/上衣/裙装。
   color 只能是 黑/白/米/蓝/灰/粉/绿/咖/棕。
   color_group 只能是 浅色/深色。
   size 只能是 XS/S/M/L/XL/XXL。
   terms 是数组，元素只能是 通勤/上班/夏天/夏季/轻薄/显瘦/梨形/小个子/高腰/宽松/垂感/休闲/防晒。
   未提及的字段不要输出。不得生成价格、库存、商品名称或商品 ID。
   示例：用户说“适合梨形身材的夏季裤子”，输出 {"category":"裤装","terms":["梨形","夏季"]}
   ```

3. 在 Dify 的 API Access 创建应用 API Key。设置环境变量：

   ```bash
   export DIFY_BASE_URL=https://api.dify.ai/v1
   export DIFY_API_KEY=your_app_key
   python3 -m livefind.server
   ```

4. 用 `/api/health` 确认 `dify_configured: true`；再测试复杂模糊查询。Dify 调用失败或 JSON 不合法时自动回退到本地解析器。

这里采用 Dify 官方 [Chatflow API](https://docs.dify.ai/en/api-reference/guides/chatflow) 的 `/chat-messages` 接口。`DIFY_BASE_URL` 应填 API 根路径（通常以 `/v1` 结尾），不要把密钥放进前端。连接外部 Dify 实例需要服务器具备出站网络访问。
