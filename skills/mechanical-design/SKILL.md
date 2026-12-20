---
name: mechanical-design
description: 从课程任务书或结构化工况计算带式输送机用二级圆柱齿轮减速器，优化传动比分配、生成并复审 NX 装配与斜齿轮 STEP、图纸和计算说明书，或批量回归机械设计任务。
---

## 确认输入
在 AutoLabStudio 根目录运行。若从个人技能目录调用，优先使用环境变量 AUTOLAB_ROOT，其次使用 ~/.gemini/antigravity/scratch/AutoLabStudio。确认存在 plugins/gearbox 及项目内的 skills/mechanical-design/scripts/run.py。只读原件，另建版本目录。优先使用用户的任务书、教材版本、标准和校方模板。参见 [输入和执行](references/inputs.md)。缺少必要数据时输出缺项、单位和出处，不套用样例。`run.py` 自动流水线默认计算直联/V 带两级展开式外啮合圆柱齿轮减速器；**分流式（高速级双路斜齿）**及定制轴向公差链课设须遵循 [分流式与轴向公差链规范](references/split_power_and_tolerance_chains.md)。

## 执行
1. 核对解析值与原页、材料状态、载荷和寿命。模板无法识别时保留原文并人工核对。先用 calc 校核候选，读取 trials.json，比较中心距、实际输出转速与约束。限定搜索范围内无解只说明该范围无解。
2. 按 [建模与验收](references/model.md) 重建并回读。优先执行 nx，缺少 NX 时用 docs 生成开源网格并列出缺项。禁止使用旧模型或样例载荷填补失败环节。
3. 检查 engineering.json 的每步公式、适用范围、引用及版本，参见 [知识来源](references/sources.md)。对照 BOM、图纸、报告和梁模型。逐项检查 gate.json、fem.json、cad/interference_report.json。保留未通过的证据，改参数或几何后全链再生。
4. REVIEW 表示待复核，REJECTED 表示存在失败项，BLOCKED 表示输入或候选受阻，ERROR 表示执行异常。所有状态均非合格成品。缺少来源、装配功能、制造尺寸与公差、校方要求或审核记录时禁止放行。
5. 交付输入快照、候选记录、计算库、版本哈希、零部件、装配及回读记录、图纸、BOM、说明书和校核证据。区分试验与正式参数，给出未决项及备选依据。按知识、公式、数据、程序、建模、工作流程分类归因，将失败工况加入开发回归，封存独立盲测。

## v0.7 能力增量（前置 V 带 + 49 件全附件 + 原生约束）
- 支持直联与前置 V 带两种输入驱动：`inputs.front_drive = "vbelt"`（可选 `i_vbelt`、`vbelt_KA`），通过 `plugins/gearbox/vbelt.py` 计算带型、带轮直径、中心距、包角、根数及压轴力 $F_p$，并自动叠加至 `shaft_I` 外伸端载荷与梁 FEM 校验。
- `shaft_system = "integral"` 时默认采用 GB/T 10095 齿侧间隙 `backlash_mm = 0.1`、支持 `6205–6316 / 30205–30315` 轴承自动升档与动态轴承座宽、热平衡油池深度及紧凑端盖防碰削平。
- 装配体标配 **49 组件 / 57 实体**（含视孔盖/垫片/4 螺钉、2 起盖螺钉、放油铜垫圈、油标尺等），并在主干 `nx_gearbox_journal_template.py` 中自动施加 **22 条 NX 12 `ComponentPositioner` 原生装配约束**，由 `nx_readback.py` 独立重开验证 `all_constraints_solved == True`。
- 配套工程图可调用 `gb-dwt-drafting`（`training/drafting_lab/generate_5c_pack.py`），五项功能门禁见 `training/assembly_lab/verify_assembly_5checks.py`。

## v1.0-rc1 统一无人值守生产与闭环能力
- **统一生产入口**：`skills/mechanical-design/scripts/produce_course_design.py --task <file> --out <dir> [--id <case_id>] [--mode nx|calc] [--mutate-json <delta.json>]`，单命令完成多格式任务书解析（`.json/.md/.txt/.docx/.pdf/.png` 含 WinRT OCR 与缺参分级拦截）、全流程计算、NX 12 建模与 22 约束装配、216 相位动态啮合、Stage 5C 国标工程图、DOCX/PDF/XLSX 说明书与跨文件一致性校验，并自动调用独立验收 Skill `mechanical-design-auditor`（10 域 100 分制硬否决）。
- **自主返工与参数联动**：`autonomous_loop.py` 提供检查点快照、故障诊断与有限重试回滚；中途改参时通过 `compute_impact_propagation()` 识别所有受影响模块、零件、图纸与报告并全链重建。
- **工程严谨性闭环**：支持 `RH/LH/LH/RH` 斜齿旋向与中间轴轴向力抵消、GB/T 10095 精度与公法线 $W_k$ 检验、3D 轴承内外圈+正装 X 轴向游隙与静安全 $S_0$、全危险截面净截面疲劳、GB/T 1800.2 与 RSS 公差链、13 项标准溯源，真实关闭 `gate.json` 全部 8 项待审。

## v1.1 实战提炼增量（分流式、公差链、STEP 零片体与现行国标）
- **分流式拓扑与 `NU` 轻载校核**：对称双路斜齿抵消轴向力、自由浮动均载 vs 止动端包络双工况分离、浮动行程预算，以及满载/空载/轻载同步转速上限下的 `NU` 最小径向载荷 $F_{r,\min}$ 校验。详见 [split_power_and_tolerance_chains.md](references/split_power_and_tolerance_chains.md)。
- **轴向公差链、配磨与热-黏度耦合**：禁止链内关键段沿用 `GB/T 1804-m`，按真实贴合端面建立公差链与实测配磨公式，明确套筒 `Φd H7/g6` 与凸缘备注；同步执行 Walther 双对数黏度比 $\kappa = \nu/\nu_1$ 临界温度与传热系数校核。
- **NX 12 STEP 零片体与证据边界**：带周期面紧固件切螺纹前执行 `ShapeUpgrade_ShapeDivideClosed` 防 `CRTOBY 15110`，断言日志零片体与 `N_nx_instances = N_bom_qty + N_split_bearings`；严格区分二维齿廓采样、三维静态干涉与轴向套筒通道检查。详见 [model.md](references/model.md)。
- **现行国标核对（2020–2025）**：覆盖 `GB/T 5014—2017`、`13575.1—2022`、`10412—2025`、`5783—2025`（全螺纹六角头螺栓）、`10095.1—2022`、`283—2021`、`13871.1—2022`、`28575—2020` 及 `15835—2011`。详见 [sources.md](references/sources.md)。
