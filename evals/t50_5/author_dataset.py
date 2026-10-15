"""LLM-authored intents and secondary source review, frozen before retrieval.

Run only when intentionally creating a new dataset version, never to tune labels
after seeing retrieval results. Runtime validation verifies the checked-in seal.
"""
from pathlib import Path
import hashlib
import json

from app.services.knowledge import KnowledgeService
from app.evals.retrieval_eval import dataset_fingerprint, RetrievalEvalDataset

ROOT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    cases = {"development": [], "holdout": []}
    reviews = {}
    # ID, query, scope pairs, type, topic, required, forbidden, category.
    positive = [
        ("d01", "Aero100首次配对应该按哪个键几秒？", "PRODUCT/aero100", "USER_GUIDE", "MANUAL", "aero100_manual:pair", "", "exact_model"),
        ("d02", "Aero100 Pro恢复出厂看到什么灯才松手？", "PRODUCT/aero100p", "USER_GUIDE", "MANUAL", "aero100p_manual:reset", "", "similar_model"),
        ("d03", "Aero110用什么音频编码？", "PRODUCT/aero110", "PRODUCT_INFO", "SPEC", "aero110_spec:codec", "", "exact_model"),
        ("d04", "Mist20 Plus水箱能装多少水，香薰怎么放？", "PRODUCT/mist20p", "USER_GUIDE", "MANUAL", "mist20p_manual:spec", "", "similar_model"),
        ("d05", "左边那个听不到了，右边还好，怎么检查？", "PRODUCT/aero100", "TROUBLESHOOTING", "FAULT", "aero100_trouble:silent", "aero100_trouble:mic", "synonym_fault"),
        ("d06", "耳塞放回仓里一直没充上电，Aero100 Pro该看哪？", "PRODUCT/aero100p", "TROUBLESHOOTING", "FAULT", "aero100p_trouble:charge", "", "natural_language"),
        ("d07", "Mist20有风出来但看不到水汽", "PRODUCT/mist20", "TROUBLESHOOTING", "FAULT", "mist20_trouble:nomist", "mist20_trouble:wifi", "synonym_fault"),
        ("d08", "Mist20 Plus下面桌子湿了，该查哪几个地方？", "PRODUCT/mist20p", "TROUBLESHOOTING", "FAULT", "mist20p_trouble:leak", "", "similar_fault"),
        ("d09", "Aero100视频声音慢半拍怎么做交叉验证？", "PRODUCT/aero100", "USER_GUIDE", "MANUAL", "aero100_manual:diagnostic", "", "long_section"),
        ("d10", "Mist20水雾忽大忽小，自动湿度控制应该如何验证？", "PRODUCT/mist20", "USER_GUIDE", "MANUAL", "mist20_manual:diagnostic", "", "long_section"),
        ("d11", "Aero100 Pro网罩脏了能用针捅吗，耳套如何处理？", "PRODUCT/aero100p", "USER_GUIDE", "MANUAL", "aero100p_manual:clean", "", "long_document"),
        ("d12", "Mist20搬家能不能带着水运，应该怎么放？", "PRODUCT/mist20", "USER_GUIDE", "MANUAL", "mist20_manual:storage", "", "long_document"),
        ("d13", "平台质保咨询要准备什么资料？", "PLATFORM/synthmall", "POLICY", "WARRANTY", "platform_warranty:evidence", "platform_return:evidence", "topic_isolation"),
        ("d14", "平台退换寄回前如何包装？", "PLATFORM/synthmall", "POLICY", "RETURN", "platform_return:packing", "platform_warranty:privacy", "topic_isolation"),
        ("d15", "单侧坏了只送一只耳机可以吗？", "CATEGORY/audio", "POLICY", "WARRANTY", "category_audio:pair", "category_furniture:pair", "scope_isolation"),
        ("d16", "岚音品牌渠道的模拟服务码是什么？", "BRAND/lanyin", "SERVICE_INFO", "WARRANTY", "brand_lanyin:channel", "brand_muye:channel", "brand_isolation"),
        ("d17", "北岸店质保柜台的识别码是什么？", "STORE/north", "SERVICE_INFO", "WARRANTY", "store_north:channel", "store_south:channel", "store_isolation"),
        ("d18", "南桥店的其他店订单可不可以当购货证明？", "STORE/south", "SERVICE_INFO", "WARRANTY", "store_south:receipt", "", "store_isolation"),
        ("d19", "Aero100 Pro支持什么编码？", "PRODUCT/aero100p", "", "", "aero100p_manual:spec|aero100p_spec:codec", "aero100_spec:codec", "multiple_correct"),
        ("d20", "Aero100配对按键时间怎么操作？", "PRODUCT/aero100|PRODUCT/aero100p|CATEGORY/furniture", "USER_GUIDE", "MANUAL", "aero100_manual:pair", "aero100p_manual:pair|category_furniture:pair", "similar_model_distractor"),
        ("d21", "耳机蓝牙配对 Aero110触摸多久？", "PRODUCT/aero110|CATEGORY/audio", "USER_GUIDE", "MANUAL", "aero110_manual:pair", "category_furniture:pair|furniture_desk:reset", "furniture_scope"),
        ("d22", "耳机外出前核对电压，转换插头有什么限制？", "PRODUCT/aero100", "FAQ", "USAGE", "aero100_faq:travel", "aero100_manual:power", "type_isolation"),
        ("d23", "音频送检怎么记录通话还是播放的问题，平台交接单记什么？", "CATEGORY/audio|PLATFORM/synthmall", "POLICY", "WARRANTY", "category_audio:record|platform_warranty:handover", "category_humidity:water", "multi_scope"),
        ("d24", "Mist20怎么连接无线网络？", "PRODUCT/mist20|PRODUCT/mist20p", "USER_GUIDE", "MANUAL", "mist20_manual:pair", "mist20p_manual:pair", "similar_model_distractor"),
        ("h01", "Aero110忘掉以前手机重新连，怎么初始化？", "PRODUCT/aero110", "USER_GUIDE", "MANUAL", "aero110_manual:reset", "", "natural_language"),
        ("h02", "Mist20 Plus清除配网需要等什么提示？", "PRODUCT/mist20p", "USER_GUIDE", "MANUAL", "mist20p_manual:reset", "mist20_manual:reset", "similar_model"),
        ("h03", "Aero100通话时对面听不清我，音乐却正常", "PRODUCT/aero100", "TROUBLESHOOTING", "FAULT", "aero100_trouble:mic", "aero100_trouble:silent", "similar_fault"),
        ("h04", "Aero110在口袋里听歌一顿一顿的", "PRODUCT/aero110", "TROUBLESHOOTING", "FAULT", "aero110_trouble:dropout", "", "synonym_fault"),
        ("h05", "Mist20 Plus应用里找不到设备，路由器怎么检查？", "PRODUCT/mist20p", "TROUBLESHOOTING", "FAULT", "mist20p_trouble:wifi", "mist20p_trouble:nomist", "synonym_fault"),
        ("h06", "Aero110风噪突然很大，在室内如何逐项验证？", "PRODUCT/aero110", "USER_GUIDE", "MANUAL", "aero110_manual:diagnostic", "", "long_section"),
        ("h07", "Mist20 Plus运行时噪音变大，怎样排除桌面共振？", "PRODUCT/mist20p", "USER_GUIDE", "MANUAL", "mist20p_manual:diagnostic", "", "long_section"),
        ("h08", "北辰品牌授权检测怎么核实？", "BRAND/beichen", "SERVICE_INFO", "WARRANTY", "brand_beichen:authorization", "brand_lanyin:authorization", "brand_isolation"),
        ("h09", "东岬店寄修包裹注明哪个柜台码？", "STORE/east", "SERVICE_INFO", "WARRANTY", "store_east:delivery", "store_north:delivery", "store_isolation"),
        ("h10", "加湿器送检前水箱和浮子需要怎么保护？", "CATEGORY/humidity", "POLICY", "WARRANTY", "category_humidity:drain|category_humidity:float", "category_audio:pair", "multiple_correct"),
        ("h11", "平台寄修前账户和个人数据如何处理？", "PLATFORM/synthmall", "POLICY", "WARRANTY", "platform_warranty:privacy", "platform_return:packing", "topic_isolation"),
        ("h12", "Aero100耳机是IP几，充电盒能淋雨吗？", "PRODUCT/aero100", "PRODUCT_INFO", "SPEC", "aero100_spec:protection", "aero100p_spec:protection", "type_isolation"),
        ("h13", "耳机Aero100 Pro开盖后按哪里进入连接？", "PRODUCT/aero100p|CATEGORY/audio", "USER_GUIDE", "MANUAL", "aero100p_manual:pair", "category_furniture:pair|furniture_chair:assemble", "furniture_scope"),
        ("h14", "Aero110充电盒供电规格是什么？", "PRODUCT/aero110|PRODUCT/aero100|PRODUCT/aero100p", "USER_GUIDE", "MANUAL", "aero110_manual:power", "aero100_manual:power|aero100p_manual:power", "similar_model_distractor"),
    ]
    def ids(text):
        return ["syn_" + x for x in text.split("|") if x]

    for cid, query, scopes, kind, topic, required, forbidden, category in positive:
        case = dict(case_id=cid, query=query, allowed_scopes=[dict(zip(("scope", "scope_key"), s.split("/"))) for s in scopes.split("|")],
                    required_chunks=ids(required), forbidden_chunks=ids(forbidden), expected_empty=False, top_k=5)
        if kind: case["knowledge_type"] = kind
        if topic: case["topic"] = topic
        cases["development" if cid.startswith("d") else "holdout"].append(case)
        reviews[cid] = {"category": category, "answer_review": "逐段对照源文；required覆盖查询事实，forbidden为错误型号、错误故障或过滤范围外文本。"}

    negatives = [
        ("d25", "Aero100更换电池收费多少钱？", "PRODUCT/aero100", "hard_negative", "全库无维修价格、费用表；相关清洁与电量说明不能回答收费。"),
        ("d26", "Mist20 Plus固件3.7.2修复了哪些漏洞？", "PRODUCT/mist20p", "hard_negative", "全库无固件发布说明或版本3.7.2。"),
        ("d27", "岚音周日官方热线具体是多少？", "BRAND/lanyin", "hard_negative", "只有虚构渠道识别码，无热线号码与周日营业时段。"),
        ("d28", "北极光磁暴与近地卫星轨道倾角的关系", "PLATFORM/synthmall", "unrelated", "全库未涉及天体物理或卫星轨道。"),
        ("d29", "Aero100首次配对按几秒？", "STORE/missing_store", "empty_scope", "此STORE key不存在；商品手册不能穿透Scope过滤。"),
        ("d30", "恐龙化石放射性同位素测年的校准曲线", "PRODUCT/aero100", "unrelated", "全库无古生物年代测定内容。"),
        ("h15", "Aero110电池的零件订货编号是什么？", "PRODUCT/aero110", "hard_negative", "全库无电池零件订货编号，额定输入不能替代零件号。"),
        ("h16", "Mist20的WPA3企业网证书怎样导入？", "PRODUCT/mist20", "hard_negative", "仅说明2.4GHz配网，无企业证书导入流程；频段不是认证协议答案。"),
        ("h17", "南桥店承诺维修超时每天赔多少？", "STORE/south", "hard_negative", "全库无维修时限赔付公式或金额，不把寄件确认当作承诺。"),
        ("h18", "黎曼猜想的完整数学证明", "CATEGORY/audio", "unrelated", "全库无数学证明。"),
        ("h19", "Aero100 Pro耳机无线充电线圈拆卸扭矩是多少？", "PRODUCT/aero100p", "hard_negative", "只说明无线充电功率，不含拆机扭矩；不能用2.5W回答机械参数。"),
        ("h20", "深海热液喷口的硫同位素分馏模型", "BRAND/muye", "unrelated", "全库未涉及海洋地球化学。"),
    ]
    for cid, query, scope, category, reason in negatives:
        cases["development" if cid.startswith("d") else "holdout"].append(dict(
            case_id=cid, query=query, allowed_scopes=[dict(zip(("scope", "scope_key"), scope.split("/")))],
            required_chunks=[], forbidden_chunks=[], expected_empty=True, top_k=5))
        reviews[cid] = {"category": category, "absence_review": reason}

    service = KnowledgeService(ROOT / "knowledge")
    chunks = {c.evidence_id: c for c in service.list_chunks()}
    for split, rows in cases.items():
        for row in rows:
            reviews[row["case_id"]]["split"] = split
            reviews[row["case_id"]]["required_source_quotes"] = {i: chunks[i].content for i in row["required_chunks"]}
        (ROOT / f"{split}.json").write_text(json.dumps({"version": "1.0.0", "cases": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # No human sign-off is implied. Runtime checks are independent of retrieval scores.
    (ROOT / "ground_truth_review.json").write_text(json.dumps({
        "version": "1.0.0", "reviewer": "Codex secondary source review; no human sign-off",
        "method": "检查全部required/forbidden身份、元数据、源段事实；逐条查全库否定样本。不同split使用不同意图，无完全相同query；同一corpus共享，非跨商品泛化测试。",
        "cases": reviews}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    paths = sorted((ROOT / "knowledge").rglob("*.md")) + [ROOT / f"{x}.json" for x in ("development", "holdout", "ground_truth_review")]
    manifest = {"version": "1.0.0", "frozen_before_retrieval": True,
                "files": {p.relative_to(ROOT).as_posix(): sha(p) for p in paths},
                "predeclared_protocol": {"top_k": 5, "current_threshold": 0.28, "historical_threshold": 0.25,
                    "development_threshold_probe": 0.45, "production_changes": False,
                    "selection": "Keep current 0.28; 0.25 and 0.45 are diagnostics only. No fit or repeated per-case tuning.",
                    "hybrid_weights": [0.5, 0.5], "holdout_runs": "current configuration only; no tuning from holdout"}}
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({k: len(v) for k, v in cases.items()})


if __name__ == "__main__":
    build()
