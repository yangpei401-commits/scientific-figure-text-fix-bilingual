# 端到端调用示例（合成样例，仅用于说明流程）

下面是一个自备的合成案例片段，用来展示脚本输入/输出格式；真实案例以 `/input/case.json` 为准。

## 1. 输入 `case.json` 片段

```json
{
  "case_id": "G04-TEST-01",
  "output_language": "bilingual",
  "input_image": "/input/original.png",
  "labels": [
    {
      "id": "L1",
      "original": "Tempreature (C)",
      "corrected": "Temperature (°C)",
      "zh": "温度（°C）",
      "en": "Temperature (°C)",
      "bbox": [70, 42, 390, 82],
      "font": {"family": "Arial", "size_pt": 8}
    },
    {
      "id": "L2",
      "original": "CO2 concentration (umol m-2 s-1)",
      "corrected": "CO₂ concentration (μmol·m⁻²·s⁻¹)",
      "zh": "CO₂ 浓度（μmol·m⁻²·s⁻¹）",
      "en": "CO₂ concentration (μmol·m⁻²·s⁻¹)",
      "bbox": [70, 95, 470, 140]
    }
  ],
  "output_contract": {
    "required_outputs": [
      {"path": "figure_bilingual.png", "type": "image"},
      {"path": "label_check.json", "type": "json"}
    ],
    "result_fields": ["case_id", "language", "output_images", "label_check", "status", "notes"]
  }
}
```

## 2. 读取输入

```bash
python scripts/intake_case.py --case /input/case.json --input-dir /input --out /app/work/input_brief.json
```

生成的 `input_brief.json` 包含 `case_id`、`target_language`、`input_images`、`labels`（含 `original`、`corrected`、`zh`、`en`、`bbox`、`font`）、`output_contract` 与 `warnings`。

## 3. 布局规划

`/app/work/layout_input.json` 可按标签覆盖 bbox、字号、对齐等：

```json
{
  "labels": [
    {"id": "L1", "base_font_px": 18, "min_font_px": 11, "align": "left"},
    {"id": "L2", "base_font_px": 18, "min_font_px": 11, "align": "left"}
  ]
}
```

```bash
python scripts/plan_layout.py --brief /app/work/input_brief.json --layout-input /app/work/layout_input.json --out /app/work/layout_plan.json
```

`layout_plan.json` 的每个标签会给出 `chosen_font_px`、`fits`、`action`（`keep` / `shrink` / `expand_or_move`）、各语言块的 `lines`、`font_px`、`width_px`、`height_px`。若 `fits=false`，先尝试像素感知的安全扩展并重规划：

```bash
python scripts/analyze_layout.py --image /input/original.png --plan /app/work/layout_plan.json --out /app/work/layout_analysis.json --layout-input-out /app/work/layout_input_expanded.json
python scripts/plan_layout.py --brief /app/work/input_brief.json --layout-input /app/work/layout_input_expanded.json --out /app/work/layout_plan.json
```

只采用 `fits_required=true` 且视觉确认不遮挡图形的推荐框；没有安全扩展时调整位置/字号，不要直接遮挡图形。

## 4. 局部合成

`composite_labels.py` 可以直接读取 `layout_plan.json`（默认居中对齐），也可以读取自定义 `patches` JSON 来指定左对齐、文字颜色、字体变体、背景等。`background` 可选 `auto`、`solid`、`gradient`、`inpaint`、`transparent` 或 RGB；`font` 可写为 `{"family":"Arial","bold":true,"italic":false}`。

```json
{
  "patches": [
    {
      "id": "L1",
      "bbox": [70, 42, 390, 82],
      "background": "auto",
      "align": "left",
      "text_color": "auto",
      "line_spacing": 1.25,
      "lines": [
        {"text": "温度（°C）", "font_size": 15, "lang": "zh"},
        {"text": "Temperature (°C)", "font_size": 12.75, "lang": "en"}
      ]
    }
  ]
}
```

```bash
python scripts/composite_labels.py --image /input/original.png --plan /app/work/edit_patches.json --out /app/output/figure_bilingual.png --summary-out /app/work/composite_summary.json
```

脚本只修改各 patch 的 bbox 区域；bbox 外像素保持不变。多行按统一比例缩放，旋转不扩大修改框；`all_passed=false` 或退出码 2 表示仍有溢出，必须重排版。若旧标签区域背景复杂，可先用图像编辑工具修补该 bbox，再把修补后的背景图作为 `--image` 并以 `"background": "transparent"` 叠加文字。

## 5. 标签核对

有 Tesseract 与所需语言包时，可先生成原始 OCR 候选转写（不能代替视觉复核）：

```bash
python scripts/ocr_labels.py --image /app/output/figure_bilingual.png --brief /app/work/input_brief.json --plan /app/work/layout_plan.json --rendered-out /app/work/rendered_labels.json --report-out /app/work/ocr_report.json
```

没有 OCR 或语言包不全时人工转写。把最终图中实际读到的文字写入 `/app/work/rendered_labels.json`：

```json
{
  "labels": {
    "L1": {"zh": "温度（°C）", "en": "Temperature (°C)"},
    "L2": {"zh": "CO₂ 浓度（μmol·m⁻²·s⁻¹）", "en": "CO₂ concentration (μmol·m⁻²·s⁻¹)"}
  }
}
```

```bash
python scripts/check_labels.py --brief /app/work/input_brief.json --rendered /app/work/rendered_labels.json --out /app/output/label_check.json
```

- 全部一致：退出码 0，`summary.all_passed=true`；
- 有不一致：退出码 2，逐项给出首个差异字符、缺失语言、缺失科学符号或旧错字残留。

## 6. 非目标区域核对

```json
{"boxes": [[70, 42, 390, 82], [70, 95, 470, 140]]}
```

```bash
python scripts/verify_preservation.py --original /input/original.png --edited /app/output/figure_bilingual.png --boxes /app/work/edit_boxes.json --out /app/work/preservation_report.json
```

## 7. 生成 `result.json`

```bash
python scripts/make_result.py \
  --brief /app/work/input_brief.json \
  --output-dir /app/output \
  --status success \
  --notes "已按输入文本完成中文与英文双语排版，并逐标签核对通过" \
  --require-verification \
  --label-check /app/output/label_check.json \
  --preservation-report /app/work/preservation_report.json \
  --composite-report /app/work/composite_summary.json \
  --strict \
  --out /app/output/result.json
```

如 `output_contract` 含脚本无法自动推断的字段，先写 `/app/work/result_fields.json`，再通过 `--fields /app/work/result_fields.json` 合并。`--strict` 检查必需字段、输出文件及 Schema；`--require-verification` 检查标签、像素保持和合成摘要，失败返回 4。
