# 二级圆柱齿轮减速器课程设计一键工作台 (v1.1)

面向机械工程课程设计的开箱即用本地 Web 工作台，集成 **Mechanical Design Skills v1.1**：
- **一键课程设计工作台**：拖入任务书（`.doc / .docx / .pdf / .md / .txt / .json / .png`）或点击示例预设，自动完成计算、建模、出图、说明书生成与独立验收；
- **v1.1 红队自查与国标快检**：内置 **48 条**带教材页码来源的制图规则、**2020–2025 现行国标对照速查表**、BOM/配合/粗糙度/堆叠偏差一键快检器与 **7 大维度红队对抗自查清单**（进度自动保存浏览器本地）；
- **AI Agent 技能中心**：打包 3 套 v1.1 Skill，支持一键安装到 Codex / Antigravity，内置**分流式/非标减速器 AI 实战提示词模板**。

---

## 3 步开箱指南

1. **安装 Python 3.11+**（安装时勾选 `Add Python to PATH`）：https://www.python.org/downloads/
2. **解压本项目文件夹**，**双击运行 `启动工作台.bat`**（首次启动会自动创建 `.venv` 并安装依赖，使用清华镜像源，约 1–3 分钟）。
3. 浏览器自动打开 `http://127.0.0.1:8765`，直接点顶部的示例按钮或拖入你的任务书，点「一键生成全套课程设计」即可打包下载全套成果 ZIP。

> macOS / Linux 用户可运行：`bash start_workbench.sh`  
> PowerShell 用户可运行：`.\start_workbench.ps1`

---

## 有无 NX / AutoCAD 的模式对比

| 模式 | 需要什么软件 | 产出内容 | 耗时 |
|---|---|---|---|
| **极速预演模式 (`docs`)** | 仅需 Python（**无需任何 CAD**） | 19 模块计算库、Word/PDF/Excel 设计说明书、BOM、来源追溯表、一键 ZIP | ~5 秒 |
| **完整模式 (`nx`)** | Windows + Siemens NX 12.0 + AutoCAD 2018 | 以上全部 + NX 12 三维装配体（含原生约束与零干涉检验）+ 国标 5C 原生 `.dwg/.pdf/.png` 工程图 + 独立 10 域验收报告 | ~5 分钟 |

当未检测到 NX 12 或 AutoCAD 2018 时，界面会自动切换为 **极速预演模式 (`docs`)** 并给出友好提示。

---

## v1.1 核心升级亮点

- **分流式拓扑与 `NU` 游动支承规范**（Skill 知识沉淀）：对称双路斜齿抵消轴向力、自由浮动 vs `0/100%` 止动包络工况分离、浮动行程预算、满载/空载/90% 带张紧轻载最小径向载荷 $F_{r,\min}$。
- **轴向公差链与配磨工程**：禁对关键段沿用 `GB/T 1804-m`，给出套筒/端盖止口实测配磨公式、`Φd H7/g6` 配合与凸缘双处说明。
- **润滑黏度比 $\kappa = \nu/\nu_1$ 耦合校核**：除油温限值外，按 Walther 双对数法核算低速重载控制轴承临界温度。
- **NX 12 STEP 零片体根治**：`ShapeUpgrade_ShapeDivideClosed` 防 `CRTOBY 15110` 片体缺陷 + 转换日志三断言 + 3D STEP 射线核验外部球标。
- **2020–2025 现行国标纠偏**：内置 `GB/T 5783-2025`（全螺纹六角头螺栓）、`GB/T 5014-2017`、`GB/T 13575.1-2022`、`GB/T 10412-2025`、`GB/T 10095.1-2022`、`GB/T 283-2021`、`GB/T 13871.1-2022`、`GB/T 28575-2020`、`GB/T 15835-2011`。

---

## 安装 AI Agent 技能（Codex / Antigravity）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install_skills.ps1
```

安装完成后即可在 AI 编程助手中直接调用 `mechanical-design`、`mechanical-drafting-expert`、`mechanical-design-auditor` 三套 v1.1 Skill，也可以在工作台「AI Agent 技能中心」标签页一键复制分流式提示词。

---

## 目录结构

```text
reducer-workbench-v1.1/
├─ 启动工作台.bat                 # Windows 双击一键启动（自动建虚拟环境装依赖）
├─ start_workbench.ps1 / .sh      # PowerShell / Linux / macOS 启动脚本
├─ install_skills.ps1             # 一键安装 3 套 v1.1 Skill
├─ apps/course_design_workbench/  # FastAPI 后端与 3 标签页前端 UI
├─ core/ plugins/gearbox/ shared/ # 计算、选型、报告与建模核心模块
├─ skills/                        # 3 套 v1.1 Skill（含 48 条可执行制图规则与红队清单）
├─ training/drafting_lab/         # 国标 5C 工程图排版引擎与模板
├─ training/templates/            # CAD .dwt 国标图框模板与 TEMPLATE_SPEC.json
├─ examples/                      # 3 个可直接拖入测试的示例任务书
├─ tests/                         # 自包含冒烟测试与 48 条规则单元测试
├─ requirements.txt               # 核心轻量依赖
└─ requirements-optional.txt      # 可选 OCR / OpenCASCADE STEP 扩展依赖
```

---

## 已知局限性

1. 一键全自动流水线目前覆盖**两级展开式圆柱齿轮减速器**（直齿/斜齿、直联/前置 V 带）；**分流式、圆锥-圆柱、蜗轮蜗杆、行星齿轮**暂未内置一键脚本（分流式已沉淀完整 Skill 规范与提示词模板供 AI Agent 执行）。
2. 完整三维建模与 `.dwg` 出图依赖 Windows + Siemens NX 12.0 + AutoCAD 2018；无 CAD 环境仍可完整运行计算、Word/PDF/Excel 说明书、国标快检与红队自查。
3. 工程交付前请务必结合本工作台的「红队对抗自查清单」及指导教师要求做最终人工审校。

---

## 上传到 GitHub 的 4 条命令

```bash
cd reducer-workbench-v1.1
git init
git add .
git commit -m "feat: Reducer Course-Design Workbench v1.1"
git branch -M main
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main
```

---

## License

MIT License — 详见 [LICENSE](LICENSE)。
