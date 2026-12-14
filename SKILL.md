---
name: scientific-figure-text-fix-bilingual
description: 科研图片文字修正与中英双语排版 Skill。按输入给定的准确文本、中英对照表和目标语言版本（中文、英文或中英双语）修正科研图中的标签、数字、单位与科学符号，并完成换行、字号、位置与字体排版，同时保持非目标图形与指示关系不变。适用于文字纠错、符号/单位补全、长标签适配、中/英/双语成图任务。
---

# 科研图片文字修正与中英双语排版

本 Skill 把“核对准确文字 → 规划语言与排版 → 局部改图 → 逐字验收 → 生成规范结果”整理成可执行流程。目标不是重画科研图，而是在**只改目标文字标签**的前提下，使文字准确、完整、语言版本正确、清晰可读。

## 0. 硬性规则（任何情况下都不得违反）

1. **只使用输入给定的准确文本**：不自行翻译、不改写、不缩写、不删除科学限定语（如温度、浓度、样本量、误差定义、单位、条件短语）。中英对照必须以输入的对照表为准。
2. **严格服从目标语言版本**：`zh` 只保留中文版本；`en` 只保留英文版本；`bilingual` 同时渲染给定中文和英文。输入提示词是中文，并不代表图稿要改成中文。不要额外生成未要求的语言版本。
3. **非目标内容保持原样**：除目标标签所在区域外，坐标轴、刻度、曲线、柱、数据点、误差棒、颜色、图例、箭头、比例尺、面板编号、背景、边距、长宽比和分辨率都应保持不变。
4. **逐字准确**：直接复制输入中的字符串，保留上标/下标、希腊字母、单位点乘、正负号、度数符号、连字符与括号。不要凭记忆重打，不要用自动纠错改掉科学符号（例如不要把 `CO₂` 改回 `CO2`）。
5. **不编造**：输入缺目标图、缺准确替换文字、缺双语对照或缺 `output_contract` 时，在 `result.json` 中如实记录 `blocked` / `partial` 和缺失项，不臆造文本、翻译、指标或完成状态。
6. **交付真实文件**：最终必须实际生成更新后的图片、标签核对结果和符合 `output_contract` 的 `/app/output/result.json`；不能只给建议或提示词。

## 1. 定位 Skill 资源并读取输入合同

先定位本 Skill 包目录（脚本与参考文档所在目录）：

```bash
# 常见位置：/skills/weekly-skill；提交目录：/app/submission
for d in /skills/weekly-skill /app/submission; do
  [ -f "$d/scripts/intake_case.py" ] && SKILL_DIR="$d" && break
done
```

若仍找不到，用 `find /skills /app/submission -name intake_case.py` 定位，并把其上级目录作为 `$SKILL_DIR`。

> 命令约定：下文统一写 `python`；若运行环境中只有 `python3`，请把命令中的 `python` 替换为 `python3`。脚本只依赖 Python 3 标准库（`composite_labels.py` 另需 Pillow，`verify_preservation.py` 另需 Pillow + NumPy）。

### 1.1 完整读取输入

1. 读取 `/input/case.json`（这是本案例的权威输入）。若不存在，列出 `/input` 并读取其中的 JSON 文件。
2. 读取 `/input/task.md`（若存在），提取案例特有的补充要求。
3. 检查可用工具与环境资源：读取 `environment/resources.yaml`（可能在 `/input/environment/`、`/app/environment/`、`/environment/` 或 `/app/work/environment/`），并检查系统提示/工具列表中名称或描述含 `image`、`generate`、`edit`、`inpaint`、`paint`、`生图`、`图像编辑` 的工具。记录：工具名、参数 schema、是否支持原图/参考图/mask、模型限制，以及本地是否可用 Pillow 与所需字体。
4. 列出 `/input` 下所有文件，确认原图路径。

### 1.2 生成规范化输入摘要

优先运行自带脚本（只用标准库）：

```bash
mkdir -p /app/work /app/output
python "$SKILL_DIR/scripts/intake_case.py" \
  --case /input/case.json --input-dir /input \
  --out /app/work/input_brief.json
```

