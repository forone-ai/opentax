#!/usr/bin/env python3
"""
税務申告期限計算スクリプト（標準ライブラリのみ版）

使用方法:
    python3 calculate_deadline.py <起算日> "<期限ルール>"

例:
    python3 calculate_deadline.py 2025-11-01 "2ヶ月以内"
    python3 calculate_deadline.py 2025-12-31 "翌月10日"
    python3 calculate_deadline.py 2026-01-01 "3月15日"

更新手順:
    1. 毎年2月に内閣府ページを確認
       https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html
    2. 春分・秋分の日は国立天文台発表を確認
    3. JAPANESE_HOLIDAYS を更新

最終更新: 2026-01-13
確認済み年: 2026年, 2027年
"""

import sys
import re
import calendar
from datetime import datetime, date, timedelta

# ============================================
# 日本の祝日データ（2026年〜2027年）
# ============================================
JAPANESE_HOLIDAYS = {
    # 2026年（令和8年）
    '2026-01-01': '元日',
    '2026-01-12': '成人の日',
    '2026-02-11': '建国記念の日',
    '2026-02-23': '天皇誕生日',
    '2026-03-20': '春分の日',
    '2026-04-29': '昭和の日',
    '2026-05-03': '憲法記念日',
    '2026-05-04': 'みどりの日',
    '2026-05-05': 'こどもの日',
    '2026-05-06': '振替休日',
    '2026-07-20': '海の日',
    '2026-08-11': '山の日',
    '2026-09-21': '敬老の日',
    '2026-09-22': '国民の休日',
    '2026-09-23': '秋分の日',
    '2026-10-12': 'スポーツの日',
    '2026-11-03': '文化の日',
    '2026-11-23': '勤労感謝の日',
    
    # 2027年（令和9年）
    '2027-01-01': '元日',
    '2027-01-11': '成人の日',
    '2027-02-11': '建国記念の日',
    '2027-02-23': '天皇誕生日',
    '2027-03-21': '春分の日',
    '2027-03-22': '振替休日',
    '2027-04-29': '昭和の日',
    '2027-05-03': '憲法記念日',
    '2027-05-04': 'みどりの日',
    '2027-05-05': 'こどもの日',
    '2027-07-19': '海の日',
    '2027-08-11': '山の日',
    '2027-09-20': '敬老の日',
    '2027-09-23': '秋分の日',
    '2027-10-11': 'スポーツの日',
    '2027-11-03': '文化の日',
    '2027-11-23': '勤労感謝の日',
}

# 曜日名
WEEKDAY_NAMES = ['月', '火', '水', '木', '金', '土', '日']


def format_date(d: date) -> str:
    """日付を YYYY-MM-DD 形式にフォーマット"""
    return d.strftime('%Y-%m-%d')


def get_weekday_name(d: date) -> str:
    """曜日名を取得"""
    return WEEKDAY_NAMES[d.weekday()]


def is_weekend(d: date) -> bool:
    """土日かどうか判定"""
    return d.weekday() >= 5  # 5=土, 6=日


def is_national_holiday(d: date) -> bool:
    """祝日かどうか判定"""
    return format_date(d) in JAPANESE_HOLIDAYS


def get_holiday_name(d: date) -> str | None:
    """祝日名を取得"""
    return JAPANESE_HOLIDAYS.get(format_date(d))


def is_year_end_new_year(d: date) -> bool:
    """年末年始（12/29〜1/3）かどうか判定"""
    if d.month == 12 and d.day >= 29:
        return True
    if d.month == 1 and d.day <= 3:
        return True
    return False


def is_holiday(d: date) -> bool:
    """休日（税務署閉庁日）かどうか判定"""
    return is_weekend(d) or is_national_holiday(d) or is_year_end_new_year(d)


def get_holiday_type(d: date) -> str | None:
    """休日の種類を取得"""
    if d.weekday() == 5:
        return '土曜日'
    if d.weekday() == 6:
        return '日曜日'
    holiday_name = get_holiday_name(d)
    if holiday_name:
        return holiday_name
    if is_year_end_new_year(d):
        return '年末年始'
    return None


def get_next_business_day(d: date) -> date:
    """翌営業日を取得"""
    result = d
    while is_holiday(result):
        result += timedelta(days=1)
    return result


def add_months(d: date, months: int) -> date:
    """月を加算"""
    year = d.year + (d.month + months - 1) // 12
    month = (d.month + months - 1) % 12 + 1
    
    # 月末日の調整（例: 1/31 + 1ヶ月 = 2/28）
    last_day_of_month = calendar.monthrange(year, month)[1]
    day = min(d.day, last_day_of_month)
    
    return date(year, month, day)


