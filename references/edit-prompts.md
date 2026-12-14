# 生图 / 图像编辑提示词模板

仅当环境中的生图或图像编辑工具可用时使用。提示词必须包含**确切文本**、**只改哪些标签**、**不可改哪些内容**与**输出规格**。将尖括号内容替换为本案例实际信息。

## 1. 英文学术图局部改字模板（推荐英文提示词）

```text
Edit the provided scientific figure. Make ONLY the following text-label changes; keep every other visual element identical.

Target label 1:
- Location/object: <where it is, e.g., x-axis title / legend entry / annotation near the red curve>
- Old text: "<exact old text>"
- New text: "<exact new text>"  (render these exact Unicode characters, including superscripts/subscripts and symbols such as °, μ, ×, −, ·)
- Typography: font <serif/sans-serif, matching original>, text color <color>, approximate height <px/pt>; if the new text does not fit, wrap at word boundaries and reduce font size uniformly rather than overlapping graphics.

Target label 2:
- ...

Hard constraints:
- Do NOT change any other text, numbers, tick labels, axis titles, legends, panel letters, or units.
- Do NOT redraw, move, rescale, recolor, or remove any axes, curves, data points, error bars, bars, arrows, legends, colorbars, scale bars, or background.
- Do NOT translate, paraphrase, abbreviate, or delete any words or scientific qualifiers.
- Keep the original image size, aspect ratio, resolution, layout, and margins exactly.
- Output a clean PNG.
```

## 2. 中文提示词模板

```text
请编辑这张科研图，只修改下面列出的文字标签，其余所有内容保持完全不变。

目标标签 1：
- 位置/对应对象：<例如：横轴标题 / 红色曲线旁的注释 / 图例第 2 项>
- 原文字：”<原文字>“
- 新文字：”<准确新文字>“（请逐字渲染，包括上下标和 °、μ、×、−、· 等符号）
- 字体要求：<与原图一致的无衬线/衬线字体，颜色，字号约 X px>；如空间不足，请按词换行并适当缩小字号，不能遮挡图形或改变排版结构。

硬性要求：
- 除以上标签外，不要修改任何其他文字、数字、刻度、坐标轴、图例、面板编号或单位。
- 不要重画、移动、缩放、改色或删除坐标轴、曲线、数据点、误差棒、柱子、箭头、图例、颜色条、比例尺和背景。
- 不要自行翻译、改写、缩写或删除任何词和科学限定语。
- 保持原图尺寸、长宽比、分辨率和整体布局不变。
- 输出清晰的 PNG 图片。
```

## 3. 中英双语排版提示词模板

```text
Edit the provided scientific figure to produce a bilingual (Chinese + English) version for the listed target labels only.

For each target label, render a two-line stacked block using the EXACT strings below, Chinese on the first line and English on the second line:
1. Location: <...>
   Chinese line: "<exact Chinese>"
   English line: "<exact English>"
   Alignment: <same as original label>; Chinese font size ≈ <N> px; English font size ≈ 85–90% of Chinese; line spacing ≈ 1.25×; text color <color>.
   If the block does not fit, expand into nearby empty space or shrink both lines proportionally; never omit either language and never cover axes, curves, data points, arrows, or other labels.

All other text and graphical elements must remain pixel-identical. Do not translate or modify any non-target label. Do not add extra labels or languages. Keep original image dimensions and aspect ratio; output a clean PNG.
```

## 4. 只允许图生图/参考图工具时的补充说明

- 将原图作为唯一的参考图/输入图，不要额外描述“重新绘制一张类似的科研图”。
- 明确写“minimal edit / 局部编辑 / preserve all pixels outside the target label regions”。
- 如果工具支持 mask 或区域框，传入目标标签 bbox（可略微外扩 2–4 px），限制编辑范围。
- 如果工具会改变分辨率/长宽比，生成后把结果缩放回原尺寸并将目标 bbox 外区域替换为原图像素（仅当生成结果与原图对齐时）。

## 5. 修复提示词（生成后核对不通过时）

```text
The previous edit has a problem: <describe exactly, e.g., label 1 still says "CO2" instead of "CO₂"; the English line is missing; the new text overlaps the red curve; the x-axis tick labels changed; the image was resized>.
Fix ONLY that problem for the listed label(s), keeping the exact new text "<exact text>" and preserving everything else identically. Do not introduce any other changes.
```

修复原则：

1. 只针对失败标签和失败原因重试；不要整图反复重生成。
2. 若漂移无法控制，改用局部裁剪/局部修补 + 确定文本合成（`composite_labels.py`）。
3. 每个标签最多 2 轮修复；仍失败则在 `label_check.json` 与 `result.json` 中如实记录。

## 6. 负向约束（始终附在提示词末尾）

```text
Avoid: extra text, watermarks, new annotations, changed fonts outside the target labels, changed data values, changed colors of existing graphics, changed aspect ratio, cropped borders, blurry text, garbled characters, missing superscripts/subscripts, automatic spelling correction of scientific terms, invented translations.
```