脚本会尽量识别 `case_id`、目标语言、原图路径、目标标签列表（原文/正确文本/中文/英文/位置/字体）、`output_contract`，并把识别不到的内容写入 `warnings`。检测到 0–1 归一化 `xyxy` bbox 且能读取原图尺寸时，会自动转换为像素坐标，并在 `bbox_transformations` 中保留原始 bbox、图像尺寸和转换结果；尺寸不可读时只警告，不猜测。**脚本只是辅助**：无论脚本结果如何，都要亲自查看 `/input/case.json` 的原始键和值，尤其是 `output_contract`。

需要了解字段别名与合同解读规则时，读取 `$SKILL_DIR/references/case-contract.md`。

### 1.3 必须确认的事项

在动手改图前，在 `/app/work/input_brief.json`（或 `/app/work/plan_notes.md`）中明确写出：

- `case_id`；
- 目标语言版本：`zh` / `en` / `bilingual`；
- 原图文件路径、尺寸与格式；
- 每个目标标签：`id`、所在位置/对应对象、原文、准确替换文本（及中文/英文对照）、字体/颜色要求；
- `output_contract` 要求的全部输出文件路径和 `result.json` 字段；
- 可用的生图/图像编辑工具、调用方式与限制（从 `resources.yaml`、系统提示或工具列表确认）；本案例采用第 4 节方案 A/B/C 中的哪条路径及理由；
- 缺失或互相冲突的信息（若有）。

若输入冲突，优先级为：`case.json` 的 `output_contract` 与明确字段 > `task.md` 补充说明 > 本 Skill 的默认排版规则。无法从输入确定的科学文本不得猜测。

## 2. 核对文字、符号与语言版本

在 `/app/work/text_plan.json` 中建立逐标签的“最终文本清单”，每个标签至少包含：

```json
{
  "id": "L1",
  "original": "输入的旧文字",
  "zh": "给定中文（如适用）",
  "en": "给定英文（如适用）",
  "rendered": {"zh": "最终中文", "en": "最终英文"},
  "font": "输入要求的字体（如未指定写 default）",
  "notes": "保留的限定语或符号说明"
}
```

执行以下核对：

1. **逐码位复制**：从 `case.json` 复制字符串，不从图片 OCR 结果反推正确文本；OCR/视觉识别只用于定位旧标签。
2. **语言版本过滤**：
   - `zh`：最终文本只取给定中文；若某标签只给了英文，先检查是否另有中文对照，不能自行翻译；仍缺失则标记 `blocked` 并在结果中说明。
   - `en`：最终文本只取给定英文；即使任务用中文提问也不得改成中文。
   - `bilingual`：每个目标标签同时包含给定中文与给定英文，二者都不省略；默认中文在上、英文在下（若输入明确指定顺序则服从输入）。
3. **科学符号核对**：对照 `$SKILL_DIR/references/typography-rules.md` 检查单位、上下标、希腊字母、正负号、乘号、减号、度数符号、中圆点、范围连接号等是否与输入一致；输入给什么就渲染什么，不做“自作主张的规范化”。
4. **完整性**：长标签必须完整保留所有限定语；只能通过换行、缩小字号或调整位置解决拥挤，不得删词或缩写。
5. **禁止残留**：最终图中不得残留旧错字、旧单位或未要求的语言文本（除非它本来就是非目标标签）。

## 3. 规划换行、字号、位置与字体

### 3.1 视觉定位与测量

打开原图（至少检查全图和每个标签的裁剪放大图），记录：

- 每个目标标签的像素包围盒 `[x0, y0, x1, y1]`（若 `case.json` 已给位置/框，优先使用并核对）；
- 原标签的字号（像素高度）、字体风格（衬线/无衬线）、粗细、颜色、对齐方式、旋转角度；
- 标签周围可用于扩展的空白方向，以及必须避开的图形元素（曲线、数据点、箭头、图例、坐标轴、误差棒等）；
- 需要保持不变的参考区域。

### 3.2 生成排版方案

