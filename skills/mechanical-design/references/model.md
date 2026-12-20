# 三维开发回归
- 入口为 engine.solve。先按取整齿数重算转速、扭矩和寿命，若孔径触及齿根则用轴段直径重新筛模数与齿数。正壁厚只是几何下限，不能代替键槽剩余壁厚或疲劳复核。
- mesh.py 使用 X 轴向，solid.py 和 NX 使用 Z 轴向。统一从 cad_spec 读取法向模数、相反旋向、齿宽中面和轴距。无变位，法向压力角 20°。分度圆处每侧减薄角为端面总侧隙除以四倍分度圆半径。根部为径向近似，没有刀具过渡曲线。STEP 用七个斜齿截面放样，回读 NX 为导入实体，参数变更需重新生成。
- 检查同轴段长度、轴肩、轴承宽度与中心坐标，轴承在 NX 中以中心减半宽作为起点。箱体半壳须各一个实体。箱体、端盖、轴伸为概念结构，未细化挡圈、螺栓孔、密封、油路和键槽。端盖孔径试取轴承内径加 2 mm，外廓与 M18、图样尚须核对。
- 核对 cad/assembly_placements.json。独立 NX 进程全加载组件并核对路径，按实体逐对检查不同组件。clear、contact、overlap 和 unknown 分别表示分离、面边接触、实体重叠和不确定。静态无重叠仍须查承载接触、热伸长、旋转相位、安装路径和加工余量。遇到零侧隙重叠保留失败样件，优先核对相位、精度与齿厚。不得自动调大侧隙来通过检查。
- 运行 .venv/Scripts/python evaluation/model_sweep.py，核查独立齿轮网格拓扑、孔径、外径、宽度、旋向及中心距。开发集和独立评测分开。
- **NX 12 STEP 导入周期面片体缺陷（`CRTOBY 15110`）根治**：在 OCCT 中对带头下颈部/圆角/过渡锥周期面的紧固件或复杂回转体切削螺旋螺纹前，先调用 `ShapeUpgrade_ShapeDivideClosed`（`SetNbSplitPoints(1)`，避开螺纹与导向倒角区）切分闭合周期面，再按 `write.step.assembly=0` 与 `STEPControl_AsIs` 导出；NX STEP 转换日志必须同时断言 `processed without problems : 1`、`with problems output as sheets : 0`、`not processed : 0`，并回读验证实体数 `len(solids) == 1`、体积相对误差 `< 1e-4` 及内外螺纹轴向相位一致。
- **拆分型轴承 BOM 件数与 NX 实例数对账**：如 `NU` 圆柱滚子轴承在装配体中拆分为内圈与外圈/滚子两个独立实例时，必须在对账记录中显式满足 `N_nx_instances = N_bom_qty + N_split_bearings`，防止误判漏件或多件。
- **单一事实源与诚实证据边界**：计算库（`design_spec.json`）、NX 装配、AutoCAD DXFOUT、DOCX/PDF 说明书及 ZIP 清单必须通过 SHA-256 绑定；验算报告严格区分二维端面齿廓采样、三维静态位姿干涉、轴向浮动位姿检查与轴向套筒通道检查，不得混同夸大。
