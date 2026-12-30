"""Parse only individual BTC alerts, never welcome messages or example calls."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')


def parse(text, sent):
    clean = ' '.join(text.replace('\ufe0f', '').split())
    signal = re.match(r'^(?:🚨 *)?SIGNAL: (UP|DOWN) *\(Kalshi 15-min\)', clean)
    if not signal or 'RESULT:' in clean or clean.count('SIGNAL:') != 1:
        return None
    close = re.search(r'Window closes at (\d{1,2}:\d\d [AP]M) ET', clean)
    end = (int(sent) // 900 + 1) * 900
    if not close or datetime.fromtimestamp(end, ET).strftime('%I:%M %p').lstrip('0') != close[1].lstrip('0'):
        return None
    price = re.search(r'Market price \(' + signal[1] + r'\): *\$([01]\.\d\d)\b', clean)
    return dict(end=end, sent=int(sent), side=signal[1], price=float(price[1]) if price else None)


def result(text):
    clean = ' '.join(text.replace('\ufe0f', '').split())
    match = re.match(r'^(?:[✅❌🔴] *)?RESULT: (WIN|LOSS) *\(Kalshi 15-min\).*?Called: (UP|DOWN) → Closed: (UP|DOWN)', clean)
    if match and ((match[1] == 'WIN') == (match[2] == match[3])):
        return match[2], match[3]


def record(db, sender, message_id, sent, text):
    if sender != 8897149151:
        return
    db.execute("""CREATE TABLE IF NOT EXISTS alerts(
        end INTEGER PRIMARY KEY, msg INTEGER UNIQUE, sent INTEGER,
        side TEXT, price REAL, actual TEXT, result_id INTEGER UNIQUE)""")
    row = parse(text, sent)
    if row:
        db.execute("""INSERT OR IGNORE INTO alerts(end,msg,sent,side,price)
                    VALUES(:end,:msg,:sent,:side,:price)""", dict(row, msg=message_id))
    else:
        pair = result(text)
        if pair and int(sent) % 900 < 300:
            db.execute("""UPDATE OR IGNORE alerts SET actual=?,result_id=?
                         WHERE end=? AND side=? AND actual IS NULL AND msg<?""",
                       (pair[1], message_id, int(sent)//900*900, pair[0], message_id))
