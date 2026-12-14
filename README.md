# scientific-figure-text-fix-bilingual

科研图片文字修正与中英双语排版 Skill 包。入口为 [`SKILL.md`](SKILL.md)。

## 目录结构

```text
.
├── SKILL.md                     # 入口：完整工作流与硬性规则
├── SUBMISSION.md                # 提交说明（好任务 / 好作品 / 好效果）
├── README.md                    # 本文件
├── references/
│   ├── case-contract.md         # 输入字段别名、output_contract 与 result.json 规则
│   ├── typography-rules.md      # 科学符号、单位、字体回退、中英双语排版细则
│   ├── edit-prompts.md          # 生图/图像编辑提示词模板与修复模板
│   └── examples.md              # 端到端调用示例（合成样例）
└── scripts/
    ├── intake_case.py           # 规范化读取 case.json，生成 input_brief.json
    ├── plan_layout.py           # 估算字号、换行与双语块布局
    ├── analyze_layout.py        # 像素感知的安全扩展、碰撞检查与重规划输入（Pillow + NumPy）
    ├── composite_labels.py      # 仅修改 bbox 的文字合成、背景修补与字体变体（需 Pillow）
    ├── ocr_labels.py            # 可选 Tesseract 原始转写，不自动纠错（需 OCR 语言包）
    ├── check_labels.py          # 逐标签核对文字、语言版本、科学符号与残留
    ├── verify_preservation.py   # 比较 bbox 外像素变化（需 Pillow + NumPy）
    └── make_result.py           # 按 output_contract 生成/校验 result.json
```

## 快速调用

```bash
python scripts/intake_case.py --case /input/case.json --input-dir /input --out /app/work/input_brief.json
python scripts/plan_layout.py --brief /app/work/input_brief.json --layout-input /app/work/layout_input.json --out /app/work/layout_plan.json
# 有 fits=false 或遮挡风险时：分析安全扩展并重规划
python scripts/analyze_layout.py --image /input/original.png --plan /app/work/layout_plan.json --out /app/work/layout_analysis.json --layout-input-out /app/work/layout_input_expanded.json
python scripts/plan_layout.py --brief /app/work/input_brief.json --layout-input /app/work/layout_input_expanded.json --out /app/work/layout_plan.json
python scripts/composite_labels.py --image /input/original.png --plan /app/work/layout_plan.json --out /app/output/figure_bilingual.png --summary-out /app/work/composite_summary.json
# 可选：Tesseract 预填转写，必须再逐字视觉复核
python scripts/ocr_labels.py --image /app/output/figure_bilingual.png --brief /app/work/input_brief.json --plan /app/work/layout_plan.json --rendered-out /app/work/rendered_labels.json --report-out /app/work/ocr_report.json
python scripts/check_labels.py --brief /app/work/input_brief.json --rendered /app/work/rendered_labels.json --out /app/output/label_check.json
python scripts/verify_preservation.py --original /input/original.png --edited /app/output/figure_bilingual.png --boxes /app/work/edit_boxes.json --out /app/work/preservation_report.json
python scripts/make_result.py --brief /app/work/input_brief.json --output-dir /app/output --fields /app/work/result_fields.json --status success --require-verification --label-check /app/output/label_check.json --preservation-report /app/work/preservation_report.json --composite-report /app/work/composite_summary.json --strict --out /app/output/result.json
```

`intake_case.py`、`plan_layout.py`、`check_labels.py` 和 `make_result.py` 只依赖 Python 3 标准库；`composite_labels.py` 需要 Pillow（NumPy 可选用于扩散修补，fontTools 可选用于精确逐字符回退）；`analyze_layout.py` 与 `verify_preservation.py` 需要 Pillow + NumPy；`ocr_labels.py` 需要 Pillow、Tesseract 可执行文件及相应 `eng` / `chi_sim` 语言包。缺少可选依赖或 OCR 语言包时，使用视觉检查与人工转写，不得把未运行的检查写成通过。

## 新增排版与背景处理

- `composite_labels.py` 的 `background` 支持 `auto`、`solid`、`gradient`、`inpaint`、`transparent` 和显式 RGB。`auto` 对均匀背景用纯色、对平滑低对比背景用四边界插值、对较复杂低对比背景用局部 Laplace 扩散，对高对比曲线/文字交界处保守使用纯色，避免把颜色扩散进标签。
- 同一标签的所有行按统一比例缩放，兼顾实际字形总宽和总高并保持中英文字号比例；最小字号仍溢出时返回 2。旋转只处理文字层且不扩大 bbox。`--summary-out` 写出 `fits`、`overflow` 和 `all_passed`，供硬门控使用。
- `intake_case.py` 在图像尺寸可读时自动把归一化 `xyxy` bbox 转为像素坐标，并在 `bbox_transformations` 中记录来源。
- `make_result.py` 只把 JSON Schema `required` 中的字段视为必填，递归校验嵌套必填字段和常见类型。`--require-verification` 在标签、像素保持或合成检查失败时返回 4，并禁止结果保持 `success`。
- 字体要求可指定 `family`、`bold`、`italic`、`weight`、`style`；脚本优先解析 Arial、Times、Calibri、Verdana、Segoe UI、微软雅黑等对应粗体/斜体/粗斜体文件，摘要记录实际字体和样式。
- `analyze_layout.py` 只负责根据像素和其他标签框提出安全扩展建议；它不做语义判断，推荐框仍须视觉检查。

## 适用限制

- 只处理输入给定的准确文本、中英对照与目标语言版本，不自行翻译或改写科学术语。
- 不重新绘制科研图；目标标签外的图形、颜色、箭头与图例关系应保持不变。
- 文本宽度为基于字符类别的 em 估算，最终仍需视觉检查；不同环境下可用字体不同，脚本会给出实际使用的字体清单。
- 背景插值/扩散只能近似恢复被旧文字覆盖的背景；高对比图形交界处 `auto` 会保守填色，必要时改用生图模型 mask 修补并复核。
- OCR 是易错的辅助转写，科学符号和上下标必须视觉核对；OCR 不可用或核对失败时如实记录。
- 本包不包含任何测试结果文件、账号、密码、令牌或 API Key。
