#!/usr/bin/env python3
"""
税務カレンダースキル - 顧問先の申告期限カレンダーを管理する

3層アーキテクチャ:
  Layer 1: ルールエンジン    (tax_rules.json)
  Layer 2: 顧問先データ      (freee API または references/clients.json フォールバック)
  Layer 3: カレンダー集計    (顧問先 × ルール → 月次カレンダー表示)

期限日の計算・祝日ずらしは tax-deadline-calculator スキルの
tax_deadline_calculator モジュールに委譲する。

使用方法:
    python3 tax_calendar.py --month YYYY-MM         # 指定月の期限一覧
    python3 tax_calendar.py --today                 # 今月の期限一覧
    python3 tax_calendar.py --client "会社名"       # 特定クライアントの次の期限
    python3 tax_calendar.py --upcoming N            # 今後N日以内の期限

例:
    python3 tax_calendar.py --month 2026-03
    python3 tax_calendar.py --today
    python3 tax_calendar.py --client "株式会社ダグトリオ"
    python3 tax_calendar.py --upcoming 30
"""

import sys
import json
import subprocess
import calendar
import argparse
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

# ============================================================
# 同梱の tax_deadline_calculator をインポート
# ============================================================
SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

from tax_deadline_calculator import (  # noqa: E402
    JAPANESE_HOLIDAYS,
    add_months,
    format_date,
    get_next_business_day,
    get_weekday_name,
    is_holiday,
    is_year_end_new_year,
)

# ============================================================
# Layer 2: 顧問先データ — freee API + フォールバックキャッシュ
# ============================================================

SKILL_DIR = SCRIPT_DIR.parent
RULES_PATH = SKILL_DIR / 'tax_rules.json'
CLIENTS_PATH = SKILL_DIR / 'references' / 'clients.json'


def load_rules() -> dict:
    """Layer 1: tax_rules.json を読み込む"""
    with open(RULES_PATH) as f:
        return json.load(f)


