# SUBMISSION.md

## 好任务

本 Skill 面向科研图片的**文字修正与中英双语排版**任务：在不重画图形的前提下，按照输入给定的准确文本、中英对照表、目标语言版本与字体要求，修正科研图中的拼写错误、单位/符号遗漏或不规范写法，处理长标签的换行、字号与位置，并生成中文、英文或中英双语版本。

- **适用对象与场景**：期刊论文图、科研报告图、课题汇报图等已经成图、只需修改局部文字标签的科研图片；典型问题包括 `CO2 → CO₂`、`umol → μmol`、`m-2 s-1 → m⁻²·s⁻¹`、`C → °C`、标签由短变长、以及中文/英文/中英双语成图。
- **典型输入**：原图、目标标签及其位置或对应对象说明、准确的替换文字或已确认的中英对照表、目标输出语言版本（`zh` / `en` / `bilingual`）、字体/格式要求，以及运行环境的 `output_contract`（`/input/case.json` 与 `task.md`）。
- **期望产出**：按目标语言版本更新文字后的图片（只生成被要求的语言版本）、逐标签核对结果（如 `label_check.json`）、以及包含 `case_id` 并满足 `output_contract` 的 `/app/output/result.json`。
- **明确不处理**：不自行决定科学术语翻译；不为了缩短文字删除科学限定语；不改写数据、曲线、坐标轴、图例、箭头、颜色等非目标内容；不把要求英文的图稿因为中文提示词而改成中文；不在缺少原图、准确文本或对照表时编造内容，而是如实记录 `blocked` / `partial` 与原因。

这个任务值得做，是因为科研图改字既要求“逐字符准确”（上下标、单位、希腊字母、正负号都容易错），又要求“版面可读且不遮挡图形”，还要求严格区分语言版本与非目标图形保持不变。把这些判断规则和操作步骤固化成可复用 Skill，可以减少改字引入的新错误，并让不同案例（错字、符号、长标签、双语）都能按同一流程处理。

## 好作品

本 Skill 包以 `SKILL.md` 为入口，配合参考文档与 6 个可独立调用的 Python 脚本分工：

- **`SKILL.md`**：定义硬性规则与六步工作流——读取输入合同 → 核对文字/符号/语言版本 → 规划换行/字号/位置/字体 → 局部改图（确定性合成优先，生图模型编辑作为补充）→ 逐字验收与修复闭环 → 生成规范交付物。文档强调从 `/input/case.json` 的 `output_contract` 动态读取输出要求，不硬编码隐藏案例字段。
- **`references/case-contract.md`**：说明 `case.json` 常见字段别名、`output_contract` 形态与 `result.json` 装配规则，以及缺失信息时的降级策略。
- **`references/typography-rules.md`**：整理科学符号与单位易错表、英文/中文换行规则、中英双语块排版参数、字体回退顺序和最终视觉核对清单。
- **`references/edit-prompts.md`**：提供只改指定标签的生图/图像编辑提示词模板（英文、中文、双语、修复模板）与不可变内容约束。
- **`references/examples.md`**：给出从输入、布局规划、局部合成、标签核对到 `result.json` 的完整调用示例与 JSON 片段。
- **`scripts/intake_case.py`**：仅用标准库读取并规范化 `case.json`，尽量识别 `case_id`、目标语言、原图、标签（原文/正确文本/中英对照/位置/字体）和 `output_contract`，输出 `input_brief.json` 并列出警告；图像尺寸可读时自动把归一化 `xyxy` bbox 转为像素坐标，并保留 `bbox_transformations` 审计记录。
- **`scripts/plan_layout.py`**：基于字符类别的 em 宽度估算，尝试不同字号并做动态规划换行，输出每个标签的 `chosen_font_px`、`fits`、`action`（`keep` / `shrink` / `expand_or_move`）以及每个语言块的行数与宽高；中英文分别遵循词边界/汉字边界和不可拆分科学单元规则。
- **`scripts/analyze_layout.py`**：使用 Pillow + NumPy 在标签框四方向扫描新增区域，以局部背景色差和其他标签框为约束，输出安全扩展量、推荐/备选 bbox、碰撞像素比例和警告，并生成供 `plan_layout.py` 重规划的 `layout_input_expanded.json`；只建议扩展，不替 AI 做语义判断。
- **`scripts/composite_labels.py`**：在给定 bbox 内清除旧文字并绘制准确 Unicode 文本，bbox 外像素保持不变；支持自动采样文字色、对齐、从 `layout_plan.json` 直接读取布局并继承字体要求；同一标签各行按统一比例缩放并同时约束真实总宽高，保持中英文字号关系，最小字号仍溢出时返回 2；旋转只作用于文字层且不扩大修改框；背景支持纯色、四边界插值、局部 Laplace 扩散及智能 `auto` 选择，高对比图形交界处自动保守填色；支持常见字体族的粗体/斜体变体和 `fontTools` 逐字符回退；`--summary-out` 记录 `fits`、`overflow`、`scale_factor`、实际字体与 `all_passed`。
- **`scripts/ocr_labels.py`**：可选调用 Tesseract 对最终图片逐标签裁剪、放大并生成原始转写与 `ocr_report.json`；仅在所需中英文语言包齐全时运行，不自动纠错，缺语言包或识别失败时明确返回不可用，仍要求视觉复核。
- **`scripts/check_labels.py`**：将实际渲染文字与 `input_brief.json` 逐标签、逐语言比较（Unicode NFC，忽略换行造成的空白差异），检查缺失语言、多余语言、旧错字残留与必需科学符号，并兼容把双语写成单个合并字符串的转写格式；输出 `label_check.json` 并以退出码区分通过/失败。
- **`scripts/verify_preservation.py`**：使用 Pillow + NumPy 比较原图与改后图在目标 bbox 外的像素变化比例，辅助验证非目标图形保持不变。
- **`scripts/make_result.py`**：从 `output_contract` 识别必需字段与输出文件，合并调用者字段并检查缺失项；JSON Schema 仅将 `required` 数组视为必填，递归校验嵌套必填字段和常见类型；`--require-verification` 对标签、框外像素和合成摘要实施硬门控，失败时状态改为 `failed` 并返回 4。

