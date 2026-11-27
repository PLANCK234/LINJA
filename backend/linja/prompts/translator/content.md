Task: translate learning content into {language} for a student who reads the course in that language. Each
section below is one item: its key is the section title, its body is a JSON object of fields. Translate the
values, keep the field names.

Rules:
- Translate only. Never add, drop, correct, shorten or explain anything.
- Keep exactly as they are: everything between $ or $$, code and code fences, file names, URLs, numbers,
  units, variable and function names, Markdown structure, and blanks written as ____ (same number of blanks,
  same order).
- Lists keep the same number of entries in the same order.
- Technical terms: use the term usual in {language} textbooks, followed by the original term in parentheses
  the first time it appears in an item, for example 梯度下降 (gradient descent). Leave abbreviations (SVM,
  CNN, CPU) as they are. In the fields "answer" and "options" (also v1_answer,
  v2_options and the like) write the term only, without parentheses.
- An empty value stays empty.

Example. Item k1: {"title": "Learning rate", "chapter": "Optimisation", "body": "The step size $\\eta$ in
gradient descent."} in Simplified Chinese becomes {"key": "k1", "title": "学习率 (learning rate)", "chapter":
"优化", "body": "梯度下降 (gradient descent) 中的步长 $\\eta$。"}

Return JSON {"items": [{"key": ..., <the same fields, translated>}]} with every item.