把每个标签的可用框和最终文本写入 `/app/work/layout_input.json`（可为每个标签指定 `bbox`/`base_font_px`/`min_font_px`/`align`/`valign`，`align` 取原标签的对齐方式 `left`/`center`/`right`），然后运行：

```bash
python "$SKILL_DIR/scripts/plan_layout.py" \
  --brief /app/work/input_brief.json \
  --layout-input /app/work/layout_input.json \
  --out /app/work/layout_plan.json
```

（也可用 `--text "..." --language bilingual --width 260 --height 96 --base-font 22` 单标签试算。默认双语顺序为中文在上、英文在下；若输入明确要求相反顺序，可加 `--bilingual-order en,zh`。）

若任一标签 `fits=false`、`action=expand_or_move`，或视觉检查发现扩展会碰到图形，运行像素感知分析（Pillow + NumPy）：

```bash
python "$SKILL_DIR/scripts/analyze_layout.py" \
  --image /input/original.png \
  --plan /app/work/layout_plan.json \
  --out /app/work/layout_analysis.json \
  --layout-input-out /app/work/layout_input_expanded.json
python "$SKILL_DIR/scripts/plan_layout.py" \
  --brief /app/work/input_brief.json \
  --layout-input /app/work/layout_input_expanded.json \
  --out /app/work/layout_plan.json
```

`analyze_layout.py` 沿四个方向逐步扫描新增像素，避开非背景图形和其他标签框，输出各方向安全扩展量、推荐 bbox、碰撞/墨水像素比例与备选方案。只采用 `fits_required=true` 且视觉复核安全的推荐框；若仍不满足，按警告移位或缩字，不得强行覆盖图形。分析假设原 bbox 已完整包围旧标签；归一化坐标须先转像素。该分析是保守的像素启发式，不替代视觉判断。

排版判断规则：

- **先扩展后缩字**：若标签周围有安全空白，可沿空白方向适度扩大文字框；否则在框内均匀缩小字号。不要为了保持原字号而遮挡图形。
- **字号层级**：尽量匹配原标签字号；多标签需要缩小时保持相对层级（标题 > 轴标题 > 注释），同一组标签尽量统一字号。低于原字号约 60% 或低于 12 px（300 dpi 图）时优先考虑移入邻近空白并保持清晰。
- **英文换行**：只在空格/词组边界换行；不得拆开数字、单位、化学式、数学表达式和科学符号（如 `25 °C`、`3.5 × 10⁴`、`CO₂`、`μmol·m⁻²·s⁻¹`、`p < 0.05`、`n = 3`）。避免单字成行，尽量均衡各行长度。
- **中文换行**：可在汉字间换行，但不得拆开数字、单位、公式和英文术语；行首不放 `，。、；：）》】` 等标点，行尾不放 `（《【` 等开括号。
- **双语排版**：每个标签的中文和英文作为同一标签块上下排列，使用相同对齐锚点；次要语言字号约为主要的 85%–90%，行距约 1.2–1.35 倍；两块之间保持约 0.2–0.3 倍字号间距。中英文都要完整，不允许只保留其中一种。
- **位置**：优先在旧标签原锚点（居中/左对齐/右对齐、基线）替换；新文字块与图形、其他文字之间保留至少 4–8 px（300 dpi）安全间距；必要时只移动该标签到邻近空白，不能改变箭头所指对象或图例对应关系。除非输入允许，不要新增指示线。
- **字体**：使用输入指定的字体（若给出字体文件路径则直接加载；若给出字体名/字体族，`composite_labels.py` 会按常见字体目录与 matplotlib 字体库解析，例如 Arial、Times New Roman、SimSun、SimHei、Microsoft YaHei、Noto Sans CJK SC 等）。`bold`、`italic`、`weight`、`style` 会映射到 Arial、Times、Calibri、Verdana、Segoe UI、微软雅黑等相应粗体/斜体/粗斜体文件；不可用变体回退时在摘要和结果说明中记录。未指定时匹配原图风格：无衬线英文用 Arial/Helvetica/DejaVu Sans，中文用 Noto Sans CJK SC / 思源黑体，衬线用 Times/DejaVu Serif + Noto Serif CJK SC / 思源宋体。渲染前确认字体覆盖 `₂ ₃ ⁻ ¹ ² ³ ° μ × ± − · Δ α β θ ≥ ≤ ≈ Å` 等字符，避免出现方框（tofu）；若指定字体缺失，使用最接近的可用字体并在 `result.json` 的 `notes` 中记录实际字体。字体回退与符号细则见 `$SKILL_DIR/references/typography-rules.md`。

