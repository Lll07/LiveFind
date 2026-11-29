# 商品资料来源

默认商品池有 43 条公开天猫商品记录。包含外套 14 条、上衣 11 条、裤装 10 条和裙装 8 条。采集时间为 2026 年 11 月 24 日，商品记录与价格的原始时间各不相同。

## 后端数据库

LiveFind 的网页、商品对比和硬条件查询共用 SQLite。首次启动由 `data/products.json` 初始化 `data/livefind.sqlite3`。价格按整数分保存，SQL 过滤房间、在售状态、商品级库存、价格、类目和可查证的颜色与尺码。另有 `sku_inventory` 表按商品 ID、颜色、尺码三字段联合存放规格库存。已有数据库启动时自动加表，并从 `data/sku_inventory.json` 写入一次演示样例；不会重置原商品库存。商品列表与搜索仍使用商品级库存，不把 SKU 演示数据当作真实库存。

`POST /api/tools/check-stock` 接收 `{"product_id":"uniqlo-485671","color":"白","size":"M"}`，只查询三字段完全一致的同一条 SKU。默认样例返回 `{"stock_status":"out_of_stock","is_demo":true}`。有记录且库存大于零时返回 `in_stock`；没有记录时返回 `unknown` 和 `is_demo:false`，不推断为缺货。颜色与尺码需传入库存记录中的原值。

37 号衣品饰卫半身裙的公开资料记录深灰色 4XL。测试库存补了一条 `{"product_id":"easysafe-yp20b177","color":"深灰","size":"4XL"}`，返回 `{"stock_status":"in_stock","is_demo":true}`。既有 SQLite 库启动时会补齐缺失的这条记录，并保留已有的 SKU 库存。调用时用商品卡中的颜色原值 `深灰`，找货状态中归类用的 `灰` 不是该 SKU 的颜色。

### 2026 年 11 月 29 日审计

逐条核对了 43 件商品的证据链接字段、历史参考价、商品状态、材质、颜色、尺码和 SKU 库存。SQLite 完整性和外键检查通过。12 件商品按品牌货号补充或细化了材质及规格来源，8 号骆驼外套把同一配色「霜绿灰」从两个颜色值合并成一个。旧数据库只更新仍与原始值一致的字段。

默认库共有 7 条 SKU 库存，覆盖 6 件商品。新增的 5 条演示库存使用品牌页面展示的颜色和尺码组合，数量为演示设定。原有 SKU 不覆盖。品牌页面的地区配色和尺码仅用于佐证模拟组合，天猫规格字段仍以上架记录为准。

