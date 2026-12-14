# 输入合同与结果文件解读

本文件说明如何在不知道隐藏测试案例具体字段名的情况下，可靠读取 `/input/case.json` 并生成合规的 `/app/output/result.json`。

## 1. 读取顺序

1. `/input/case.json`：本案例权威输入，先完整保存其所有顶层键和值到 `/app/work/case_dump.json`（脚本 `intake_case.py` 会生成摘要，但原始文件仍要人工通读）。
2. `/input/task.md`：补充说明；若与 `case.json` 冲突，以 `case.json` 的明确字段和 `output_contract` 为准。
3. `environment/resources.yaml`（可能在 `/input`、`/app` 或 `/environment` 下）：记录可用生图工具、模型、字体、依赖与资源限制。
4. `/input` 目录下的图片与附加文本文件。

若找不到 `/input/case.json`，列出 `/input` 并读取其中的 `*.json`、`task.md`、`*.yaml`，据此判断输入结构。

## 2. 常见字段别名（输入可能使用其中任意一种）

脚本 `scripts/intake_case.py` 已实现这些别名的归一化；人工核对时同样按此寻找：

- **case_id**：`case_id`, `caseId`, `id`
- **目标语言**：`output_language`, `target_language`, `required_language`, `language`, `language_version`, `lang_version`, `output_lang`, `target_lang`, `lang`
  - 归一化：包含“双语”“中英”“bilingual”或同时要求 `zh` 和 `en` → `bilingual`；包含“中文”“chinese”“zh”“cn” → `zh`；包含“英文”“english”“en” → `en`。
  - 也可能写成对象，如 `{"zh": true, "en": true}`、`{"primary": "zh", "secondary": "en"}`、`{"mode": "bilingual"}`，需综合判断。
- **原图**：`input_image`, `source_image`, `original_image`, `image`, `image_path`, `figure`, `figure_path`, `input_images`, `images`
- **标签列表**：`labels`, `target_labels`, `text_labels`, `annotations`, `replacements`, `edits`, `corrections`, `label_map`, `text_fixes`, `targets`, `items`
- **单个标签字段**：
  - 标识：`id`, `label_id`, `name`, `key`
  - 旧文本：`original`, `original_text`, `old`, `old_text`, `wrong`, `wrong_text`, `current_text`, `source_text`, `from`, `text`, `label`
  - 正确文本：`corrected`, `corrected_text`, `correction`, `replacement`, `replacement_text`, `new`, `new_text`, `target_text`, `correct`, `correct_text`, `fixed_text`, `to`
  - 中文/英文：`zh`, `zh_text`, `chinese`, `chinese_text`, `cn`, `en`, `en_text`, `english`, `english_text`；也可能在 `translations` / `bilingual` / `lang_map` 对象中（含 `zh`/`en` 键）。
  - 位置：`bbox`, `box`, `bounding_box`, `region`, `rect`, `rectangle`, `position`, `location`, `coordinates`, `xyxy`，或 `{"x":..,"y":..,"width":..,"height":..}`。
  - 对象/说明：`object`, `target_object`, `description`, `where`, `location_description`, `note`
  - 字体/颜色：`font`, `font_family`, `font_requirement`, `font_name`, `typeface`, `font_path`, `color`, `text_color`
- **输出合同**：`output_contract`, `outputs`, `output_files`, `required_outputs`, `deliverables`, `result_schema`, `result_fields`, `required_fields`

若 `labels` 是对象（如 `{"L1": {...}, "L2": {...}}`）而不是数组，保留键作为标签 id。

## 3. `output_contract` 必须逐项落实

`output_contract` 可能采用不同形态，常见包括：

```json
{
  "required_outputs": [
    {"path": "outputs/figure_zh.png", "type": "image", "required": true},
    {"path": "label_check.json", "type": "json"}
  ],
  "result_fields": ["case_id", "output_image", "language", "label_check", "status"],
  "result_schema": {
    "type": "object",
    "required": ["case_id", "output_image"],
    "properties": {"case_id": {"type": "string"}}
  }
}
```

处理规则：

1. **输出文件路径**：按合同写相对或绝对路径；若给的是相对路径，默认相对于 `/app/output`。图片保存为合同要求的格式（合同未指定时用 PNG），尺寸与长宽比尽量与原图一致。
2. **语言版本文件**：只生成合同要求的语言版本文件。若合同只要求一个双语图，不要额外生成 `_zh`、`_en` 文件；若合同要求每个语言版本单独文件，则按规定命名分别生成。
3. **`result.json` 字段**：
   - 必须包含 `case_id`；
   - 必须包含合同要求的每一个字段（含嵌套对象的必需键）；
   - 字段值必须来自实际产物：文件路径、语言代码、核对结果、状态、限制说明；
   - 缺失或无法计算的值用 `null` / `not_available` 并写明原因，不得编造数值。
   - 对 JSON Schema，只有 `required` 数组中的键是必填；`properties` 仅描述允许字段及其类型，不能把全部可选属性当成必填。嵌套对象和数组按 Schema 递归校验。
   - 使用 `make_result.py --require-verification` 时，标签核对、框外像素保持和合成摘要必须全部通过；失败时状态改为 `failed` 并返回 4，缺字段/文件或 Schema 错误在 `--strict` 下返回 3。
4. 常见字段含义：
   - `output_images` / `output_image` / `images` / `artifacts`：实际生成文件的路径或列表；
   - `language` / `language_version`：`zh` / `en` / `bilingual`（按输入写法，如输入要求 `zh-en`，可同时给出规范化值）；
   - `label_check` / `label_audit` / `verification`：`label_check.json` 的路径或内联核对结果；
   - `status`：`success` / `partial` / `blocked` / `failed`；
   - `notes` / `limitations`：简要说明实际完成内容与限制。

## 4. 与平台统一约定的关系

- 提交的 Skill 包内不包含测试案例结果文件；图片、标签核对结果和 `result.json` 由 AI 在平台测试运行时生成到 `/app/output/`。
- `result.json` 只描述本次运行的实际产物，不得写“已通过”而未实际核对。
- 不得在 Skill 包或结果文件中写入任何账号、密码、令牌或 API Key。

## 5. 缺失信息时

- 缺原图：记录 `blocked`，说明未找到输入图片路径，不生成替代图。
- 缺准确替换文本或双语对照：记录 `blocked` 或 `partial`，不得自行翻译或补写科学文本。
- 缺 `output_contract`：至少输出更新后的图片、`label_check.json` 与包含 `case_id`、`status`、`output_images`、`label_check`、`notes` 的 `result.json`，并在 `notes` 中说明未发现显式合同。
- 字体不可用：使用 `references/typography-rules.md` 的回退顺序，在 `notes` 中记录实际使用字体。
