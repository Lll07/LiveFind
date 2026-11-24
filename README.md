# LiveFind — 单直播间 AI 智能找货 Demo

面向已经进入一个服装直播间的消费者。用自然语言从**当前直播间商品池**中找货，支持预算、品类、颜色、尺码、连续追问、商品对比和定位商品卡。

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

## 演示路径

1. 输入“150元以内适合梨形身材、显瘦的裤子”。
2. 追问“有没有浅色、适合夏天的？”，观察预算和品类保留。
3. 点击“定位商品”，跳到对应编号的购物车卡片。
4. 选择两件推荐商品，点击“对比已选商品”。
5. 输入“20元以内的外套”，观察无结果处理。

## 系统边界

演示商品池包含 80 件**虚构服装商品**。价格、库存、尺码和在售状态都不是抖音数据。项目没有接入抖音 API，也没有原生抖音直播间入口。推荐理由只引用数据中的商品标签和描述；“显瘦”“适合梨形”等属于资料标签，不构成穿着效果保证。

当前检索是结构化过滤 + 标签匹配。尚未加入向量检索；在 80 件商品的 MVP 中，先用可解释基线评估语义检索是否值得增加。

## 公开数据集导入

可使用 [H&M Personalized Fashion Recommendations](https://www.kaggle.com/competitions/h-and-m-personalized-fashion-recommendations/data) 的 `articles.csv` 替换虚构商品名称和描述：

```bash
python3 scripts_import_hm.py /path/to/articles.csv --output data/products.json --count 80
```

导入器保留原始 `article_id`、名称、类别、颜色和描述。该数据集不含直播间挂车状态，导入后的**人民币价格、库存、尺码、直播间编号均为模拟值**，每条商品的 `source` 字段会写明。使用公开数据集时，需自行核对来源条款及对图片、品牌名称的使用要求。本仓库不再分发原始数据集。

## Dify 接入

项目可选接入 Dify Chatflow 做自然语言需求抽取，配置见 [docs/dify.md](docs/dify.md)。程序始终本地执行硬性过滤和商品事实校验。没有 Dify 凭据时自动使用本地解析器，页面仍可完整演示。

## API

- `GET /api/products`：当前模拟直播间商品池。
- `POST /api/chat`：`{"query":"150元以内的裤子","session_id":null}`；返回商品卡与会话 ID。
- `POST /api/compare`：`{"ids":["demo-001","demo-002"]}`。
- `GET /api/health`：服务状态与 Dify 配置状态。

## 评测计划

`evaluate.py` 仅做可复现的**约束符合率审计**，不代表用户测试或推荐相关性。后续使用真实商家授权的某场直播挂车快照时，需记录采集时间、商品 ID、价格、库存和权限范围，再进行传统浏览、关键词搜索与 LiveFind 的同题任务对比。记录找货耗时、成功率、Top-3 命中率、事实错误率和点击率，避免声称已验证转化效果。

## 发布状态

这是可在本机运行的 MVP。Dify 云端凭据、真实直播间数据和 GitHub 仓库地址尚需在相应账户中配置。仓库不应提交 `.env` 或 API Key。

连接 GitHub 账号并创建空仓库 `LiveFind` 后，在本目录运行：

```bash
git remote add origin https://github.com/YOUR_USERNAME/LiveFind.git
git push -u origin main
```

将 `YOUR_USERNAME` 替换为真实账号。当前提交已在本地 `main` 分支；上述命令需要有权限的 GitHub 登录或凭据。仓库演示可通过 README 的启动命令在本机复现。
