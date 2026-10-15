"""Reproduce the frozen, LLM-authored synthetic corpus (no network calls).

The prose/specifications below were authored by Codex for this experiment.
This is test data, not a source of real product specifications or policies.
"""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "knowledge"
NOTICE = "合成测试数据：虚构品牌、型号与服务约定，仅用于检索实验，不代表真实商品或政策。"


def doc(identity, title, kind, topic, scope, key, sections):
    path = CORPUS / scope.lower() / f"{identity}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (f"---\nid: {identity}\ntitle: {title}（合成测试）\nknowledge_type: {kind}\n"
            f"topic: {topic}\nscope: {scope}\nscope_key: {key}\nversion: '1.0.0'\n---\n"
            f"# {title}\n\n{NOTICE}\n\n")
    for chunk_id, heading, body in sections:
        text += f"## {heading} {{#{chunk_id}}}\n\n{body}\n\n"
    path.write_text(text, encoding="utf-8")


MODELS = {
    "aero100": dict(name="岚音 Aero100", pairing="开盖后按盒背键三秒，白灯慢闪时选择 Aero100", reset="双耳入盒，长按盒背键十秒，橙灯闪三次后松开", codec="SBC、AAC", water="IPX4", hours="6", power="5V 1A", extra="不支持无线充电；不具备双设备同时连接"),
    "aero100p": dict(name="岚音 Aero100 Pro", pairing="开盖后按盒侧键五秒，蓝灯交替闪烁时选择 Aero100 Pro", reset="双耳入盒，长按盒侧键十五秒，紫灯闪两次后松开", codec="SBC、AAC、LDAC", water="IPX5", hours="8", power="5V 1A", extra="支持双设备待机；无线充电功率上限为2.5W"),
    "aero110": dict(name="岚音 Aero110", pairing="双耳取出后同时触摸左右耳四秒，在手机选择 Aero110", reset="双耳取出，触摸双侧面板十二秒，绿灯熄灭后放回盒中", codec="SBC、LC3", water="IPX4", hours="7", power="5V 0.8A", extra="需要手机启用LE Audio才能使用LC3；不支持LDAC"),
    "mist20": dict(name="沐野 Mist20 加湿器", pairing="按住联网键六秒，Wi-Fi灯快闪后连接2.4GHz网络", reset="断电三十秒再接电，长按联网键八秒清除配网记录", codec="2.4GHz Wi-Fi，IEEE 802.11 b/g/n", water="底座不防水", hours="12", power="24V 1A专用适配器", extra="水箱容量2L；不可添加精油；无蓝牙音频功能"),
    "mist20p": dict(name="沐野 Mist20 Plus 加湿器", pairing="按住联网键三秒，Wi-Fi灯慢闪后通过应用扫描底部码", reset="保持通电，长按联网键十二秒，蜂鸣两声后清除配网记录", codec="2.4GHz Wi-Fi，IEEE 802.11 b/g/n", water="底座不防水", hours="18", power="24V 1.5A专用适配器", extra="水箱容量3L；香薰仓可放专用香薰片，禁止向水箱倒精油"),
}