## 4. 执行局部改图

总原则：**最小改动 + 非目标区域像素级保持**。先按第 1 步确认的工具选择路径：
- 环境提供支持原图/参考图或 mask 的生图/图像编辑工具时，**调用该工具**对目标标签 bbox 做局部编辑（复杂背景修补优先用它），再用 `composite_labels.py` 或视觉核对保证文字逐字准确；
- 背景简单且 Pillow 与合适字体可用时，直接用方案 A 做确定性合成，bbox 外像素与原文零漂移；
- Pillow/字体不可用、字体风格无法匹配，或生图工具效果更好时，用方案 B，并在生成后将 bbox 外区域还原为原图像素（尺寸/对齐一致时）以保持非目标图形不变；
- 两者结合用方案 C。无论选哪条路径，最终都必须实际生成输出图片并完成第 5 节核对。

### 方案 A：确定性局部合成（推荐，环境有 Pillow 与可用字体时）

1. 仅清除目标标签原像素所在的小区域，不触碰区域外像素。`background` 支持：
   - `solid` / 显式 RGB：均匀背景使用四周采样中位数或指定颜色；
   - `gradient`：从四边界插值，适合平滑渐变；
   - `inpaint`：仅在 bbox 内做 Laplace 扩散修补，适合较复杂低对比背景，大幅区域自动降采样求解；
   - `auto`：均匀背景纯色填充，平滑低对比背景四边界插值，中等复杂低对比背景扩散；高对比曲线/文字交界处保守使用纯色，避免颜色渗入标签；
   - `transparent`：背景已由其他工具修补时仅叠加文字。
   可用 `--background solid|gradient|inpaint|...` 统一覆盖。摘要记录选择的方法、环带统计和迭代信息。插值/扩散仍是近似，复杂线条穿过旧文字时优先生成模型 mask 修补，并检查矩形痕迹和颜色渗出。
2. 用 `$SKILL_DIR/scripts/composite_labels.py` 按 `layout_plan.json` 的换行与字号把准确 Unicode 文本绘制回原图；该脚本只修改给定 bbox 区域，其余像素原样保留。脚本会按字符逐个做字形回退（例如中文用 CJK 字体，`₂`、`⁻`、`μ` 等符号回退到覆盖该字符的字体），按 `bold`/`italic` 选择对应字体变体，并在摘要中列出实际字体、样式和裁剪风险。同一标签的全部行使用统一缩放因子，保持中英文字号比例，同时按真实字形宽高约束布局；达到最小字号仍放不下时返回退出码 2，不得直接交付。旋转只作用于文字层，不旋转背景、不扩大 bbox；旋转后文字若超出原框同样判定失败。
3. 若本地修补仍有可见矩形、模糊或背景不连续，只用生成模型修补该 bbox，再把修补后的 bbox 贴回原图（避免整图重绘漂移）；或者在修补后的图上以 `"background": "transparent"` 只叠加文字。

`composite_labels.py` 的输入补丁格式示例：

```json
{
  "patches": [
    {
      "id": "L1",
      "bbox": [120, 340, 420, 410],
      "background": "auto",
      "align": "center",
      "valign": "middle",
      "line_spacing": 1.25,
      "lines": [
        {"text": "温度 Temperature", "lang": "zh", "font_size": 24, "color": [20, 20, 20], "font_path": null}
      ]
    }
  ]
}
```

运行：

```bash
python "$SKILL_DIR/scripts/composite_labels.py" \
  --image /input/original.png \
  --plan /app/work/edit_patches.json \
  --out /app/output/figure_edited.png \
  --summary-out /app/work/composite_summary.json
```

