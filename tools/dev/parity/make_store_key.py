"""5Bの線の置き場へ書く鍵と署名の見本（案-PC-7、2026-12-13）を作る・確かめる。

同じ式が3か所にある：tools/video_collect/course_sync.py（PC）、tools/home_telemetry/live_bridge.py（5B）、
tools/home_telemetry/home.html（スマホの操作のページ）。ここでは実装を読まず、標準ライブラリの hmac だけで期待を作る。
  鍵   store_key = HMAC-SHA256(合言葉, "ecologger-5b-store") の16進
  署名 sig       = HMAC-SHA256(鍵, f"{t}|{kind}|{text}") の16進（text は UTF-8）
合言葉は作りもの（本物ではない）。

    python tools/dev/parity/make_store_key.py           # store_key.json を書く
    python tools/dev/parity/make_store_key.py --check   # 書いてあるものと同じか
"""
import hashlib
import hmac
import json
import sys
from pathlib import Path

OUT = Path(__file__).with_name('store_key.json')
SECRETS = [bytes(range(32)).hex(), 'ff' * 32, '0123456789abcdef' * 4]
MESSAGES = [
    (1765580000000, 'course', '{"name":"作手","updated":1}'),
    (1765580001234, 'line', '{"lat":35.0,"lon":137.0,"bearing":90,"width":20}'),
    (0, 'course', ''),
    (1765580009999, 'line', 'ちょうど ascii と 日本語 と "quote" と \\ と 改行\nのまじり'),
]


def build():
    cases = []
    for secret in SECRETS:
        key = hmac.new(bytes.fromhex(secret), b'ecologger-5b-store', hashlib.sha256).hexdigest()
        sigs = [{'t': t, 'kind': kind, 'text': text,
                 'sig': hmac.new(bytes.fromhex(key), f'{t}|{kind}|{text}'.encode('utf-8'), hashlib.sha256).hexdigest()}
                for t, kind, text in MESSAGES]
        cases.append({'secret': secret, 'store_key': key, 'sigs': sigs})
    return {'about': '5Bの線の置き場へ書く鍵と署名（tools/dev/parity/make_store_key.py が作る。合言葉は作りもの）', 'cases': cases}


def main():
    text = json.dumps(build(), ensure_ascii=False, indent=1) + '\n'
    if '--check' in sys.argv[1:]:
        same = OUT.read_bytes().decode('utf-8').replace('\r\n', '\n') == text
        print(('同じ：' if same else '違う：') + str(OUT))
        return 0 if same else 1
    OUT.write_bytes(text.encode('utf-8'))
    print('書いた：' + str(OUT))
    return 0


if __name__ == '__main__':
    sys.exit(main())