def manual(key, m):
    name = m["name"]
    audio = key.startswith("aero")
    sections = [
        ("identify", "型号与包装核对", f"本手册只适用于{name}。查看铭牌完整后缀，Pro、Plus与基础版不可互换操作。包装应含主机、快速说明卡与充电线或适配器。首次通电前核对外壳是否开裂、触点是否松动；运输受潮时不要尝试开机。序列号用于登记，不可凭外观颜色推定型号。"),
        ("pair", "首次连接与配对", f"{name}首次连接：{m['pairing']}。旧手机已连接时先关闭旧设备连接，再在新手机执行配对。不要在升级或电量不足时反复按键。完成后确认设备名称含完整型号后缀；邻近同名设备较多时关闭其他设备再试。"),
        ("reset", "清除记录与恢复连接", f"{name}恢复连接操作：{m['reset']}。随后删除手机或应用中的旧设备条目，重新执行首次连接。该操作会清除连接记录，不会改变硬件型号。基础版与增强版的按键位置、等待时间与指示灯不同，不能借用其他型号步骤。"),
        ("power", "供电与充电规格", f"{name}额定输入为{m['power']}。{m['extra']}。用干燥软布清理接口，插头完全插入后再观察指示灯。不可把高电压专用电源接入低压口。接触不良时先换合规格线材，不要弯折端口或向端口喷清洁剂。"),
        ("spec", "技术参数与兼容性", f"{name}通信规格为{m['codec']}，标称连续使用{m['hours']}小时。标称时间在实验模式获得，实际受音量、雾量、网络和温度影响。防护声明为{m['water']}。{m['extra']}。兼容性应以本型号参数为准，不根据相似商品名称补充能力。"),
        ("indicators", "灯光和提示音", f"{name}连接指示与电量指示分开显示。白色常亮表示通电完成，红色慢闪表示电量或供电不足；联网或配对状态以首次连接章节为准。灯光被遮挡时改变观察角度，不要敲击机壳。出现持续蜂鸣时停止操作，记录出现时间、最近操作与环境温度后再排查。"),
        ("clean", "清洁保养与存放", f"{name}清洁前必须断开外部供电。" + ("耳套拆下后单独擦拭，完全晾干再装回。网罩只用干燥软毛刷，不可用针穿刺。盒内触点用无纤维干布轻擦，不要使用砂纸。" if audio else "每天更换清水，倒水时避开底座风道。每周用软布去除水箱浮垢，禁止钢丝球刮擦雾化片。底座不可浸泡，清洗后检查密封圈方向。") + "长期不用时置于阴凉干燥处，避免暴晒与冷凝。"),
        ("safety", "异常停用与安全边界", f"{name}出现焦味、壳体鼓起、冒烟或液体进入供电口时立即停止使用并断电。不要为了复现故障持续通电，不拆卸电池或电源模块。一般连接失败可以按故障排查章节检查；异常发热不适用反复重置。向服务人员描述现象时区分温热与烫手，并提供环境条件。"),
        ("diagnostic", "分阶段诊断记录与交叉验证", diagnostic(name, audio)),
        ("storage", "搬运运输与环境", f"{name}建议在5至35摄氏度、无结露环境中使用。冬季从室外移入室内后先等待机身回温再接电。" + ("运输时把双耳放回盒内，避免磁吸触点与金属杂物接触。登机运输按承运方对电池的要求办理，本手册不提供航空容量认证。" if audio else "搬运前倒空水箱并擦干底部。装有水的机器不倾斜运输，水箱盖不作为提手。重新安装后确认底座水平，再加水至刻度线。") + "包装材料不能覆盖散热孔，长期储存后先检查线材绝缘层。"),
    ]
    doc(f"syn_{key}_manual", f"{name}多章节说明书", "USER_GUIDE", "MANUAL", "PRODUCT", key, sections)


