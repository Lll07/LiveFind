# LiveFind — 单直播间 AI 智能找货 Demo

面向已经进入一个服装直播间的消费者。用自然语言从**当前直播间商品池**中找货，支持预算、品类、颜色、尺码、连续追问、商品对比和定位商品卡。

[打开公网演示](https://60.205.254.75/) · [产品说明、验收标准与用户试用计划](docs/product-brief.md)

## 运行

只需要 Python 3.10+，无第三方依赖：

```bash
python3 -m livefind.server
```

浏览器打开 `http://localhost:8765`。另一个终端运行：

```bash
python3 -m unittest discover -s tests -v
python3 evaluate.py
```

服务首次启动从 `data/products.json` 初始化 `data/livefind.sqlite3`。商品列表、对比和搜索都读取 SQLite。更新商品快照和同步 Dify 知识库的步骤见[商品数据库说明](docs/catalog.md#后端数据库)。

## 演示路径

1. 输入“150 元以内适合上班穿的上衣”。
2. 追问“有没有白色的？”，观察预算和品类保留。
3. 点击“定位商品”，跳到对应编号的购物车卡片。
4. 选择两件推荐商品，点击“对比已选商品”。
5. 打开新会话输入“20 元以内的外套”，观察无结果处理。

## 系统边界

默认商品池以 43 条公开天猫商品记录为基础。43 件商品均有本场模拟价，找货优先按它筛预算，并保留历史参考价。直播间挂车、在售与库存为演示设置，补齐的材质、颜色和尺码也逐字段标为演示数据。每件商品至少有一条可查的演示 SKU。[数据说明](docs/catalog.md)

规则模式使用结构化过滤与标签匹配。配置可选的 Dify RAG Workflow 后，网页能用商品描述检索和经校验的依据调整排名。

## 公开数据集导入

可使用 [H&M Personalized Fashion Recommendations](https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/data) 的 `articles.csv` 另建实验数据：

```bash
python3 scripts_import_hm.py /path/to/articles.csv --output /tmp/livefind-hm.json --count 80
```

导入器保留原始 `article_id`、名称、类别、颜色和描述。该数据集不含直播间挂车状态，导入后的**人民币价格、库存、尺码、直播间编号均为模拟值**，每条商品的 `source` 字段会写明。使用公开数据集时，需自行核对来源条款及对图片、品牌名称的使用要求。本仓库不再分发原始数据集。

## Dify 接入

使用 [Dify Parameter Extractor](docs/parameter-extractor.md) 抽取预算、品类、颜色、尺码、用途和风格。商品资格与价格由后端校验。无 Dify 凭据时使用本地解析。`/api/chat` 中的 `dify.status` 可查看每轮调用。联调及评测见 [Dify 接入手册](docs/dify.md)。

按 [RAG 接入指南](docs/rag.md) 导入商品资料、搭建独立 Workflow，再配置 `DIFY_RAG_API_KEY` 启用。项目提供三组对照和[面试证据模板](docs/interview.md)。

按 [Agent 接入指南](docs/agent.md) 配置 `DIFY_AGENT_API_KEY` 后，模型可以选择找货、查详情、对比或追问。后端执行工具并记录轨迹，支持同一轮「先找货，再对比」。

## API

- `GET /api/products`：当前模拟直播间商品池。
- `POST /api/chat`：`{"query":"150元以内的裤子","session_id":null}`；返回商品卡与会话 ID。
- `POST /api/compare`：`{"ids":["demo-001","demo-002"]}`。
- `POST /api/tools/check-stock`：`{"product_id":"uniqlo-485671","color":"白","size":"M"}`；按同一条 SKU 记录返回 `stock_status`（`in_stock`、`out_of_stock` 或 `unknown`）和 `is_demo`。
- `POST /api/tools/search-products`：`{"query":"200 元以内、能折起来塞进包的外套"}`；返回 `search_result.products`，其中包含商品 `id`、参考价 `price`、匹配依据 `reason`，以及可用时的依据来源 `reason_source_url`。
  `effective_price` 是预算筛选使用的价格，优先采用 `demo_live_price`，缺失时使用历史参考价。价格对比在 `price_comparison` 中。
  `search_result.verified_count` 和 `candidate_count` 分别统计返回卡中已核实和待确认的数量。商品的 `match_status` 为 `verified_match` 或 `unverified_candidate`，`missing_evidence` 列出待核实的属性。核实范围是后端已识别的条件。
- `GET /api/health`：服务状态与 Dify 配置状态。

## 评测计划

`evaluate.py` 做基本的约束符合率审计。`python3 evaluate_dify.py` 使用一批种子题输出规则版的 Hit@3 等指标，配置 Dify 后可传 `--mode both` 做同题对比。种子题为演示样例，适合调试；用户研究和独立保留题需另行准备。若使用商家授权的直播商品快照，记录采集时间、商品 ID、价格、库存与权限范围。

## 发布状态

公网演示部署在阿里云 ECS。仓库中的商品和 SKU 库存样例也可在本机复现。Dify 凭据由部署环境提供。

### ECS 的 Nginx 路由

配置见 [HTTP](deploy/nginx/livefind-http.conf) 和 [HTTPS](deploy/nginx/livefind-https.conf)。HTTP 首页跳转到 HTTPS，并保留证书续签的 ACME 路径。HTTPS 转发首页、静态资源、商品列表、网页聊天、商品对比和两个 Dify 工具接口到本机 LiveFind 的 `127.0.0.1:8765`。

配置文件使用当前演示站点的 IP 和证书路径。部署到其他主机时，请修改 `server_name`、跳转地址和证书路径，并确认 Python 服务和证书已就绪。更新前备份服务器上的现有配置，在仓库根目录执行：

```bash
sudo install -m 0644 deploy/nginx/livefind-http.conf /etc/nginx/conf.d/livefind-http.conf
sudo install -m 0644 deploy/nginx/livefind-https.conf /etc/nginx/conf.d/livefind-https.conf
sudo nginx -t && sudo systemctl reload nginx
```
