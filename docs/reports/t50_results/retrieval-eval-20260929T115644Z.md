# Retrieval Evaluation

- Dataset version: 1.0.0 (11 cases)
- Dataset SHA-256: 2ef06402081ee95fa6de4b6a14211f8b73bd9436c91ebfa5ebcfd24abeafe9b3
- Evaluator version: 1.0.0
- Embedding: http / text-embedding-qwen3-embedding-0.6b / 1024 dimensions
- Knowledge SHA-256: 0a3910db03cf392999b4c8263900f2457898623ac204c0259a230698b0b29268
- Git commit: bf8921973b3be83ba2108f4ba996b3a7c74be002
- Retrieval code SHA-256: 5ac22ca7273865848dcf15759b00371ed9a06330ef6d2b3372c49ee2bf30980e
- Database: postgresql / PostgreSQL 16.15 (Debian 16.15-1.pgdg12+2) on x86_64-pc-linux-gnu

## Baselines

| Mode | Lexical weight | Vector weight | Vector threshold | Hit@K | Recall@K | MRR | PASS / Cases | Empty accuracy | Mean latency (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| lexical_only | 1.00 | 0.00 | 0.28 | 1.000 | 1.000 | 0.938 | 11 / 11 | 1.000 | 3.091 |
| vector_only | 0.00 | 1.00 | 0.28 | 1.000 | 1.000 | 1.000 | 11 / 11 | 1.000 | 99.557 |
| hybrid | 0.50 | 0.50 | 0.28 | 1.000 | 1.000 | 0.938 | 11 / 11 | 1.000 | 77.100 |
| vector_unthresholded_diagnostic | 0.00 | 1.00 | -1.00 | 1.000 | 1.000 | 1.000 | 8 / 11 | 0.000 | 74.893 |

## lexical_only

### PASS — exact_left_ear_keyword

Query: 左耳无声
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 6.50 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.400 | — | 1.000 | LEXICAL |

### PASS — synonym_left_ear_expression

Query: 左边耳机突然没声音
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 3.68 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.400 | — | 1.000 | LEXICAL |
| 2 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.200 | — | 0.500 | LEXICAL |
| 3 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.100 | — | 0.250 | LEXICAL |

### PASS — product_model_information

Query: Redmi Buds 5 Pro 是 Seed 耳机测试商品的什么型号？
Required: seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 3.30 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息 | 1.000 | — | 1.000 | LEXICAL |

### PASS — troubleshooting_charging

Query: 耳机充电失败，充电盒也充不进去电
Required: seed_wireless_earbuds_troubleshooting:无法充电
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 0.500; latency 3.06 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 1.200 | — | 1.000 | LEXICAL |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.800 | — | 0.667 | LEXICAL |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.400 | — | 0.333 | LEXICAL |

### PASS — brand_service_channel

Query: Xiaomi 品牌售后服务渠道和送保地点应该如何核实？
Required: xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 2.91 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考 | 1.800 | — | 1.000 | LEXICAL |

### PASS — store_warranty_reference

Query: 这笔订单是从 Seed Baseus Store 买的，门店质保联系方式怎么核实？
Required: seed_baseus_store_warranty_service_example:intro, seed_baseus_store_warranty_service_example:store_warranty_verification
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 2.92 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_baseus_store_warranty_service_example:store_warranty_verification | 1.500 | — | 1.000 | LEXICAL |
| 2 | seed_baseus_store_warranty_service_example:intro | 0.800 | — | 0.533 | LEXICAL |

### PASS — product_scope_isolation

Query: 七天退货时左边耳机无声该怎样排查？
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: general_seven_day_return:七天退换申请参考规则, furniture_lift_chair_manual_example:升降椅安装说明
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 3.24 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.900 | — | 1.000 | LEXICAL |
| 2 | seed_wireless_earbuds_troubleshooting:intro | 0.200 | — | 0.222 | LEXICAL |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.200 | — | 0.222 | LEXICAL |
| 4 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.100 | — | 0.111 | LEXICAL |

### PASS — knowledge_type_topic_filter

Query: 平台七天退换申请有哪些参考规则？
Required: general_seven_day_return:七天退换申请参考规则
Forbidden: general_warranty_policy:通用质保申请参考规则
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 2.33 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | general_seven_day_return:七天退换申请参考规则 | 1.500 | — | 1.000 | LEXICAL |

### PASS — unrelated_store_query_empty

Query: 月球环形山岩石的年龄与行星环矿物分类方法是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 2.44 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_product_query_empty

Query: 比较北极光磁暴预报与近地卫星轨道倾角。
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 1.89 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_brand_query_empty

Query: 意大利番茄炖牛肉的烹饪步骤和发酵面团比例是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 1.74 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |


## vector_only

### PASS — exact_left_ear_keyword

Query: 左耳无声
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 300.34 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.596 | 0.798 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.441 | 0.721 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:intro | — | 0.418 | 0.709 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.400 | 0.700 | VECTOR |

### PASS — synonym_left_ear_expression

Query: 左边耳机突然没声音
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 85.00 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.713 | 0.857 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.613 | 0.807 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.601 | 0.800 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.508 | 0.754 | VECTOR |

### PASS — product_model_information

Query: Redmi Buds 5 Pro 是 Seed 耳机测试商品的什么型号？
Required: seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 84.94 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息 | — | 0.830 | 0.915 | VECTOR |

### PASS — troubleshooting_charging

Query: 耳机充电失败，充电盒也充不进去电
Required: seed_wireless_earbuds_troubleshooting:无法充电
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 90.88 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.833 | 0.917 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.690 | 0.845 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.640 | 0.820 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.460 | 0.730 | VECTOR |

### PASS — brand_service_channel

Query: Xiaomi 品牌售后服务渠道和送保地点应该如何核实？
Required: xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 76.12 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考 | — | 0.841 | 0.920 | VECTOR |

### PASS — store_warranty_reference

Query: 这笔订单是从 Seed Baseus Store 买的，门店质保联系方式怎么核实？
Required: seed_baseus_store_warranty_service_example:intro, seed_baseus_store_warranty_service_example:store_warranty_verification
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 80.00 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_baseus_store_warranty_service_example:intro | — | 0.757 | 0.878 | VECTOR |
| 2 | seed_baseus_store_warranty_service_example:store_warranty_verification | — | 0.701 | 0.850 | VECTOR |

### PASS — product_scope_isolation

Query: 七天退货时左边耳机无声该怎样排查？
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: general_seven_day_return:七天退换申请参考规则, furniture_lift_chair_manual_example:升降椅安装说明
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 75.53 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.761 | 0.880 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.636 | 0.818 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:intro | — | 0.612 | 0.806 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.608 | 0.804 | VECTOR |

### PASS — knowledge_type_topic_filter

Query: 平台七天退换申请有哪些参考规则？
Required: general_seven_day_return:七天退换申请参考规则
Forbidden: general_warranty_policy:通用质保申请参考规则
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 77.81 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | general_seven_day_return:七天退换申请参考规则 | — | 0.851 | 0.926 | VECTOR |

### PASS — unrelated_store_query_empty

Query: 月球环形山岩石的年龄与行星环矿物分类方法是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 75.38 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_product_query_empty

Query: 比较北极光磁暴预报与近地卫星轨道倾角。
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 83.44 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_brand_query_empty

Query: 意大利番茄炖牛肉的烹饪步骤和发酵面团比例是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 65.70 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |


## hybrid

### PASS — exact_left_ear_keyword

Query: 左耳无声
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 75.20 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.400 | 0.596 | 0.899 | HYBRID |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.441 | 0.360 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:intro | — | 0.418 | 0.355 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.400 | 0.350 | VECTOR |

### PASS — synonym_left_ear_expression

Query: 左边耳机突然没声音
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 78.29 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.400 | 0.713 | 0.928 | HYBRID |
| 2 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.200 | 0.601 | 0.650 | HYBRID |
| 3 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.100 | 0.613 | 0.528 | HYBRID |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.508 | 0.377 | VECTOR |

### PASS — product_model_information

Query: Redmi Buds 5 Pro 是 Seed 耳机测试商品的什么型号？
Required: seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 91.56 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息 | 1.000 | 0.830 | 0.958 | HYBRID |

### PASS — troubleshooting_charging

Query: 耳机充电失败，充电盒也充不进去电
Required: seed_wireless_earbuds_troubleshooting:无法充电
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 0.500; latency 91.54 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 1.200 | 0.640 | 0.910 | HYBRID |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.800 | 0.833 | 0.792 | HYBRID |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.400 | 0.690 | 0.589 | HYBRID |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.460 | 0.365 | VECTOR |

### PASS — brand_service_channel

Query: Xiaomi 品牌售后服务渠道和送保地点应该如何核实？
Required: xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 64.31 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考 | 1.800 | 0.841 | 0.960 | HYBRID |

### PASS — store_warranty_reference

Query: 这笔订单是从 Seed Baseus Store 买的，门店质保联系方式怎么核实？
Required: seed_baseus_store_warranty_service_example:intro, seed_baseus_store_warranty_service_example:store_warranty_verification
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 87.82 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_baseus_store_warranty_service_example:store_warranty_verification | 1.500 | 0.701 | 0.925 | HYBRID |
| 2 | seed_baseus_store_warranty_service_example:intro | 0.800 | 0.757 | 0.706 | HYBRID |

### PASS — product_scope_isolation

Query: 七天退货时左边耳机无声该怎样排查？
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: general_seven_day_return:七天退换申请参考规则, furniture_lift_chair_manual_example:升降椅安装说明
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 76.33 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | 0.900 | 0.761 | 0.940 | HYBRID |
| 2 | seed_wireless_earbuds_troubleshooting:intro | 0.200 | 0.612 | 0.514 | HYBRID |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | 0.200 | 0.608 | 0.513 | HYBRID |
| 4 | seed_wireless_earbuds_troubleshooting:无法充电 | 0.100 | 0.636 | 0.465 | HYBRID |

### PASS — knowledge_type_topic_filter

Query: 平台七天退换申请有哪些参考规则？
Required: general_seven_day_return:七天退换申请参考规则
Forbidden: general_warranty_policy:通用质保申请参考规则
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 63.26 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | general_seven_day_return:七天退换申请参考规则 | 1.500 | 0.851 | 0.963 | HYBRID |

### PASS — unrelated_store_query_empty

Query: 月球环形山岩石的年龄与行星环矿物分类方法是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 64.22 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_product_query_empty

Query: 比较北极光磁暴预报与近地卫星轨道倾角。
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 76.23 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |

### PASS — unrelated_brand_query_empty

Query: 意大利番茄炖牛肉的烹饪步骤和发酵面团比例是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 79.35 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| — | (empty) | — | — | — | — |


## vector_unthresholded_diagnostic

### PASS — exact_left_ear_keyword

Query: 左耳无声
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 73.07 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.596 | 0.798 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.441 | 0.721 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:intro | — | 0.418 | 0.709 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.400 | 0.700 | VECTOR |

### PASS — synonym_left_ear_expression

Query: 左边耳机突然没声音
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 79.27 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.713 | 0.857 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.613 | 0.807 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.601 | 0.800 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.508 | 0.754 | VECTOR |

### PASS — product_model_information

Query: Redmi Buds 5 Pro 是 Seed 耳机测试商品的什么型号？
Required: seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 67.33 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_warranty_policy:seed_wireless_earbuds_质保信息 | — | 0.830 | 0.915 | VECTOR |

### PASS — troubleshooting_charging

Query: 耳机充电失败，充电盒也充不进去电
Required: seed_wireless_earbuds_troubleshooting:无法充电
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 68.62 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.833 | 0.917 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.690 | 0.845 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.640 | 0.820 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:intro | — | 0.460 | 0.730 | VECTOR |

### PASS — brand_service_channel

Query: Xiaomi 品牌售后服务渠道和送保地点应该如何核实？
Required: xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 67.84 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考 | — | 0.841 | 0.920 | VECTOR |

### PASS — store_warranty_reference

Query: 这笔订单是从 Seed Baseus Store 买的，门店质保联系方式怎么核实？
Required: seed_baseus_store_warranty_service_example:intro, seed_baseus_store_warranty_service_example:store_warranty_verification
Forbidden: (none)
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 87.58 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_baseus_store_warranty_service_example:intro | — | 0.757 | 0.878 | VECTOR |
| 2 | seed_baseus_store_warranty_service_example:store_warranty_verification | — | 0.701 | 0.850 | VECTOR |

### PASS — product_scope_isolation

Query: 七天退货时左边耳机无声该怎样排查？
Required: seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连
Forbidden: general_seven_day_return:七天退换申请参考规则, furniture_lift_chair_manual_example:升降椅安装说明
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 68.36 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.761 | 0.880 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.636 | 0.818 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:intro | — | 0.612 | 0.806 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.608 | 0.804 | VECTOR |

### PASS — knowledge_type_topic_filter

Query: 平台七天退换申请有哪些参考规则？
Required: general_seven_day_return:七天退换申请参考规则
Forbidden: general_warranty_policy:通用质保申请参考规则
Metrics: Hit@K 1.000, Recall@K 1.000, MRR 1.000; latency 67.35 ms

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | general_seven_day_return:七天退换申请参考规则 | — | 0.851 | 0.926 | VECTOR |

### FAIL — unrelated_store_query_empty

Query: 月球环形山岩石的年龄与行星环矿物分类方法是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 84.12 ms
Failure: expected_empty_result

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_baseus_store_warranty_service_example:store_warranty_verification | — | 0.267 | 0.633 | VECTOR |
| 2 | seed_baseus_store_warranty_service_example:intro | — | 0.249 | 0.624 | VECTOR |

### FAIL — unrelated_product_query_empty

Query: 比较北极光磁暴预报与近地卫星轨道倾角。
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 68.37 ms
Failure: expected_empty_result

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | seed_wireless_earbuds_troubleshooting:intro | — | 0.247 | 0.623 | VECTOR |
| 2 | seed_wireless_earbuds_troubleshooting:无法充电 | — | 0.178 | 0.589 | VECTOR |
| 3 | seed_wireless_earbuds_troubleshooting:无法配对或频繁断连 | — | 0.169 | 0.584 | VECTOR |
| 4 | seed_wireless_earbuds_troubleshooting:单侧无声或单侧断连 | — | 0.157 | 0.578 | VECTOR |

### FAIL — unrelated_brand_query_empty

Query: 意大利番茄炖牛肉的烹饪步骤和发酵面团比例是什么？
Required: (none)
Forbidden: (none)
Metrics: Hit@K —, Recall@K —, MRR —; latency 91.92 ms
Failure: expected_empty_result

| Rank | Evidence ID | Lexical | Vector | Final | Method |
| ---: | --- | ---: | ---: | ---: | --- |
| 1 | xiaomi_warranty_policy_example:xiaomi_品牌送保流程参考 | — | 0.170 | 0.585 | VECTOR |