def diagnostic(name, audio):
    # Distinct scenarios, not duplicated padding. H3 sections deliberately stay in one H2 chunk.
    scenarios = (
        [("左侧无声", "关闭单声道与左右平衡偏移，交换耳套后播放本地测试音", "若另一台手机正常，记录系统音频设置；仍无声转硬件检测"),
         ("双侧断续", "远离拥挤无线接入点，在空旷位置播放下载音频", "本地音频正常而在线播放异常时检查网络"),
         ("通话回声", "关闭第二台设备的通话连接，降低通话音量", "确认免提与耳机麦克风没有同时开启"),
         ("盒中不充电", "用干布清洁弹针，将耳套调整后轻放入槽", "接触灯亮起后等待十分钟，仍未变化再更换线材"),
         ("配对项消失", "关闭旧手机蓝牙，重新进入本型号配对模式", "搜索设备列表而非已保存列表，并记录指示灯状态"),
         ("视频不同步", "退出游戏模式后用本地视频对照另一播放器", "仅一款应用异常时保留版本和片段时间点"),
         ("风声放大", "在室内关闭降噪与通透，保持麦克风口无遮挡", "不同模式分开记录，不能把风噪当作左耳断连"),
         ("触摸不灵", "擦干触控面板与手指，取下覆盖触控区的贴膜", "避免戴手套；不要用金属尖物按压传感器"),
         ("低音变弱", "调整耳套尺寸并检查出音网积尘", "贴合改变后恢复属于佩戴因素，不能推断驱动单元损坏"),
         ("电量下降快", "关闭高码率并固定中等音量完成一轮计时", "记录每侧起止电量，单次估算不等于电池容量鉴定"),
         ("切换设备失败", "断开旧设备后再连接新设备", "核对型号是否具备双设备待机，基础版不可套用Pro能力"),
         ("盒盖灯常亮", "移开磁性支架，检查盒盖是否完全合拢", "若灯持续不灭而无异常发热，记录视频供服务人员确认")]
        if audio else
        [("有风无雾", "确认水位位于最低与最高刻度之间，重新放平底座", "有风但水面无波纹时断电检查雾化片水垢"),
         ("桌面水渍", "检查密封圈是否扭曲，水箱盖是否斜扣", "擦干后空置观察，区分外壳残水与持续漏水"),
         ("联网失败", "确认手机连接2.4GHz网络并关闭路由器访客隔离", "5GHz专用网络无法用于首次配网"),
         ("湿度不升", "关窗后固定中档雾量，远离空调出风口放置", "外置湿度计应距机器一米，避免直接被水雾喷到"),
         ("噪声变大", "检查桌面水平，移走底部硬币与塑料包装", "空腔共振与电机卡滞需区分，异响伴焦味时停止使用"),
         ("有异味", "倒空隔夜水并清洁水箱，禁止加消毒液", "更换水源后记录是否消失，不能用香精掩盖"),
         ("自动停机", "查看缺水灯，重新安装浮子与水箱", "检查浮子是否被水垢卡住，不短接缺水保护"),
         ("白粉沉积", "尝试低矿物质水，擦拭周围家具", "矿物残留与机器漏粉不同，记录水源"),
         ("雾量不稳", "关闭自动湿度控制后用固定档位测试", "自动模式达到目标后降低输出属于预期行为"),
         ("底座进水", "断开插座供电后移除适配器", "不可翻转通电烘干，不拆开带电底盖"),
         ("应用离线", "检查路由器是否重启、设备是否重新分配地址", "本地按键可用但应用离线时优先排查网络"),
         ("水箱装不平", "清除定位槽杂物，按方向对准标记", "不通过增加外力压紧水箱，避免密封圈移位")]
    )
    text = f"以下为{name}连续诊断流程。一次只改变一个条件，并保留变化前后记录。章节中的记录模板用于区分环境因素、连接设置与硬件现象，不是自动判定售后资格。\n\n"
    for index, (symptom, action, conclusion) in enumerate(scenarios, 1):
        text += (f"### 观察项目{index}：{symptom}\n\n"
                 f"准备阶段：记录{name}的完整型号、最近一次正常使用时间、现场温湿度和电源来源。询问现象是每次出现还是偶发，并确认没有危险发热、异味或外壳破损；存在安全异常时终止本项验证。\n\n"
                 f"验证动作：{action}。在相同环境下完成前后两次观察，写下操作顺序、持续时间与灯光变化。若操作需要重置，先告知连接记录会清除，再按本型号重置章节执行，不能采用相似型号的按键时长。\n\n"
                 f"结果解释：{conclusion}。记录只描述本次测试条件下的现象，不把一次成功连接推断为故障永久消失，也不把一次失败推断为用户损坏。再次复现时附上与前次不同的条件，便于人工比较。\n\n")
    return text


