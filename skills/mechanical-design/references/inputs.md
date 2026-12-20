# 运行约定
使用项目虚拟环境 Python 3.13。依赖见 requirements.txt 及 requirements-model.txt。

    .venv/Scripts/python skills/mechanical-design/scripts/run.py examples/mesh02.json generated/my-run --mode nx
    .venv/Scripts/python skills/mechanical-design/scripts/run.py evaluation/dev.json generated/my-dev --workers 3 --retries 1

独立调用时把项目 skills/mechanical-design/scripts 加入 sys.path，使用 engine.solve(inputs) 和 engine.audit(store, limits)。不依赖网页服务。nx 串行，docs 和 calc 可用多进程。原参数、程序和产物校验和均相同才续跑，失败重试上限 3，旧版本在输出根目录 .history。每个输出目录只允许一个写进程。状态见 batch.json。退出码 0 只表示全部进入复核。

JSON 支持单任务或数组，参考 examples/course.json。id 为独立目录名，inputs 必含 belt_force_N、belt_speed_ms、drum_diameter_mm、service_life_h、gear_type、pinion_material、gear_material、shaft_material。斜齿 helical 还需初始 helix_angle_deg，直齿 spur 取 0。替代单位键为 belt_force_kN、belt_speed_mmin、drum_diameter_m、service_life_d。backlash_mm 表示一对齿轮的端面圆周侧隙，未给时仅作零侧隙理论模型。不要照抄试验值。

ratios 为候选高速级传动比数组，null 表示插件初分配。limits 支持 speed_error_pct、center_sum_mm、motor_kW 上限。chapters 接受 core/report_engine/extractors.py 中的章节 ID 数组。仅支持章节选择，学校专用版式须另核。Excel 首行 id 加 inputs 内字段，逐行读取活动工作表，公式须有缓存结果。文件夹非递归读取 JSON、XLSX、TXT、DOCX 和有文本层的 PDF。任务书可附同名 .profile.json 写明 id、inputs 和限制，冲突阻塞。只自动提取带明确单位的常见中文字段，材料需在配置中注明。扫描件及多方案表格需另行复核。