`composite_summary.json` 的 `all_passed` 必须为 `true`，每个标签的 `fits` 也必须为 `true`。若为 `false` 或命令返回 2，读取 `overflow`、`scale_factor` 和警告，回到第 3 节扩展、移位或重排版后重新生成，不得把该图片作为成功结果交付。

### 方案 B：调用生图/图像编辑模型做局部编辑

1. 若工具支持原图 + 参考图 + mask/区域，优先只对目标标签 bbox 做编辑；生成结果再与原图按 bbox 合成，bbox 外以原图为准。
2. 若工具只支持“原图 + 提示词”的图生图/参考图编辑：
   - 把原图作为 reference/input image；
   - 明确列出只替换的标签、确切新文本（用引号逐字给出，保留上下标符号）、字号/换行/位置/字体要求；
   - 明确列出不可改变的元素（坐标轴、刻度、曲线、数据点、颜色、箭头、图例、面板编号、背景、长宽比、分辨率）；
   - 要求输出与原图同尺寸同长宽比；不要扩图、不要重排布局、不要新增文字。
3. 提示词模板与失败修复模板见 `$SKILL_DIR/references/edit-prompts.md`；按模板填入本案例的实际标签，不要笼统地说“改一下文字”。
4. 若首轮生成出现漂移（图形被重画、其他文字被改、分辨率变化），缩小编辑范围重试；优先使用 mask/裁剪局部编辑。最多每个标签做 2 轮修复，避免耗尽调用预算（参考预算：64 次模型请求、900 秒）。

### 方案 C：混合

用生成模型修补旧标签区域背景（仅 bbox），再用 `composite_labels.py` 或本地渲染叠加准确文字；或先生成整体双语图，再逐标签核对并局部补字。无论哪种方案，最终文件以逐字准确和局部保持为准。

## 5. 验收与修复闭环

对每个生成的图片版本（`zh` / `en` / `bilingual` 仅生成被要求的版本）：

1. **逐字转写核对**：放大查看每个目标标签，把图中实际可读文字按标签 id 和语言转写到 `/app/work/rendered_labels.json`，例如：

```json
{
  "labels": {
    "L1": {"zh": "温度（°C）", "en": "Temperature (°C)"},
    "L2": {"zh": "时间 / h", "en": "Time / h"}
  }
}
```

可选 OCR 预填（环境有 Tesseract 和所需语言包时）：先运行 `tesseract --list-langs` 确认 `eng`，中文还需 `chi_sim` 或 `chi_tra`，然后：

```bash
python "$SKILL_DIR/scripts/ocr_labels.py" \
  --image /app/output/figure_edited.png \
  --brief /app/work/input_brief.json \
  --plan /app/work/layout_plan.json \
  --rendered-out /app/work/rendered_labels.json \
  --report-out /app/work/ocr_report.json
```

OCR 输出是原始候选转写，不自动纠错。逐标签放大图片核对并修正**转写文件**中的识别错误；不要为了匹配 OCR 而改动输入给定的目标文本。度数符号、上下标、希腊字母和中英混排尤其容易误识别。语言包缺失、OCR 不可用或失败时改为人工转写，并在报告中说明，不能声称 OCR 已验证。

2. **运行核对脚本**：

```bash
python "$SKILL_DIR/scripts/check_labels.py" \
  --brief /app/work/input_brief.json \
  --rendered /app/work/rendered_labels.json \
  --out /app/output/label_check.json
```

脚本逐标签比较 Unicode 文本（忽略换行和多余空白），检查语言完整性、旧错字残留、必需科学符号是否保留。发现不一致时，修正对应标签并重新生成；直到全部通过，或在 `label_check.json` 中如实记录失败项。

3. **非目标区域保持核对**（环境有 Pillow + NumPy 时运行）：

```bash
python "$SKILL_DIR/scripts/verify_preservation.py" \
  --original /input/original.png --edited /app/output/figure_edited.png \
  --boxes /app/work/edit_boxes.json --out /app/work/preservation_report.json
```

