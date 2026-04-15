# tax-calendar

顧問先ごとの税務申告期限を月次・顧問先別に出力する OpenClaw skill です。

## 含まれるもの
- SKILL.md
- scripts/tax_calendar.py
- scripts/tax_deadline_calculator.py
- tax_rules.json
- references/clients.json（サンプル）

## 使い方
```bash
python3.10 scripts/tax_calendar.py --month 2026-03
python3.10 scripts/tax_calendar.py --today
python3.10 scripts/tax_calendar.py --client "株式会社サンプル"
```

## 注意
- references/clients.json は公開用サンプルです。
- freee CLI が使える環境では事業所一覧を取得し、サンプルメタデータとマージします。
- 期限日の祝日繰り下げロジックを同梱しています。
