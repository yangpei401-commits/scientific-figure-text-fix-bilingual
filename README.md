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
    ├── composite_labels.py      # 仅修改给定 bbox 的确定性文字合成（需 Pillow）
    ├── check_labels.py          # 逐标签核对文字、语言版本、科学符号与残留
    ├── verify_preservation.py   # 比较 bbox 外像素变化（需 Pillow + NumPy）
    └── make_result.py           # 按 output_contract 生成/校验 result.json
```

## 快速调用

```bash
python scripts/intake_case.py --case /input/case.json --input-dir /input --out /app/work/input_brief.json
python scripts/plan_layout.py --brief /app/work/input_brief.json --layout-input /app/work/layout_input.json --out /app/work/layout_plan.json
python scripts/composite_labels.py --image /input/original.png --plan /app/work/layout_plan.json --out /app/output/figure_bilingual.png
python scripts/check_labels.py --brief /app/work/input_brief.json --rendered /app/work/rendered_labels.json --out /app/output/label_check.json
python scripts/verify_preservation.py --original /input/original.png --edited /app/output/figure_bilingual.png --boxes /app/work/edit_boxes.json --out /app/work/preservation_report.json
python scripts/make_result.py --brief /app/work/input_brief.json --output-dir /app/output --fields /app/work/result_fields.json --status success --out /app/output/result.json
```

脚本只依赖 Python 3 标准库；`composite_labels.py` 需要 Pillow（可选 fontTools 用于逐字符字形回退），`verify_preservation.py` 需要 Pillow + NumPy。缺少可选依赖时，仍可依赖视觉检查与 `check_labels.py` / `make_result.py`。

## 适用限制

- 只处理输入给定的准确文本、中英对照与目标语言版本，不自行翻译或改写科学术语。
- 不重新绘制科研图；目标标签外的图形、颜色、箭头与图例关系应保持不变。
- 文本宽度为基于字符类别的 em 估算，最终仍需视觉检查；不同环境下可用字体不同，脚本会给出实际使用的字体清单。
- 本包不包含任何测试结果文件、账号、密码、令牌或 API Key。