**调用与复用方式**：在新案例中，AI 只需读取 `SKILL.md`，按第 1–6 步依次运行 `intake_case.py`、`plan_layout.py`；有溢出/碰撞风险时运行 `analyze_layout.py` 并重规划；随后运行 `composite_labels.py`（或使用环境提供的生图/编辑工具并套用 `edit-prompts.md` 模板）；可选以 `ocr_labels.py` 预填转写，再经视觉复核运行 `check_labels.py`、`verify_preservation.py`、`make_result.py`。所有脚本都可从命令行独立运行，输入输出均为 JSON/图片文件，不依赖固定案例路径；隐藏案例字段不同可由 `intake_case.py` 的别名识别和 AI 对原始 `case.json` 的人工核对共同兜底。

## 好效果

本会话未能从平台取得官方公共测试数据（题目关联的 Wenyon 数据集需要本会话未注入的 Vouch 凭证），因此**未使用官方隐藏或公开案例运行验证，也未调用平台生图模型**。以下只记录使用自备合成样例实际做过的检查：

1. **合成双语样例（`G04-TEST-01`）**：自建 640×380 像素的曲线图，包含 3 个目标标签，覆盖拼写错误与度数符号（`Tempreature (C)` → `温度（°C）` / `Temperature (°C)`）、化学式下标与单位（`CO2 concentration (umol m-2 s-1)` → `CO₂ 浓度（μmol·m⁻²·s⁻¹）` / `CO₂ concentration (μmol·m⁻²·s⁻¹)`）以及中英双语短标签（`时间（h）` / `Time (h)`），并设置 `output_contract` 要求 `figure_bilingual.png`、`label_check.json` 及 6 个 `result.json` 字段。
   - `intake_case.py` 正确识别 `case_id`、`target_language=bilingual`、3 个标签的原文/正确文本/中英对照/bbox/字体与输出合同，无警告。
   - `plan_layout.py` 在 40 px、45 px、30 px 高的原标签框内分别给出 15 px、17 px、11 px 的估算字号；`composite_labels.py` 再按真实字形统一缩放为 12.20/10.37 px、14.19/12.06 px、7.58/6.44 px（中文/英文），保持各标签内部比例并避免裁切；对 60×14 px 的极端窄框样例正确输出 `fits=false`、`action=expand_or_move` 与所需空间警告。
   - `composite_labels.py` 只在 3 个目标 bbox 内修改图片；首次测试发现 Arial 与微软雅黑缺少 `₂`、`⁻` 字形导致方框，加入逐字符字体回退（回退到 DejaVu Sans）后重新生成并人工查看图片：中文、英文、上下标与单位均完整显示，无方框，原曲线与红点未被改动。
   - `verify_preservation.py` 对最终回归图报告：尺寸一致；目标框外 207,600 像素中变化 0 像素（0.0%），目标框内 4,275 像素发生变化（12.0%），判定通过。
   - `check_labels.py` 对逐字转写的正确版本报告 3/3 通过（退出码 0）；对故意写错 `CO2`、`umol m-2 s-1`、缺失英文行的版本报告 1 通过 / 2 失败（退出码 2），并给出首个差异字符、缺失符号列表、旧错字残留与缺失语言诊断。
   - 后续补充验证：`composite_labels.py` 能按 `Arial 8 pt` 与 `{"family":"Arial"}` 解析到实际字体文件，并保持逐字符回退；`check_labels.py` 对把中英文写成一个合并字符串的转写版本报告 3/3 通过（退出码 0），且仍能检出写错旧文本的版本（退出码 2）；`intake_case.py` 能将 0–1 归一化 bbox 自动转换为像素坐标并保留转换记录；`find_font_by_name` 对 Arial、Times New Roman、SimSun 解析到对应字体文件，对不存在的 Noto Sans CJK SC 在 Windows 上回退到微软雅黑。
   - `make_result.py` 按合同生成 `result.json`，包含 `case_id`、`language`、`output_images`、`label_check`、`status`、`notes`，未报告缺失字段或缺失输出文件。
