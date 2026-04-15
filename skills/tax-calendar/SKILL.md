---
name: tax-calendar
description: 顧問先の税務申告期限カレンダーを管理するスキル。「今月の期限は？」「〇〇さんの次の申告いつ？」「期限いつ？」「今月何出す？」「来月の申告は？」「期限一覧出して」で発動。「今月の期限は？」「〇〇さんの次の申告は？」などのクエリに対して、freee APIで動的取得した顧問先一覧とtax_rules.jsonのルールを組み合わせ、月次・顧問先別の申告期限カレンダーを生成・表示する。期限日の計算と祝日ずらしはtax-deadline-calculatorに委譲。
---

# tax-calendar

顧問先の税務申告期限を管理するスキル。freee API + ルールエンジンで期限を自動計算する。

## トリガー

以下のようなクエリで発動する:

- 「今月の期限は？」
- 「来月の税務期限教えて」
- 「2026年5月の申告期限一覧」
- 「株式会社ダグトリオの次の期限は？」
- 「〇〇さんの次の申告はいつ？」
- 「今後30日以内の期限は？」

## アーキテクチャ（3層）

```
Layer 1: ルールエンジン   tax_rules.json
         ↓ 期限ルール定義
Layer 2: 顧問先データ     freee API（主）+ references/clients.json（メタデータ・フォールバック）
         ↓ 顧問先一覧・決算月・各種フラグ
Layer 3: カレンダー集計   scripts/tax_calendar.py
         ↓ 月次集計・出力フォーマット（期限日計算はtax-deadline-calculatorに委譲）
```

## 使用方法

```bash
# 今月の期限一覧
python3 scripts/tax_calendar.py --today

# 指定月の期限一覧
python3 scripts/tax_calendar.py --month 2026-05

# 特定クライアントの次の期限（部分一致）
python3 scripts/tax_calendar.py --client "株式会社ダグトリオ"
python3 scripts/tax_calendar.py --client "鈴木"

# 今後N日以内の期限
python3 scripts/tax_calendar.py --upcoming 30
```

## 出力例

```
📅 2026年3月の税務期限:
3/10 (火) 源泉所得税納付（2月分） — 全顧問先（5件）
3/10 (火) 住民税特別徴収納付（2月分） — 全顧問先（5件）
3/16 (月) 所得税確定申告 ※3/15が日曜日のため翌営業日 — 鈴木直博様、若林寛之様
3/31 (火) 消費税申告（個人） — 鈴木直博様

📅 株式会社ダグトリオ（法人・決算月: 3月）の今後の期限:
  - 2026/5/29 (金) （83日後） 法人税申告 ※5/31が日曜日のため翌営業日
  - 2026/5/29 (金) （83日後） 消費税申告（法人）
```

## 顧問先データ管理

### references/clients.json の構造

```json
[
  {
    "name": "株式会社サンプル",
    "type": "corporate",
    "fiscal_year_end_month": 3,
    "consumption_tax_applicable": true,
    "has_employees": true,
    "withholding_special_case": false,
    "extension_months": 0,
    "notes": "3月決算法人"
  },
  {
    "name": "山田太郎",
    "type": "individual",
    "fiscal_year_end_month": null,
    "consumption_tax_applicable": true,
    "has_employees": false,
    "withholding_special_case": false,
    "extension_months": 0,
    "notes": "個人事業主・消費税課税事業者"
  }
]
```

### フィールド説明

| フィールド | 型 | 説明 |
|-----------|-----|------|
| `name` | string | 顧問先名（freeeの事業所名と一致させること） |
| `type` | `"individual"` / `"corporate"` | 個人 or 法人 |
| `fiscal_year_end_month` | int / null | 決算月（法人のみ。1〜12） |
| `consumption_tax_applicable` | bool | 消費税課税事業者か |
| `has_employees` | bool | 従業員あり（源泉所得税・住民税が発生） |
| `withholding_special_case` | bool | 源泉所得税の納期の特例適用（年2回）か |
| `extension_months` | int | 申告期限延長の月数（通常0、延長済みなら1） |
| `notes` | string | 備考（自由記述） |

### freee との連携

スクリプトは `freee companies list --json` を自動実行し、results と clients.json を name でマージする。

- freee から取得した `fiscal_year_end_month` も使用される
- `type`, `consumption_tax_applicable` 等は clients.json 側の値が優先される
- freee が使えない場合は clients.json のデータのみで動作する（フォールバック）

### 顧問先追加・更新手順

1. `references/clients.json` を編集して顧問先を追加/更新
2. freee の事業所名と `name` フィールドを一致させる（大文字小文字・スペース含め完全一致）
3. 動作確認: `python3 scripts/tax_calendar.py --today`

## ルールエンジン（tax_rules.json）

対応している申告期限:

| ID | 名称 | 適用対象 | 条件 |
|----|------|----------|------|
| `income_tax_final` | 所得税確定申告 | 個人 | 無条件 |
| `consumption_tax_individual` | 消費税申告（個人） | 個人 | `consumption_tax_applicable` |
| `corporate_tax` | 法人税申告 | 法人 | 無条件 |
| `consumption_tax_corporate` | 消費税申告（法人） | 法人 | `consumption_tax_applicable` |
| `withholding_monthly` | 源泉所得税納付（毎月） | 全員 | `has_employees` |
| `withholding_special_jan` | 源泉所得税（特例・1月） | 全員 | `withholding_special_case` |
| `withholding_special_jul` | 源泉所得税（特例・7月） | 全員 | `withholding_special_case` |
| `resident_tax_monthly` | 住民税特別徴収（毎月） | 全員 | `has_employees` |

地方法人税・法人都道府県民税は法人税と同日のため、月次ビューでは法人税に統合して表示する。

## 期限計算ロジック

### 祝日繰り下げ

以下を休日として判定し、翌営業日に繰り下げ:
- 土曜日・日曜日
- 国民の祝日（2026年〜2027年分ハードコード）
- 年末年始（12月29日〜1月3日）

祝日データの更新: `tax-deadline-calculator` スキルの `scripts/tax_deadline_calculator.py` を更新する。
参照: https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html

### 法人税・消費税（法人）の期限計算

```
期限日 = 事業年度終了日 + 1日 + (2 + extension_months) ヶ月 - 1日
```

例（3月決算・延長なし）:
- 事業年度終了日: 2026年3月31日
- 起算日: 2026年4月1日
- 2ヶ月後: 2026年6月1日
- -1日 = 2026年5月31日（日曜）→ 繰り下げ → 2026年6月1日（月）

## 注意事項

- 本スキルは期限の「目安」を提供する。個別の延長申請・特例は clients.json で管理する
- 消費税の中間申告期限は現在未実装（前期確定税額が48万円超の法人に発生）
- 申告期限延長申請を提出していない法人に `extension_months > 0` を設定しないこと
- 税務上の最終判断は必ず担当税理士が確認すること
