---
name: mechanical-drafting-expert
description: Expert Chinese GB mechanical drafting knowledge and executable rules for cylindrical gear reducers (views, sections, dimensioning, fits, GD&T, roughness, BOM, assembly & part drawings).
---

# Mechanical Drafting Expert (Reducer Specialist)

本 Skill 沉淀了面向二级圆柱齿轮减速器的现行国标工程制图专业知识与机器可执行规则，覆盖视图/剖视、尺寸链与基准、极限与配合、几何公差、表面粗糙度、轴/齿轮/端盖/箱座/箱盖零件图及装配图全流程。

## 核心架构原则
1. **语义决策与几何引擎解耦**：本 Skill 负责提供规范的视图规划、基准选择、配合/公差/粗糙度语义与技术要求；具体图元投影、自适应比例、碰撞避让与原生 DWG/PDF/PNG 输出由确定性 Python 制图引擎执行，禁止手写硬编码坐标。
2. **现行国标优先**：全部规则以三本本地权威教材（《机械制图手册》第5版、《最新标准机械图图集》、《机械设计课程设计》2016年版）为载体，并已对齐现行有效国家标准版次（如 `GB/T 1182-2018`、`GB/T 1800.1/2-2020`、`GB/T 131-2006`）。
3. **三件套交付红线**：每张图纸必须同步输出原生 `.dwg`、矢量 `.pdf` 与高清 `.png` 渲染预览，且所有 BOM 项、参数表、尺寸链与 3D NX 模型保持单一事实源一致。

## 按需加载参考手册 (`references/`)
- 视图、投影与剖视规则：[01_views_sections_lines.md](references/01_views_sections_lines.md)
- 尺寸注法、基准与尺寸链：[02_dimensioning_datums.md](references/02_dimensioning_datums.md)
- 极限配合、几何公差与表面粗糙度：[03_tolerances_fits_roughness.md](references/03_tolerances_fits_roughness.md)
- 轴类零件图（齿轮轴/中间轴/输出轴）：[04_shaft_part_drawings.md](references/04_shaft_part_drawings.md)
- 齿轮零件图（直齿/斜齿/腹板）：[05_gear_part_drawings.md](references/05_gear_part_drawings.md)
- 轴承端盖（透盖/闷盖）与标准件：[06_endcap_and_standard_parts.md](references/06_endcap_and_standard_parts.md)
- 箱体（箱座）与箱盖零件图：[07_housing_base_and_cover.md](references/07_housing_base_and_cover.md)
- 减速器装配图、球标与明细栏：[08_reducer_assembly_drawing.md](references/08_reducer_assembly_drawing.md)
- 现行国家标准版次对照与纠偏：[09_gb_standards_reconciliation.md](references/09_gb_standards_reconciliation.md)

## 机器可执行规则库 (`rules/`)
- 结构化规则集：[drafting_rules.json](rules/drafting_rules.json)（48 条覆盖 8 大领域、带精确来源页码与可执行判据的硬规则）。
- 配套自动化验证：`tests/drawing/test_drafting_knowledge_rules.py`、`tests/drawing/test_stage15_drafting_engine.py`。

## v1.1 实战纠偏要点（分流式/装配/零件图复审沉淀）
- **公差链、配合与反歧义 GD&T**：轴向链关键段禁留 `GB/T 1804-m`，套筒轴段显式标 `g6`；基准/跳动框格与目标轴颈尺寸线严格共线，减重孔标注与齿顶跳动分离，双端面跳动加 `2×`。
- **原生堆叠偏差与旋转断面**：DWG 保留原生 MTEXT 堆叠偏差（`{\H0.72x;\S...^...;}`，ASCII `^`）并在 PDF 打印副本拆分三字段防重叠；第一角旋转移出断面标注 `↺ 90°` 符号及说明。
- **装配图视图完整性与现行国标**：配合直接上剖分面视图、非等距地脚孔逐段标全且总长加括号、拓扑零交叉球标 + 3D STEP 射线核验；更新 `GB/T 5783-2025`（全螺纹六角头螺栓）、`5014-2017`、`10095.1-2022`、`10412-2025`、`13575.1-2022`、`28575-2020`、`15835-2011`。

## 统一 5C 生产引擎（已收编归档旧 `gb-dwt-drafting` 与 `mechanical-part-drawing`）
- 入口：`training/drafting_lab/generate_5c_pack.py --sheets core|full`（支持全套 9 张图纸 `.dwg + 矢量 .pdf + .png` 三件套）。
- 底座：`gb_layout_engine.py`（动态比例、`BBoxManager`、`NonCrossingBalloonPlacer`）、`dwg_pdf_export.py`、`reducer_part_composers.py`、`gb_section_composer.py`。