2. **另一种字段结构的合成样例（`ALT-1`）**：使用 `id`、嵌套 `requirements.output_language` 对象、`target_labels` 映射、`box` 对象和 `result_schema`；`intake_case.py` 识别为 `zh` 并解析出标签与 bbox。`make_result.py` 在缺少图片时正确报告 `output_image` 缺失、`figure_zh.png` 缺失，`--strict` 返回退出码 3，说明缺失检测有效。
3. **像素感知扩展与重规划（`EXPAND-1`）**：初始 140×40 px 标签框在 18 px 最小字号下需要约 129.78×65.25 px，`plan_layout.py` 报告 `fits=false`；`analyze_layout.py` 推荐向上/向下各扩展 17 px 至 `[250,13,390,87]`，新增区域非背景像素比例为 0、`fits_required=true`；以生成的扩展输入重跑后 `fits=true`，最终选择 19 px。另一个靠近曲线和其他文字的受阻样例未得到满足所需宽高的安全框，正确保留人工移位/缩字警告。
4. **背景与字体变体**：在平滑渐变背景上，`auto` 选择四边界插值，标签框上下边缘相对原背景的平均绝对误差为 0.300，纯色填充为 7.238，插值后视觉未见明显矩形补丁。显式 Laplace 扩散路径也已实际运行；高对比曲线附近 `auto` 会保守填色以避免颜色渗入。Arial 的 `bold`、`italic`、`bold+italic` 分别实际加载 `arialbd.ttf`、`ariali.ttf`、`arialbi.ttf`。
5. **真实 Tesseract OCR 检查**：本机 Tesseract 5.4.0 仅有 `eng`，没有中文语言包。对两个英文合成标签运行 `ocr_labels.py` 均成功返回原始转写；随后 `check_labels.py` 判定 `Time (h)` 通过，但 `Temperature (°C)` 的度数符号被误识别，1/2 通过、退出码 2，证明核对能发现 OCR 科学符号错误。对双语样例，脚本因缺 `chi_sim`/`chi_tra` 返回 `unavailable`、退出码 3，未用英文 OCR 冒充双语转写。
6. **旋转、统一缩字、坐标、Schema 与硬门控**：45° 旋转样例的请求框和实际修改框均为 `[70,30,170,70]`，框外像素变化为 0；20/17 px 的中英文行统一缩放为 16.86/14.33 px，保持比例；极小框在最小字号下仍溢出时返回 2。归一化 bbox 自动转换为 `[70,42,390,82]`。JSON Schema 样例仅将显式 `required=['case_id']` 视为必填，可选属性不再误报，嵌套必填缺失和类型错误均能检出。完整通过报告允许 `status=success`；故意使用错误标签报告时，`--require-verification` 将状态改为 `failed` 并返回 4。

最终统一回归共执行 28 项命令/断言，所有退出码与断言均符合预期，0 项意外失败；其中故意错误标签、不可解决溢出、OCR 符号错误、缺中文 OCR 语言包和缺结果文件的检查按预期返回非零退出码。

**仍会失败或有局限的情况**：

- 尚未在实际平台的隐藏案例、真实生图模型和其运行字体环境中验证；生图模型的局部编辑漂移、字体可用性与最终视觉效果只能在平台测试时确认。
- 背景插值/扩散只能近似恢复被旧文字覆盖的区域；高对比曲线或文字穿过标签框时，`auto` 会保守填色，仍可能有矩形痕迹。显式扩散也可能产生模糊，复杂线条背景仍需生图模型 mask 修补与视觉复核。
- `plan_layout.py` 的宽度为字符类别 em 估算而非真实字体度量；`analyze_layout.py` 使用局部背景色差阈值，不能保证识别所有语义对象。推荐扩展、最终换行和遮挡情况仍需按 `SKILL.md` 视觉检查。
- OCR 仍是易错的辅助转写；本地实测已出现度数符号误识别，中文和上下标依赖语言包与图像质量。`check_labels.py` 核对转写文本与输入是否一致，不能单独证明视觉渲染无误。
- 粗体/斜体文件映射覆盖常见字体族；不存在相应变体的字体族会回退，实际字体以合成摘要为准，自定义字体的视觉效果仍需检查。
- `make_result.py` 只能自动推断常见字段名；若隐藏案例的 `output_contract` 使用非常规字段结构，AI 需要按 `references/case-contract.md` 手工提供 `--fields` 并在交付前确认全部必需字段。
- `GITHUB_URL.txt` 指向公开仓库 https://github.com/yangpei401-commits/scientific-figure-text-fix-bilingual （第二行注明入口文件 `SKILL.md`）；评审无需登录即可打开。
