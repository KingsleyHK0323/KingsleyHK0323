# 自訂主題覆寫設定（`my_theme.json`）

不需複製整份範本，只要建立一個 JSON 檔案並填入想覆寫的欄位，即可自訂 `Ready-2027.py` 的主題配色、歡迎文字、天際線建築與字幕節拍。

## 使用方式

```bash
# 匯出完整主題範本（選用）
python ~/Ready-2027.py --dump-config ~/my_theme.json

# 載入自訂覆寫設定
python ~/Ready-2027.py --config ~/my_theme.json
```

## 覆寫範例

```json
{
  "base_theme": "midnight",
  "welcome_template": "*  HELLO {target_year}!  *",
  "buildings": [
    {
      "x": 1,
      "width": 6,
      "height": 3,
      "window_offsets": [[2, 1], [3, 2]],
      "window_char": "o"
    },
    {
      "x": 9,
      "width": 5,
      "height": 2,
      "window_offsets": [[2, 1]],
      "window_char": "."
    },
    {
      "x": 20,
      "width": 6,
      "height": 3,
      "window_offsets": [[2, 1], [4, 2]],
      "window_char": "o"
    }
  ],
  "beats": {
    "arrival": [
      [0, "One spark is all it takes."],
      [25, "Welcome to {target_year}."],
      [55, "Write something worth keeping."]
    ]
  }
}
```

## 常用欄位說明

| 欄位 | 說明 |
| :--- | :--- |
| `base_theme` | 繼承的內建主題基底，可選 `midnight`、`dawn`、`cyber` |
| `welcome_template` | Act V 的歡迎橫幅文字，支援 `{target_year}`、`{prev_year}`、`{target_yy}`、`{prev_yy}` 佔位符 |
| `buildings` | 天際線建築清單；`window_offsets` 為相對於該棟建築左上角 `(x, roof_y)` 的 `[dx, dy]` 偏移量 |
| `beats` | 各幕（`desk`、`walk`、`liftoff`、`crossing`、`arrival`）的字幕節拍，格式為 `[影格數, "文字內容"]` |