def build():
    for key, m in MODELS.items():
        manual(key, m)
        audio = key.startswith("aero")
        name = m["name"]
        sections = ([
            ("silent", "单侧无声与声道平衡", f"{name}左边耳机没声音、右耳正常时，先把手机左右声道平衡调到中间，清理左侧出音网，再将双耳放回盒内十秒后重连。两侧都没有声音时先检查输出设备选择，不能直接套用单侧排查。"),
            ("dropout", "间歇卡顿与无线干扰", f"{name}走动时声音断断续续，先播放本地音频并远离微波炉与拥挤的无线热点。断续不同于持续单侧无声；先比较手机贴近与放入口袋时是否变化，再排查人体遮挡。"),
            ("charge", "无法充电与触点检查", f"{name}放入盒中不进电时检查弹针回弹，用干布擦净触点，再确认盒体电量。机身烫手或电池鼓包立即停用；不要用短接触点的方法测试充电。"),
            ("mic", "麦克风收音小", f"{name}别人听我说话很小声时检查应用麦克风权限，并在安静室内录音。确认输入设备选择耳机麦克风；播放音乐音量正常不能证明麦克风正常。")]
            if audio else [
            ("nomist", "风扇转动但没有水雾", f"{name}有风却不出雾时检查水位、浮子和雾化片结垢，断电后按清洁章节处理。缺水灯亮不等于无线配网失败；禁止短接浮子。"),
            ("leak", "底部渗水与密封圈", f"{name}桌面出现水渍时倒空水箱，检查密封圈扭曲与箱盖斜扣。重新装平后擦干外壁观察，区分残水与持续渗漏，禁止带水翻转底座。"),
            ("wifi", "应用搜不到机器", f"{name}联网失败时使用2.4GHz Wi-Fi，关闭访客隔离并靠近路由器，再按本型号配网步骤重试。Wi-Fi密码区分大小写；不支持5GHz首次配网。"),
            ("smell", "水箱异味", f"{name}水有味道时更换隔夜水并清洗水箱，不加入香精掩盖异味。清洁底座时不可浸水，阴干后再使用。")])
        doc(f"syn_{key}_trouble", f"{name}故障排查", "TROUBLESHOOTING", "FAULT", "PRODUCT", key, sections)

    for key in ["aero100", "aero100p", "aero110"]:
        m = MODELS[key]
        doc(f"syn_{key}_spec", f"{m['name']}参数卡", "PRODUCT_INFO", "SPEC", "PRODUCT", key, [
            ("codec", "音频编码", f"{m['name']}支持的音频编码是{m['codec']}。编码协商取决于手机系统与音源设置，不能依据蓝牙图标推断实际编码。"),
            ("battery", "续航条件", f"{m['name']}单次标称续航{m['hours']}小时，基于中等音量、关闭增强功能条件。充电盒续航总量不在本参数卡中。"),
            ("protection", "防护范围", f"{m['name']}耳机防护等级为{m['water']}，充电盒无防水声明。雨淋后擦干再充电，不适合游泳或热水冲洗。")])

    policies = [
        ("platform_return", "平台退换资料说明", "RETURN", "PLATFORM", "synthmall", [
            ("evidence", "提交资料", "合成商城退换咨询需准备订单号、商品全貌和问题照片。资料齐全仅表示可以受理咨询，不等于审核通过。"),
            ("packing", "包装建议", "寄回前核对配件清单，使用缓冲材料保护接口并移除个人账户。不要寄送与问题无关的私人物品。"),
            ("tracking", "物流记录", "保留寄件单号与交接照片，物流显示签收后仍需等待人工核对商品。此文本不提供赔付金额。")]),
        ("platform_warranty", "平台质保资料说明", "WARRANTY", "PLATFORM", "synthmall", [
            ("evidence", "质保资料", "平台质保咨询需准备购买凭证、完整型号、序列号及故障视频。是否在保、重复申请与基础资格由业务服务核实，知识文本不能替代。"),
            ("privacy", "送修隐私", "送检前备份并退出个人账户，移除存储卡；维修人员不应索要支付密码。无法开机时在交接单注明数据未清除。"),
            ("handover", "交接记录", "交接单应记载外观划痕、附带配件与故障描述，双方核对后保留副本。未经检测不承诺换新或退款。")]),
        ("platform_faq", "平台通用问答", "SERVICE", "PLATFORM", "synthmall", [
            ("status", "进度查询", "合成商城受理进度在订单服务记录中查看，物流轨迹与审核状态不是同一字段。"),
            ("address", "地址核实", "寄修地址应从已核实的当前服务单获取，不凭聊天记录中的旧地址寄件。"),
            ("invoice", "凭证补充", "缺少发票时可以提交订单支付记录供人工核验，是否接受以业务处理结果为准。")]),
        ("category_audio", "音频品类送检说明", "WARRANTY", "CATEGORY", "audio", [
            ("pair", "双耳送检", "音频品类单侧耳机故障建议同时携带左右耳和充电盒，便于对比；仅送充电线无法定位单侧断连。"),
            ("hygiene", "卫生准备", "送检耳套应保持干燥并清除表面污物，不向麦克风网罩喷酒精。"),
            ("record", "声音证据", "记录故障发生在通话还是媒体播放，附上手机系统和应用版本，避免仅写没声音。")]),
        ("category_humidity", "加湿品类送检说明", "WARRANTY", "CATEGORY", "humidity", [
            ("drain", "排空水箱", "加湿器送检前倒空水箱并晾干，单独包裹适配器，不将残水带入运输箱。"),
            ("water", "水源记录", "排查白粉与水垢时提供自来水、过滤水或纯净水等水源记录。"),
            ("float", "浮子保护", "缺水保护浮子不可拆除或短接，运输时防止浮子遗失。")]),
        ("category_furniture", "家具品类安装说明", "MANUAL", "CATEGORY", "furniture", [
            ("pair", "双侧扶手配对安装", "升降椅左右扶手安装前核对L和R标记，先把螺丝旋入三圈再交替拧紧。这里的配对安装与蓝牙耳机配对无关。"),
            ("reset", "升降复位", "升降桌断电后重新接线，按住下降键至最低点完成复位，不能用于耳机恢复出厂。"),
            ("noise", "单侧异响", "椅子左侧无声而右侧摩擦时检查扶手螺丝与垫片，不向气压杆加油。")]),
    ]
    for identity, title, topic, scope, key, sections in policies:
        kind = "FAQ" if identity == "platform_faq" else "USER_GUIDE" if topic == "MANUAL" else "POLICY"
        doc(f"syn_{identity}", title, kind, topic, scope, key, sections)

    for key, name, channel in [("lanyin", "岚音", "服务码LY-TEST"), ("muye", "沐野", "服务码MY-TEST"), ("beichen", "北辰", "服务码BC-TEST")]:
        doc(f"syn_brand_{key}", f"{name}品牌服务", "SERVICE_INFO", "WARRANTY", "BRAND", key, [
            ("channel", "渠道核实", f"{name}合成品牌使用{channel}标识模拟服务渠道。服务地址应由已核实服务单提供，测试码不是实际联系方式。"),
            ("serial", "序列号登记", f"{name}送检记录完整序列号和型号后缀，模糊照片需重新拍摄。不能将其他品牌检测单替代本品牌凭证。"),
            ("authorization", "授权核验", f"{name}授权服务说明应核对当前工单主体，店铺自称授权不能替代核验。本资料不列出真实网点。")])

    for key, name, code in [("north", "北岸合成店", "NA-17"), ("south", "南桥合成店", "SQ-29"), ("east", "东岬合成店", "DJ-41")]:
        doc(f"syn_store_{key}", f"{name}质保服务", "SERVICE_INFO", "WARRANTY", "STORE", key, [
            ("channel", "门店核实", f"{name}模拟服务柜台识别码为{code}，受理前核对订单所属店铺。识别码不能作为真实热线拨打，也不表示所有门店通用。"),
            ("receipt", "购货记录", f"{name}咨询需提供该店订单号与支付时间，其他店铺购物记录不可作为本店购货证明。"),
            ("delivery", "寄修确认", f"{name}寄件前通过服务单核实收件信息，包裹注明柜台识别码{code}及配件清单。本知识不规定质保时长或受理资格。")])

    for key, name in [("aero100", "Aero100"), ("mist20", "Mist20"), ("aero100p", "Aero100 Pro")]:
        doc(f"syn_{key}_faq", f"{name}常见问答", "FAQ", "USAGE", "PRODUCT", key, [
            ("difference", "相似型号辨识", f"{name}的完整名称印在铭牌上，购买页面简称可能省略后缀。查询操作前先核实型号，不能把Plus和Pro当作颜色名。"),
            ("travel", "异地使用", f"{name}异地使用前核对电源规格，转换插头不能自动转换电压。本文不包含航空认证或国际认证编号。"),
            ("accessory", "配件选用", f"{name}使用与接口匹配的配件，更换后记录配件批次。本文不提供电池零件订货号、维修价格或固件版本发布表。")])

    for identity, title, sections in [
        ("furniture_chair", "北辰 C10 升降椅", [("assemble", "靠背安装", "C10靠背用四颗M6螺丝固定，先对角预紧再检查扶手间距。"), ("charge", "无线充电托盘", "C10扶手充电托盘额定输入12V 2A，与耳机5V输入不可混用。"), ("clean", "布面清洁", "C10布面局部污渍用微湿软布处理，禁止把靠背泡入水中。")]),
        ("furniture_desk", "北辰 D10 升降桌", [("assemble", "桌腿安装", "D10桌腿先安装横梁，再连接电机线，连接前断开电源。"), ("reset", "下降复位", "D10长按下降键八秒，桌面到底后轻微回弹表示复位完成。"), ("error", "E07故障", "D10显示E07表示两侧电机高度不同步，清空桌面后按下降复位流程处理。")]),
    ]:
        doc(f"syn_{identity}", title, "USER_GUIDE", "MANUAL", "PRODUCT", identity, sections)


if __name__ == "__main__":
    build()
    print(f"Wrote {len(list(CORPUS.rglob('*.md')))} synthetic documents")