def parse_rule(base_date: date, rule: str) -> date:
    """
    期限ルールを解析して期限日を計算
    
    対応ルール:
    - "Xヶ月以内" / "Xか月以内" → base_date + Xヶ月 - 1日
    - "翌月X日" → 翌月のX日
    - "X月Y日" → その年のX月Y日（または翌年）
    - "X日以内" → base_date + X日 - 1日
    """
    rule = rule.strip()
    
    # パターン1: Xヶ月以内 / X月以内
    match = re.match(r'(\d+)[ヶか]?月以内', rule)
    if match:
        months = int(match.group(1))
        # 「2ヶ月以内」= 起算日から2ヶ月後の応当日の前日まで
        # 例: 11/1 起算 → 12/31 が期限
        result = add_months(base_date, months)
        result -= timedelta(days=1)
        return result
    
    # パターン2: 翌月X日
    match = re.match(r'翌月(\d+)日', rule)
    if match:
        day = int(match.group(1))
        next_month = add_months(base_date, 1)
        last_day = calendar.monthrange(next_month.year, next_month.month)[1]
        day = min(day, last_day)
        return date(next_month.year, next_month.month, day)
    
    # パターン3: X月Y日（確定日）
    match = re.match(r'(\d+)月(\d+)日', rule)
    if match:
        month = int(match.group(1))
        day = int(match.group(2))
        year = base_date.year
        
        # 起算日より前の月日なら翌年
        target = date(year, month, day)
        if target < base_date:
            target = date(year + 1, month, day)
        
        return target
    
    # パターン4: X日以内
    match = re.match(r'(\d+)日以内', rule)
    if match:
        days = int(match.group(1))
        return base_date + timedelta(days=days - 1)
    
    raise ValueError(f"未対応の期限ルール: {rule}")


def calculate_deadline(base_date_str: str, rule: str) -> dict:
    """
    税務申告期限を計算
    
    Args:
        base_date_str: 起算日（YYYY-MM-DD形式）
        rule: 期限ルール（例: "2ヶ月以内", "翌月10日"）
    
    Returns:
        計算結果の辞書
    """
    # 起算日をパース
    try:
        base_date = datetime.strptime(base_date_str, '%Y-%m-%d').date()
    except ValueError:
        raise ValueError(f"起算日の形式が不正です: {base_date_str}（YYYY-MM-DD形式で指定）")
    
    # 期限日を計算
    raw_deadline = parse_rule(base_date, rule)
    
    # 休日調整
    adjusted_deadline = get_next_business_day(raw_deadline)
    was_adjusted = raw_deadline != adjusted_deadline
    
    # 結果を構築
    result = {
        'base_date': format_date(base_date),
        'rule': rule,
        'raw_deadline': format_date(raw_deadline),
        'raw_deadline_weekday': get_weekday_name(raw_deadline),
        'adjusted_deadline': format_date(adjusted_deadline),
        'adjusted_deadline_weekday': get_weekday_name(adjusted_deadline),
        'was_adjusted': was_adjusted,
    }
    
    if was_adjusted:
        result['adjustment_reason'] = get_holiday_type(raw_deadline)
        
        # 連続休日の場合、すべての休日をリスト
        holidays_skipped = []
        d = raw_deadline
        while d < adjusted_deadline:
            holidays_skipped.append({
                'date': format_date(d),
                'weekday': get_weekday_name(d),
                'type': get_holiday_type(d),
            })
            d += timedelta(days=1)
        result['holidays_skipped'] = holidays_skipped
    
    return result


def main():
    """メイン関数"""
    if len(sys.argv) < 3:
        print("使用方法: python3 calculate_deadline.py <起算日> \"<期限ルール>\"")
        print()
        print("例:")
        print("  python3 calculate_deadline.py 2025-11-01 \"2ヶ月以内\"")
        print("  python3 calculate_deadline.py 2025-12-31 \"翌月10日\"")
        print("  python3 calculate_deadline.py 2026-01-01 \"3月15日\"")
        sys.exit(1)
    
    base_date_str = sys.argv[1]
    rule = sys.argv[2]
    
    try:
        result = calculate_deadline(base_date_str, rule)
        
        # 結果を出力
        print("=" * 50)
        print("【税務申告期限計算結果】")
        print("=" * 50)
        print(f"起算日:     {result['base_date']}")
        print(f"期限ルール: {result['rule']}")
        print()
        print(f"計算上の期限日: {result['raw_deadline']}（{result['raw_deadline_weekday']}曜日）")
        
        if result['was_adjusted']:
            print()
            print(f"⚠️ 休日のため繰り下げ")
            print(f"   理由: {result['adjustment_reason']}")
            if 'holidays_skipped' in result:
                for h in result['holidays_skipped']:
                    print(f"   - {h['date']}（{h['weekday']}）: {h['type']}")
        
        print()
        print(f"📅 法定申告期限: {result['adjusted_deadline']}（{result['adjusted_deadline_weekday']}曜日）")
        print("=" * 50)
        
    except ValueError as e:
        print(f"エラー: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