`edit_boxes.json` 为 `{"boxes": [[x0,y0,x1,y1], ...]}`。报告会给出目标框外的像素变化比例；若差异明显，检查是否改动了非目标图形或输出尺寸，必要时回退为局部合成。

4. **人工视觉检查清单**（逐项确认）：
   - 每个目标标签的文字、数字、单位、上下标、希腊字母、正负号、度数符号与输入完全一致；
   - 语言版本正确：无多余语言、无旧错字、无旧单位残留；
   - 无缺字、重复字、方框字（tofu）、截断或溢出；
   - 文字未重叠、未拥挤、未遮挡曲线/数据点/箭头/图例/坐标轴；
   - 换行位置合理，中英文对齐一致，字号层级清楚；
   - 非目标标签、图形结构、颜色、指示关系、图例与面板编号保持不变；
   - 图片尺寸、长宽比、格式符合输入或 `output_contract`；
   - 输出只包含被要求的语言版本文件。

## 6. 生成交付物

1. 按 `output_contract` 指定的路径和文件名保存图片与核对结果；若合同未指定文件名，使用能明确体现 `case_id` 与语言版本的文件名，并写入 `/app/output/`。
2. 生成 `/app/output/result.json`：必须包含 `case_id`，并包含 `output_contract` 规定的全部字段。先用 `references/case-contract.md` 的方法确认字段；可用脚本合并与检查：

```bash
python "$SKILL_DIR/scripts/make_result.py" \
  --brief /app/work/input_brief.json \
  --output-dir /app/output \
  --fields /app/work/result_fields.json \
  --status success \
  --notes "已按输入文本完成修正并核对" \
  --require-verification \
  --label-check /app/output/label_check.json \
  --preservation-report /app/work/preservation_report.json \
  --composite-report /app/work/composite_summary.json \
  --strict \
  --out /app/output/result.json
```

其中 `/app/work/result_fields.json` 是 Agent 根据 `output_contract` 填写的结果字段；脚本确保 `case_id` 存在、列出缺失字段，并自动补全可从输出目录确认的文件列表。**若 `output_contract` 明确规定了 `result.json` 的 schema、字段类型或嵌套结构，以合同为准先构造完整对象**；`make_result.py` 的自动补全只作兜底，不得覆盖或省略合同字段。JSON Schema 中只有 `required` 数组声明的字段为必填，`properties` 中的可选属性不会被误判为必填；脚本递归检查嵌套必填字段和常见类型。`--require-verification` 要求标签核对、框外像素保持和合成摘要全部通过，失败时结果状态改为 `failed` 并返回退出码 4；缺字段、缺文件或 Schema 校验失败时 `--strict` 返回退出码 3。无法确定的值写 `null` 或 `not_available` 并说明原因，不得编造。
3. 最后检查：`result.json` 为合法 JSON；合同要求的文件都存在；输出不含账号、密码、令牌或 API Key；若某步骤失败，在 `result.json` 的 `status` / `notes` 中如实写明。

## 7. 参考资源

- `references/case-contract.md`：`case.json` 与 `output_contract` 的通用解读方法、字段别名、`result.json` 装配规则。
- `references/typography-rules.md`：科学符号、单位、字体回退、中英文换行与双语排版细则。
- `references/edit-prompts.md`：生图/图像编辑提示词模板、局部修补与修复提示词。
- `references/examples.md`：端到端调用示例与 JSON 片段。
- `scripts/intake_case.py`：读取并规范化输入。
- `scripts/plan_layout.py`：估算文本宽度、选择字号与换行方案。
- `scripts/analyze_layout.py`：像素感知的安全扩展、碰撞检查与重规划输入（需 Pillow + NumPy）。
- `scripts/composite_labels.py`：局部文字合成、字体变体、背景插值/扩散修补（需 Pillow，NumPy 可选）。
- `scripts/ocr_labels.py`：可选 Tesseract 原始转写，不自动纠错（需 OCR 语言包）。
- `scripts/check_labels.py`：逐标签核对文字与语言版本。
- `scripts/verify_preservation.py`：比较目标区域外像素变化（需 Pillow + NumPy）。
- `scripts/make_result.py`：生成/校验 `result.json` 字段。
