"""使い方の画面（web/js/screens/guide.js）の画像を、作り物のデータの画面から作る（日本語の画面＝web/guide/*.webp・英語の画面＝web/guide/en/*.webp）。
画面の見た目を変えたら流し直す。

  .venv-build/Scripts/python.exe tools/make_guide_images.py              日本語と英語の両方を撮る
  .venv-build/Scripts/python.exe tools/make_guide_images.py --lang en    英語だけ（--lang ja で日本語だけ）

- 作り物のデータ（tests/_lib/fixture_data。曲名は Song LB… ・人の名前は Player …）だけを使う。本物のデータ（個人の情報）は使わない。
  画面の守りを試す名前（HTML の字・とても長い名前など）は入れない形で作る（fixture_data.build の tricky=False。2026-12-13 に振り返りの画像の
  1 行目に HTML の字の曲名が写っていたのを直した）。
- ヘッドレスの Edge で画面を開き（tools/cdp.py）、部品の所だけを 2 倍で撮って 1.5 倍に縮め、WebP で保存する（高 DPI の画面でもぼやけにくく、軽い）。
- 撮った画像の大きさ（CSS の px）を出す。guide.js の IMGS の大きさ（言語ごと・縦横の比）と違えば知らせるので、直す
  （tests/unit/test_guide_images.py も画像のファイルの大きさと IMGS を比べる）。
- 英語の画像（多言語の段 2・2026-12-13）: 設定 lang を en にして同じ画面を撮る。言語ごとに作り物のデータを作り直す（撮る前の準備がデータを変えるため）。
  部品を見出しの字で探す所・出力先の字の置き換えは、web/lang/en.json の英語を使う（T）。言語パックのほかの言語の画面も英語の画像を出す（guide.js の img）。
- BeatLeader の設定の画面の画像（web/guide/bl-public-history.png）はここでは作らない（stats.js の howTo の説明）。
- ホームのプロフィールのカード（home-card.webp。カードと数字のタイル）は、一番新しい出力を1回目の取得の時刻にして（tests/e2e の since_export と同じ）
  「前回の出力から」の差が出る形で撮る。出力の記録を足すので、振り返りの画像の後に撮る。
- ScoreSaber の画像（ss-home.webp）は、作り物の ScoreSaber のデータ（fixture_data が作る）でホームを ScoreSaber の表示にして撮る。設定を変えるので最後に撮る。
"""
import base64
import io
import json
import os
import re
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import App, ROOT   # noqa: E402

OUT = ROOT / 'web' / 'guide'
OUT_LANG = {'ja': OUT, 'en': OUT / 'en'}   # 言語ごとの置き場（guide.js の img と同じ）
GUIDE_JS = ROOT / 'web' / 'js' / 'screens' / 'guide.js'
EN_JSON = ROOT / 'web' / 'lang' / 'en.json'
DSF = 2        # 撮る時の倍率
KEEP = 1.5     # 保存する倍率（CSS の px に対して）
WIDTH = 1200   # 画面の幅（CSS の px）
LANG = 'ja'    # 今撮っている言語（shoot が決める）


def T(key, ja):
    """今撮っている言語の画面の字（日本語はコードの既定の文・英語は web/lang/en.json）"""
    if LANG == 'ja':
        return ja
    return json.loads(EN_JSON.read_text(encoding='utf-8'))[key]


# 切り出す部品を返す JS（要素を返す式）。height は切り出す高さの上限（CSS の px）
def CARD(key, ja):
    return "[...document.querySelectorAll('#main section.card')].find(e => e.querySelector('h2')?.textContent === %s)" % json.dumps(T(key, ja), ensure_ascii=False)


# おすすめの画面: 作り物のデータの「作り直すと変わる」の帯を隠し、出力先（テストの一時フォルダ＝この PC のユーザー名が入る）を
# よくある場所の表記に置き換える
# （曲を開くと画面を描き直すので、開いた後に置き換える）
BS_DIR = r'C:\Program Files (x86)\Steam\steamapps\common\Beat Saber'


def REC():
    return ("document.querySelector('.pendBar')?.remove();"
            "document.querySelectorAll('.path').forEach(e => { e.textContent = %s; e.title = ''; });"
            % json.dumps(T('rec.to', '出力先: {p}\\Playlists').replace('{p}', BS_DIR), ensure_ascii=False))
# ホームの ScoreSaber の表示の上の所（切り替え・名前・プロフィールのカードとタイル）だけを1つの枠に入れて撮る
SS_TOP = ("const m = document.getElementById('main'), w = document.createElement('div'); w.id = 'ssShot'; m.prepend(w);"
          "w.append(m.querySelector('.homeSrc'), m.querySelector('.pageHead'), m.querySelector('.homeTop'));")


def since_export(app):
    """一番新しい出力を、作り物のデータの1回目の取得の時刻にする（ホームのカード・タイルに「前回の出力から」の差が出る）"""
    st = app.serve.STORE
    first = st.q1('SELECT MIN(run_at) AS t FROM player_snapshots')['t']
    with st.tx():
        st.conn.execute("INSERT INTO exports(run_id, exported_at, path, method) VALUES(1, ?, 'x', 'write')", (first,))


def ss_home(app):
    """作り物の ScoreSaber の自分を選び、ScoreSaber のセットを足して出力し、ホームを ScoreSaber の表示にする（目標は作り物にいる 10位）"""
    s = app.serve
    s.SETTINGS.update({'ss_player_id': app.info['ss_id']})
    sid = s._api_presets_add({'name': 'ScoreSaber', 'copyFrom': 'p1', 'source': 'ss'})['id']
    s._api_export_file({'preset': sid})
    s.SETTINGS.update({'home_source': 'ss', 'ss_target_country_rank': 10})