def load_clients_from_freee() -> list[dict]:
    """freee CLIから事業所一覧を取得して clients.json のメタデータとマージ"""
    try:
        result = subprocess.run(
            ['freee', 'companies', 'list', '--json'],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode != 0:
            return []
        data = json.loads(result.stdout)
        companies = data if isinstance(data, list) else data.get('companies', [])

        # freeeのデータとキャッシュのメタデータをマージ
        cache = load_clients_from_cache()
        cache_by_name = {c['name']: c for c in cache}

        clients = []
        for c in companies:
            name = c.get('name', '')
            cached = cache_by_name.get(name, {})
            clients.append({
                'freee_id': c.get('id'),
                'name': name,
                # メタデータはキャッシュから補完（freee APIにないフィールド）
                'type': cached.get('type', 'corporate'),
                'fiscal_year_end_month': cached.get('fiscal_year_end_month') or c.get('fiscal_year_end_month'),
                'consumption_tax_applicable': cached.get('consumption_tax_applicable', False),
                'has_employees': cached.get('has_employees', False),
                'withholding_special_case': cached.get('withholding_special_case', False),
                'extension_months': cached.get('extension_months', 0),
                'notes': cached.get('notes', ''),
            })
        return clients
    except Exception:
        return []


def load_clients_from_cache() -> list[dict]:
    """references/clients.json からクライアントデータを読み込む"""
    if CLIENTS_PATH.exists():
        with open(CLIENTS_PATH) as f:
            return json.load(f)
    return []


def load_clients() -> list[dict]:
    """
    顧問先データを読み込む
    OSS公開版では、まず references/clients.json のサンプルで単体動作できることを優先する。
    実データ連携が必要な場合のみ freee API を使う。
    """
    cached = load_clients_from_cache()
    if cached:
        return cached

    freee_clients = load_clients_from_freee()
    if freee_clients:
        return freee_clients

    return []


# ============================================================
# カレンダー計算ユーティリティ（tax_calendar 固有）
# ============================================================

def get_holiday_note(raw: date, adjusted: date) -> str:
    """繰り下げが発生した場合の注記を生成"""
    if raw == adjusted:
        return ''
    d = raw
    if d.weekday() == 5:
        reason = '土曜日'
    elif d.weekday() == 6:
        reason = '日曜日'
    elif format_date(d) in JAPANESE_HOLIDAYS:
        reason = JAPANESE_HOLIDAYS[format_date(d)]
    elif is_year_end_new_year(d):
        reason = '年末年始'
    else:
        reason = '休日'
    orig_str = f"{raw.month}/{raw.day}"
    return f"※{orig_str}が{reason}のため翌営業日"


# ============================================================
# Layer 1: ルールエンジン — 条件チェック・期限集計
# ============================================================

def applies_to_client(client: dict, rule: dict) -> bool:
    """ルールがクライアントに適用されるか判定"""
    applies_to = rule.get('applies_to', 'all')
    client_type = client.get('type', 'individual')

    if applies_to == 'individual' and client_type != 'individual':
        return False
    if applies_to == 'corporate' and client_type != 'corporate':
        return False

    condition = rule.get('condition')
    if condition == 'consumption_tax_applicable':
        return client.get('consumption_tax_applicable', False)
    if condition == 'has_employees':
        return client.get('has_employees', False)
    if condition == 'withholding_special_case':
        return client.get('withholding_special_case', False)

    return True


def compute_fiscal_deadline(client: dict, rule: dict, target_year: int, target_month: int) -> Optional[dict]:
    """
    決算年度オフセット型の期限を計算し、対象月に含まれる場合に返す
    例: 3月決算 → 5月末が申告期限
    """
    fiscal_end_month = client.get('fiscal_year_end_month')
    if not fiscal_end_month:
        return None

    offset = rule['deadline']['offset_months']
    extension = client.get('extension_months', 0)
    total_offset = offset + extension

    # 直近2年分の決算期を確認
    for fy_year in [target_year - 1, target_year]:
        last_day = calendar.monthrange(fy_year, fiscal_end_month)[1]
        fiscal_end = date(fy_year, fiscal_end_month, last_day)

        # 申告期限: 事業年度終了日の翌日から total_offset ヶ月以内
        # 例: 3/31翌日=4/1 + 2ヶ月 - 1日 = 5/31
        start_of_period = fiscal_end + timedelta(days=1)
        raw_deadline = add_months(start_of_period, total_offset) - timedelta(days=1)
        adjusted = get_next_business_day(raw_deadline)

        if adjusted.year == target_year and adjusted.month == target_month:
            return {
                'date': adjusted,
                'raw_date': raw_deadline,
                'rule_id': rule['id'],
                'label': rule['name'],
                'clients': [client],
                'note': get_holiday_note(raw_deadline, adjusted),
                'fiscal_year': f"{fy_year}/{fy_year + 1}" if fiscal_end_month < 12 else str(fy_year),
            }
    return None


def get_month_deadlines(year: int, month: int, rules: dict, clients: list[dict]) -> list[dict]:
    """
    Layer 3: 指定月の全申告期限を顧問先 × ルールで集計して返す

    Returns: 日付順にソートされた期限リスト
    """
    deadlines: list[dict] = []

    for rule in rules['rules']:
        deadline_type = rule['deadline_type']

        if deadline_type == 'monthly_recurring':
            # 毎月recurring（源泉税・住民税）: 当月 day 日、前月分
            day = rule['deadline']['day']
            raw = date(year, month, day)
            adjusted = get_next_business_day(raw)

            prev_month_date = add_months(date(year, month, 1), -1)
            prev_month = prev_month_date.month

            applicable = [c for c in clients if applies_to_client(c, rule)]
            if applicable:
                deadlines.append({
                    'date': adjusted,
                    'raw_date': raw,
                    'rule_id': rule['id'],
                    'label': f"{rule['name']}（{prev_month}月分）",
                    'clients': applicable,
                    'note': get_holiday_note(raw, adjusted),
                })

        elif deadline_type == 'fixed_annual':
            # 固定年次（所得税・消費税個人・源泉特例）: 当月に期限が来るか確認
            m = rule['deadline']['month']
            d = rule['deadline']['day']
            raw = date(year, m, d)
            adjusted = get_next_business_day(raw)

            if adjusted.year == year and adjusted.month == month:
                applicable = [c for c in clients if applies_to_client(c, rule)]
                if applicable:
                    deadlines.append({
                        'date': adjusted,
                        'raw_date': raw,
                        'rule_id': rule['id'],
                        'label': rule['name'],
                        'clients': applicable,
                        'note': get_holiday_note(raw, adjusted),
                    })

        elif deadline_type == 'fiscal_year_offset':
            # 決算年度オフセット（法人税・消費税法人）: 各クライアントの決算月から計算
            # 地方法人税・事業税は法人税と同じ日なのでまとめて表示
            if rule['id'] in ('corporate_local_tax', 'prefectural_corporate_tax'):
                continue  # 法人税エントリにまとめる

            fiscal_results: dict[tuple, dict] = {}
            for client in clients:
                if not applies_to_client(client, rule):
                    continue
                entry = compute_fiscal_deadline(client, rule, year, month)
                if entry:
                    key = (entry['date'], rule['id'])
                    if key not in fiscal_results:
                        fiscal_results[key] = entry
                    else:
                        fiscal_results[key]['clients'].append(client)

            deadlines.extend(fiscal_results.values())

    # 同一日・同一ルールのエントリを統合してから日付順ソート
    merged: dict[tuple, dict] = {}
    for entry in deadlines:
        key = (entry['date'], entry['rule_id'])
        if key in merged:
            existing_names = {c['name'] for c in merged[key]['clients']}
            for c in entry['clients']:
                if c['name'] not in existing_names:
                    merged[key]['clients'].append(c)
        else:
            merged[key] = entry

    return sorted(merged.values(), key=lambda x: (x['date'], x['rule_id']))


def get_client_deadlines(client_name: str, rules: dict, clients: list[dict], months_ahead: int = 6) -> list[dict]:
    """特定クライアントの今後の申告期限を取得（部分一致）"""
    matched = [c for c in clients if client_name in c['name'] or c['name'] in client_name]
    if not matched:
        return []

    client = matched[0]
    today = date.today()
    all_deadlines: list[dict] = []

    for i in range(months_ahead):
        m = add_months(today.replace(day=1), i)
        month_deadlines = get_month_deadlines(m.year, m.month, rules, [client])
        for d in month_deadlines:
            if d['date'] >= today:
                all_deadlines.append(d)

    return sorted(all_deadlines, key=lambda x: x['date'])[:10]


def get_upcoming_deadlines(days: int, rules: dict, clients: list[dict]) -> list[dict]:
    """今後N日以内の全申告期限を取得"""
    today = date.today()
    cutoff = today + timedelta(days=days)
    months_to_check = (days // 28) + 2

    all_deadlines: list[dict] = []
    for i in range(months_to_check):
        m = add_months(today.replace(day=1), i)
        month_deadlines = get_month_deadlines(m.year, m.month, rules, clients)
        for d in month_deadlines:
            if today <= d['date'] <= cutoff:
                all_deadlines.append(d)

    return sorted(all_deadlines, key=lambda x: x['date'])


# ============================================================
# 出力フォーマット
# ============================================================

def format_client_names(clients: list[dict], max_show: int = 5) -> str:
    names = [c['name'] for c in clients]
    if len(names) <= max_show:
        return '、'.join(names)
    shown = names[:max_show]
    rest = len(names) - max_show
    return '、'.join(shown) + f" 他{rest}件"


def format_month_output(year: int, month: int, deadlines: list[dict]) -> str:
    header = f"📅 {year}年{month}月の税務期限:"

    if not deadlines:
        return f"{header}\n（期限なし）"

    lines = [header]
    for entry in deadlines:
        dt = entry['date']
        weekday = get_weekday_name(dt)
        label = entry['label']
        note = entry['note']
        clients = entry['clients']

        if len(clients) > 3:
            client_str = f"全顧問先（{len(clients)}件）"
        else:
            client_str = format_client_names(clients)

        line = f"{dt.month}/{dt.day} ({weekday}) {label}"
        if note:
            line += f" {note}"
        line += f" — {client_str}"
        lines.append(line)

    return '\n'.join(lines)


def format_client_output(client: dict, deadlines: list[dict]) -> str:
    ctype = '個人' if client.get('type') == 'individual' else '法人'
    fiscal = ''
    if client.get('fiscal_year_end_month'):
        fiscal = f"・決算月: {client['fiscal_year_end_month']}月"
    extension = ''
    if client.get('extension_months', 0) > 0:
        extension = f"（申告期限延長: +{client['extension_months']}ヶ月）"

    header = f"📅 {client['name']}（{ctype}{fiscal}）の今後の期限:{extension}"

    if not deadlines:
        return f"{header}\n（今後6ヶ月以内の期限なし）"

    lines = [header]
    for entry in deadlines[:10]:
        dt = entry['date']
        weekday = get_weekday_name(dt)
        label = entry['label']
        note = entry['note']
        remaining = (dt - date.today()).days

        timing = f"（{remaining}日後）" if remaining > 3 else f"【{remaining}日後】"
        if remaining == 0:
            timing = "【本日】"

        line = f"  - {dt.year}/{dt.month}/{dt.day} ({weekday}) {timing} {label}"
        if note:
            line += f" {note}"
        lines.append(line)

    return '\n'.join(lines)


def format_upcoming_output(days: int, deadlines: list[dict]) -> str:
    header = f"📅 今後{days}日以内の税務期限:"

    if not deadlines:
        return f"{header}\n（期限なし）"

    lines = [header]
    for entry in deadlines:
        dt = entry['date']
        weekday = get_weekday_name(dt)
        label = entry['label']
        note = entry['note']
        clients = entry['clients']
        remaining = (dt - date.today()).days

        if remaining == 0:
            timing = "【本日】"
        elif remaining <= 3:
            timing = f"【{remaining}日後】"
        else:
            timing = f"（{remaining}日後）"

        client_str = format_client_names(clients, max_show=3)
        line = f"{timing} {dt.month}/{dt.day}({weekday}) {label}"
        if note:
            line += f" {note}"
        line += f" — {client_str}"
        lines.append(line)

    return '\n'.join(lines)


# ============================================================
# メイン
# ============================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description='税務カレンダースキル — 顧問先の申告期限カレンダーを管理する',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
例:
  python3 tax_calendar.py --today
  python3 tax_calendar.py --month 2026-05
  python3 tax_calendar.py --client "株式会社ダグトリオ"
  python3 tax_calendar.py --upcoming 30
        """,
    )
    parser.add_argument('--month', metavar='YYYY-MM', help='指定月の期限一覧')
    parser.add_argument('--today', action='store_true', help='今月の期限一覧')
    parser.add_argument('--client', metavar='NAME', help='クライアント名で絞り込み（部分一致）')
    parser.add_argument('--upcoming', type=int, metavar='N', help='今後N日以内の期限')

    args = parser.parse_args()

    rules = load_rules()
    clients = load_clients()

    if not clients:
        print("❌ 顧問先データがありません。references/clients.json を設定してください。")
        print("   参考: SKILL.md の「顧問先データ管理」セクション")
        sys.exit(1)

    if args.client:
        matched = [c for c in clients if args.client in c['name'] or c['name'] in args.client]
        if not matched:
            print(f"⚠️ 「{args.client}」に一致する顧問先が見つかりません")
            available = '\n'.join(f"  - {c['name']}" for c in clients)
            print(f"登録済み顧問先:\n{available}")
            sys.exit(1)
        deadlines = get_client_deadlines(args.client, rules, clients, months_ahead=6)
        print(format_client_output(matched[0], deadlines))

    elif args.upcoming is not None:
        deadlines = get_upcoming_deadlines(args.upcoming, rules, clients)
        print(format_upcoming_output(args.upcoming, deadlines))

    else:
        today = date.today()
        if args.month:
            try:
                year, month = map(int, args.month.split('-'))
            except ValueError:
                print("❌ --month は YYYY-MM 形式で指定してください（例: 2026-05）")
                sys.exit(1)
        else:
            year, month = today.year, today.month

        deadlines = get_month_deadlines(year, month, rules, clients)
        print(format_month_output(year, month, deadlines))


if __name__ == '__main__':
    main()