| 新增演示 SKU | 对应品牌页面 |
| --- | --- |
| 6 号优衣库防晒外套，绿 M | [优衣库印尼 485671](https://www.uniqlo.com/id/en/products/E485671-000/01) |
| 27 号优衣库圆领 T 恤，白 S | [优衣库 474404](https://www.uniqlo.com/eu-hu/en/products/E424873-000/02?colorDisplayCode=75) |
| 33 号优衣库 AIRism 连衣裙，黑 M | [优衣库美国 455688](https://www.uniqlo.com/us/en/products/E455688-000/00?colorDisplayCode=09&sizeDisplayCode=004) |
| 35 号优衣库 AIRism 收腰连衣裙，黑 S | [优衣库加拿大 458117](https://www.uniqlo.com/ca/en/products/E458117-000/00) |
| 36 号优衣库罗纹连衣裙，黑 XL | [优衣库美国 457823](https://www.uniqlo.com/us/en/products/E457823-000/00?colorDisplayCode=09&sizeDisplayCode=006) |

本轮来源审计结束时，有 26 件未收录材质、30 件未收录原渠道的颜色、37 件未收录原渠道的尺码。后续在演示档案中补齐了这些空字段。

### 演示档案补齐

43 件商品现均有材质、颜色和尺码。缺失项按款式填入模拟值，商品的 `simulated_fields` 列出这些字段名。使用演示颜色或尺码筛选时，找货卡标记 `match_uses_demo_specs: true`。将新版本启动在旧库上时，只补空字段，已有资料和 SKU 记录优先。

默认库新增 37 条演示 SKU，目前共有 44 条，覆盖全部 43 件商品。每件商品至少有一个完整的颜色和尺码组合可查，未录入组合仍返回 `unknown`。找货的商品级库存和这些演示 SKU 的默认数量一致。实时价格与库存需要商家数据。

RAG 商品库导出时省略 `simulated_fields` 中的规格；如需测试合成证据，使用独立测试索引的 `--include-synthetic` 导出。

启动或查看数据库商品数：

```bash
python3 -m livefind.catalog_db
```

默认数据库已初始化后，编辑 JSON 不会自动改动数据库。准备好完整快照后，显式导入替换。导入使用事务，失败时保留之前的快照。`LIVEFIND_DB_PATH` 可以指定独立数据库供评测或演示使用。

```bash
python3 -m livefind.catalog_db --replace-from data/products.json
```

用 JSON 数组整体更新 SKU 库存：

```bash
python3 -m livefind.catalog_db --replace-skus-from /path/to/sku_inventory.json
```

每条记录需要 `product_id`、`color`、`size`、非负整数 `stock` 和布尔值 `is_demo`。更换商品快照时，关联的 SKU 库存会清除并恢复适用的默认演示样例；如需保留新的 SKU 库存，在替换商品后再次导入 SKU 文件。

Dify Classic Knowledge Base 存放从 SQLite 导出的商品描述和来源，用于语义检索。价格和库存变动只影响 SQLite 资格查询，商品名称、描述等影响语义匹配的字段更新后，需要重新导出并更新索引。工作流用同一个商品 ID 连接两端的数据。导出时使用与网页启动时相同的 `LIVEFIND_DB_PATH`。

```bash
python3 export_rag_catalog.py --output /tmp/livefind-rag-catalog.txt
```

## 商品字段

| 字段 | 含义 |
| --- | --- |
| `source_url`、`source` | 公开证据。来源包括安踏和重回汉唐的天猫店铺展示页、第三方刊载的天猫商品记录及带商品 ID 的数据响应样例 |
| `marketplace_url` | 来源明确披露的天猫单品链接。部分原链接无法在采集环境直接打开，所以同时保留能核对字段的证据页 |
| `detail_source_url` | 按相同商品货号找到的品牌官方规格资料。地区配色、尺码和实际库存可能不同 |
| `description`、`material`、`colors`、`sizes` | 商品属性和规格。补齐的演示值列在 `simulated_fields`，公开资料也不代表当前可购买 |
| `price`、`price_source` | 人民币历史参考价及其类型。有的来自店铺展示，有的是历史活动记录或接口样例 |
| `demo_live_price` | 本场模拟价，默认 43 件都有。商品筛选和排序优先用模拟价，未配置时使用历史参考价 |
| `effective_price`、`price_comparison` | 找货和对比接口附加的预算价格及比较结果。差额和百分比以 `price` 为基准。正数表示本场模拟价更低，负数表示更高；基准价为 0 时百分比为 `null` |
| `room_id`、`number`、`on_sale`、`stock` | 模拟直播间挂车和库存设置。VVC 修身防晒衣作为模拟缺货示例 |

## 标签怎么标

优先采纳来源披露的用途和可核实的版型。比如 LILY 商品记录写有通勤用途，可标「通勤」。优衣库 485671 的品牌资料列有防紫外线功能，可标「防晒」。标题只写「女装」时，场景标签可留空。含「显瘦」等穿着感受的词需要谨慎处理，不用于保证实际效果。

批量整理时，可以让模型给每条标签附一个依据字段或短证据。复核时对照页面确认标签确实有资料支撑，再保存到商品库。用户搜索时用同一套标签词表，便于把「办公室穿」归到「通勤」。

想核验几个代表来源，可看 [天猫安踏女装榜单](https://mo.m.tmall.com/page/5361038?shop_id=60790435)、[优衣库天猫裙装记录](https://post.smzdm.com/p/awz8rnd2/)、[LILY 天猫通勤西服](https://m.smzdm.com/p/185262421/) 和 [优衣库防晒外套官方规格目录](https://www.uniqlo.com/customize/tairyo/assets/catalog-2026-spring-summer.pdf)。其余商品各自链接保存在 [商品库](../data/products.json)。
