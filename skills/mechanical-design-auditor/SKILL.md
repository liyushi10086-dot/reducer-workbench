---
name: mechanical-design-auditor
description: 独立于生产模块的二级圆柱齿轮减速器全链路机械设计验收 Skill：独立复算、3D STEP 旋向检验、NX 12 原生文件回读与约束/干涉检查、AutoCAD 2018 图纸规范与三维/BOM一致性审计、说明书一致性与文件哈希完整性校验，输出确定性 100 分制审计报告。
---

# Mechanical Design Auditor (独立验收模块)

## 1. 独立性原则（硬性约束）
- 本 Skill 严禁导入 `plugins.gearbox`、`skills/mechanical-design/scripts` 或 `core.report_engine` 中的任何计算、出图或报告代码。
- 所有工程公式均在 `scripts/independent_formulas.py` 中从第一性原理独立实现；所有 CAD 模型与工程图均通过独立的 Siemens NX 12 (`run_journal.exe`) 与 AutoCAD 2018 (`accoreconsole.exe`) 进程回读验证。

## 2. 十大独立审计域与 100 分确定性评分体系

| 域编号 | 审计域 | 满分 | 核心检查项 |
|---|---|---:|---|
| D1 | `task_coverage` | 8 | 任务书输入覆盖、输出转速误差、电机功率裕度、齿面硬度差 $\Delta\text{HBW}\ge 30$、校方要求 |
| D2 | `independent_calc` | 14 | 功率/转速/转矩链独立复算、中心距、齿轮 $d/d_a/d_f$、啮合力、接触/弯曲应力、互质齿数、公法线 $W_k$ |
| D3 | `strength_fatigue_life` | 14 | 三维静力平衡、最小轴径合理性、多危险截面净截面疲劳 $S\ge 1.5$、轴承独立 $L_{10h}$ 与 $S_0\ge 1.0$、平键挤压、FEM 刚度与强度 |
| D4 | `gear_hand_forces` | 8 | 直/斜齿旋向配对（中间轴双轮同旋向抵消轴向力）、作用力与反作用力、3D STEP 实体螺旋方向独立实测 (`inspect_step_helix_sign`) |
| D5 | `nx_readback_constraints` | 12 | 隔离目录重开 NX 12 `gearbox_assembly.prt` 独立回读：49 组件/57 实体、22/22 原生约束全解、0 干涉、0 探针失败 |
| D6 | `motion_tolerance_disassembly` | 10 | 216 相位动态啮合 0 重合、GB/T 1800.2 配合公差、最坏法向侧隙、轴向公差链/RSS 与壁隙、拆装路径、键槽壁厚、油浴边界 |
| D7 | `cad_drawing_standards` | 10 | AutoCAD 2018 独立 `DXFOUT` 回读 + `TEMPLATE_SPEC.json` 审计：图层/字型/标注、国标比例、标题栏、剖面线、形位公差、尺寸与配合代号数量、0 越界/重叠 |
| D8 | `drawing_3d_bom_consistency` | 8 | 2D 图纸外廓尺寸/标注直径/齿数/模数/公法线与三维及计算库一致；`bom.json` 与装配图 DWG 明细表逐行一致 |
| D9 | `report_consistency` | 8 | DOCX 表格与 PDF 文本独立解析：章节/表格完整，电机、中心距、模数、齿数、轴承型号、转速转矩、油量、V 带参数与计算库完全一致，无过期矛盾值 |
| D10 | `deliverables_integrity` | 8 | 强制交付文件齐全、`gate.json` 无 `pending`/`failed`、全量文件 SHA-256 独立重算 100% 匹配 |

## 3. 零容忍一票否决（Hard Veto）
- 任一审计域出现 `severity == "critical"` 错误，即判定 `verdict = "FAIL"`, `passed = False`，且 `total_score` 封顶不超过 `59.0` 分。
- 仅当 `critical_error_count == 0` 且 `total_score >= 95.0` 时判定 `verdict = "PASS"`。

## 4. 命令行用法
```powershell
.\.venv\Scripts\python.exe skills/mechanical-design-auditor/scripts/auditor.py --case-dir <dir> [--task-file <path>] [--out <audit.json>] [--skip-nx-rerun] [--skip-dwg-rerun]
```

## 5. 故障注入验证
```powershell
.\.venv\Scripts\python.exe skills/mechanical-design-auditor/scripts/fault_injection.py
```
覆盖错误轴径、错误齿轮旋向、轴承寿命不足、真实 NX 装配干涉、缺失图纸尺寸、错误公差、明细表不一致、说明书数据过期、文件哈希篡改与 3D STEP 旋向不符共 10 类故障，要求关键错误检出率达到 **100%**。

## 6. 专项制图独立验收器（Stage 15.5: `drafting_auditor.py`）
- **8 大制图审计域（100 分制 + Critical 零容忍一票否决）**：
  - `DA1_dimensioning` (15)、`DA2_views_scale_bounds` (12)、`DA3_sectioning_rules` (12)、`DA4_tolerances_fits` (15)、`DA5_surface_roughness` (10)、`DA6_balloons_bom` (14)、`DA7_3d_2d_deliverables` (12)、`DA8_manufacturability_readability` (10)。
- **命令行用法**：
```powershell
.\.venv\Scripts\python.exe skills/mechanical-design-auditor/scripts/drafting_auditor.py --case-dir <dir> [--drawings-dir <dir>] [--rerun-dwg] [--out <audit.json>]
.\.venv\Scripts\python.exe skills/mechanical-design-auditor/scripts/drafting_fault_injection.py
```
- **故障注入基准**：18 张洁净图纸误报率 `0.0%`（<= 2.0%），108 项制图故障注入检出率 **100%**（`critical_missed_count == 0`）。

## 7. 深度对抗审查清单（v1.1 实战提炼）
- 覆盖现行国标与查表反查、轴向公差链极值、分流式载荷守恒与 `NU` 轻载 $F_{r,\min}$、热-黏度比 $\kappa$ 耦合、证据边界诚实度、NX 12 STEP 零片体与 3D 射线核验、工程图微观视觉反歧义及 Word→PDF/ZIP 门禁。详见 [adversarial_review_checklist.md](references/adversarial_review_checklist.md)。