SHOTS = [
    # (ファイル名, 画面, 準備の JS, 部品（字か、今の言語で字を作る関数）, 高さの上限[, 開く前の準備（Python。app を受ける）])
    ('rec.webp', 'recommend', None, "document.querySelector('.recMain')", 640),
    ('rec-open.webp', 'recommend', "document.querySelectorAll('.recList .recRow:not(.head) .songName')[1].click();",
     "document.querySelectorAll('.recList .recItem')[1]", 620),
    ('home-review.webp', 'home', None, lambda: CARD('home.review', '前回のプレイリストの結果'), 520),
    ('home-changes.webp', 'home', None, lambda: CARD('home.changes', '前回からの変化'), 400),
    ('home-card.webp', 'home', None, "document.querySelector('.homeTop')", 400, since_export),   # 出力の記録を足すので振り返りの後
    ('ss-home.webp', 'home', SS_TOP, "document.getElementById('ssShot')", 400, ss_home),   # 設定を変えるので最後
]


def settle(app):
    """カバー画像（見えたら読む data-src）を全部読ませて、読み終えるまで待つ"""
    app.js("document.querySelectorAll('img[data-src]').forEach(i => { i.src = i.dataset.src; })")
    app.until("[...document.images].every(i => i.complete)", timeout=10, what='画像')
    app.wait(0.4)


def grab(app, expr, max_h):
    r = app.js(f"(() => {{ const e = {expr}; if(!e) return null; const b = e.getBoundingClientRect();"
               " return {x: b.left, y: b.top, w: b.width, h: b.height}; })()")
    if not r:
        raise SystemExit(f'部品が見つかりません: {expr}')
    clip = {'x': r['x'], 'y': r['y'], 'width': r['w'], 'height': min(r['h'], max_h), 'scale': 1}
    data = app.call('Page.captureScreenshot', format='png', clip=clip, captureBeyondViewport=True)['data']
    im = Image.open(io.BytesIO(base64.b64decode(data))).convert('RGB')
    w, h = round(clip['width'] * KEEP), round(clip['height'] * KEEP)
    return im.resize((w, h), Image.LANCZOS), (round(clip['width']), round(clip['height']))


def sizes(js_text):
    """guide.js の IMGS → {ファイル名: {'ja': (幅, 高さ), 'en': (幅, 高さ)}}（tests/unit/test_guide_images.py も使う）"""
    out = {}
    for m in re.finditer(r"'([\w.-]+\.webp)':\s*\[\[(\d+),\s*(\d+)\],\s*\[(\d+),\s*(\d+)\]\]", js_text):
        out[m.group(1)] = {'ja': (int(m.group(2)), int(m.group(3))), 'en': (int(m.group(4)), int(m.group(5)))}
    return out


def shoot(lang):
    """1 つの言語の画像を全部撮る → 大きさが guide.js と違った数"""
    global LANG
    LANG = lang
    out = OUT_LANG[lang]
    out.mkdir(parents=True, exist_ok=True)
    want = sizes(GUIDE_JS.read_text(encoding='utf-8'))
    bad = 0
    with App(width=WIDTH, height=900, tricky=False) as app:   # 守りを試す曲名（HTML の字など）を画像に写さない
        if lang != 'ja':
            s = app.serve.SETTINGS
            s.update({'lang': lang})   # 表示言語（作り物のデータの設定ファイル。テストの「自動」は日本語）
            # 作り物のデータの最初のセットの名前は日本語（スタンダード）。英語で始めた人と同じ英語の名前にする（振り返りの見出しの右に出る）
            from core import settings as settings_mod
            for p in s.presets():
                if p['name'] == settings_mod.FIRST_NAME:
                    s.rename_preset(p['id'], settings_mod.NAMES['en']['first'])
        # 縦に長い画面でも全部が見えるよう窓を高くする（#main の中のスクロールは撮れないため）
        app.call('Emulation.setDeviceMetricsOverride', width=WIDTH, height=3000, deviceScaleFactor=DSF, mobile=False)
        for name, screen, prep, expr, max_h, *py in SHOTS:
            if py:
                py[0](app)
            app.open(screen)
            if prep:
                app.js(prep)
                app.wait(0.4)
            if screen == 'recommend':
                app.js(REC())
            settle(app)
            # この PC の場所・ユーザー名が画面に残っていないか（画像は exe と GitHub で配る）
            for secret in {str(Path.home()), Path.home().name, os.environ.get('USERNAME', '')} - {''}:
                if app.js(f"document.getElementById('main').innerText.includes({json.dumps(secret)})"):
                    raise SystemExit(f'{lang}/{name}: 画面にこの PC の情報（{secret}）が出ています。準備の JS で隠してください')
            im, (cw, ch) = grab(app, expr() if callable(expr) else expr, max_h)
            path = out / name
            im.save(path, 'WEBP', quality=88, method=6)
            w = want.get(name, {}).get(lang)
            note = ''
            if not w:
                note = '  ← guide.js の IMGS にありません'
            elif abs(w[0] / w[1] - cw / ch) > 0.01:
                note = f'  ← guide.js の IMGS の大きさ（{w[0]}×{w[1]}）を {cw}×{ch} に直す'
                bad += 1
            print(f'{lang}/{name}: {cw}×{ch}（CSS の px）・{path.stat().st_size // 1024}KB{note}')
        for ln in app.errors():
            print('  ' + ln)
    return bad


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='使い方の画面の画像を撮る（web/guide/・web/guide/en/）')
    ap.add_argument('--lang', choices=('ja', 'en', 'all'), default='all', help='撮る言語（既定は両方）')
    a = ap.parse_args(argv)
    bad = 0
    for lang in (('ja', 'en') if a.lang == 'all' else (a.lang,)):
        bad += shoot(lang)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
