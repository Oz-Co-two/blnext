# 手元（Beat Saber のフォルダ）にある曲を鳴らす（web/js/player.js・core/local_songs.py）: 画像の ▶ と、下の操作の帯。
# 曲のフォルダと音は作り物（_lib/fakesongs.py。音は無音。テストの Edge は音を出さない＝--mute-audio）。崩れは test_screens.py の STATES（player・playerDialog）
import os
import time

import pytest

from fakesongs import AUDIO, first_songs, press_play, put_songs
from test_screens import open_practice, practice_list

ST = "(()=>{const x=%s; return x && {paused:x.paused, at:x.currentTime, len:x.duration, vol:x.volume, src:new URL(x.src).pathname, ended:x.ended};})()" % AUDIO
# ▶ のある枠の曲の hash・鳴らしている印のある枠
PLAYABLE = "[...document.querySelectorAll('.coverBox')].filter(b=>b.querySelector('.playBtn')).map(b=>b.dataset.hash)"
PLAYING = "[...new Set([...document.querySelectorAll('.coverBox.playing')].map(b=>b.dataset.hash))]"


def bar(ui):
    """操作の帯の字（出ていなければ None）"""
    return ui.js("(()=>{const p=document.getElementById('player'); return p && {name:p.querySelector('.plName').textContent, at:p.querySelector('.plAt').textContent,"
                 " len:p.querySelector('.plLen').textContent, on:p.querySelector('.plToggle').classList.contains('on'), tip:p.querySelector('.plToggle').title};})()")


def set_range(ui, sel, v):
    """つまみを v に動かして離す"""
    ui.js("(()=>{const p=document.querySelector('%s'); p.value=%s; for(const n of ['input','change']) p.dispatchEvent(new Event(n,{bubbles:true}));})(); true" % (sel, v))


def test_play_only_local_songs(ui):
    """▶ は手元にある曲だけ。▶ を押すと試聴の始まりから鳴り、行の欄は開かない。画像の大きさ・行の高さは変わらない"""
    ids = first_songs(ui, 3)
    sizes = ("[...document.querySelectorAll('#main .recItem')].slice(0,5).map(r=>[r,r.querySelector('.songCover')].map(e=>{const b=e.getBoundingClientRect();"
             " return [b.width,b.height];}))")
    ui.open('recommend')
    assert ui.js("document.querySelectorAll('.playBtn').length") == 0 and bar(ui) is None
    before = ui.js(sizes)
    hs = put_songs(ui, ids)
    ui.open('recommend')
    ui.until("document.querySelectorAll('.playBtn').length===3")
    assert ui.js(PLAYABLE) == [hs[i] for i in ids]
    assert ui.js(sizes) == before
    press_play(ui, '#main')
    st = ui.js(ST)
    assert 12 <= st['at'] < 20 and st['len'] == 40 and st['vol'] == 0.3 and st['src'].startswith('/song/')
    b = bar(ui)
    assert b['name'].startswith('とても長い曲の名前のテスト') and b['len'] == '0:40' and b['on'] and b['tip'] == '一時停止' and b['at'].startswith('0:1')
    assert ui.js(PLAYING) == [hs[ids[0]]]
    assert ui.js("document.querySelectorAll('.reasons').length") == 0 and not ui.js("!!document.querySelector('.recRow.sel')")
    ui.click_sel('#main .playBtn', index=0)                     # もう一度押すと止まる。また押すと続きから
    assert ui.js(AUDIO + '.paused') and not bar(ui)['on'] and bar(ui)['tip'] == '再生'
    ui.click_sel('#player .plToggle')
    assert not ui.js(AUDIO + '.paused')


def test_one_song_at_a_time_and_across_screens(ui):
    """別の曲を押したら替わる（HTML のタグに見える名前は文字のまま）。画面を切り替えても鳴り続け、戻っても印が付いている。✕ でやめる"""
    ids = first_songs(ui, 3)
    hs = put_songs(ui, ids)
    ui.open('recommend')
    press_play(ui, '#main', 0)
    src = ui.js(ST)['src']
    ui.click_sel('#main .playBtn', index=1)
    ui.until("%s.src.indexOf('%s')<0 && !%s.paused && %s.currentTime>0" % (AUDIO, src, AUDIO, AUDIO))
    assert ui.js("document.querySelectorAll('audio').length") == 1 and ui.js(PLAYING) == [hs[ids[1]]]
    assert bar(ui)['name'] == '<img src=x onerror="window.__xss=1">' and ui.js('window.__xss') is None
    at = ui.js(ST)['at']
    for name in ('ホーム', '設定', 'プレイリスト'):
        ui.click_sel('#nav button', text=name)
        ui.until("!document.body.dataset.busy")
    ui.until("%s.currentTime>%s && !%s.paused" % (AUDIO, at, AUDIO))
    assert ui.js(PLAYING) == [hs[ids[1]]] and ui.js("document.querySelector('.coverBox.playing .playBtn').classList.contains('on')")
    ui.click_sel('#player .plClose')
    assert bar(ui) is None and ui.js(PLAYING) == [] and ui.js("document.querySelectorAll('.playBtn').length") == 3
    assert ui.js("getComputedStyle(document.body).getPropertyValue('--playH')") == ''
    press_play(ui, '#main', 2)                                  # 閉じた後も、また鳴らせる
    assert bar(ui)['name'] == 'Local ' + ids[2]


def test_stops_at_the_end_and_seeks(ui):
    """終わったら止まる（次の曲へ進まない）。つまみで頭にも戻せる"""
    hs = put_songs(ui, first_songs(ui, 2))
    ui.open('recommend')
    press_play(ui, '#main')
    src = ui.js(ST)['src']
    set_range(ui, '.plPos', 39)
    ui.until(AUDIO + '.ended', what='終わり')
    ui.wait(0.3)
    st = ui.js(ST)
    assert st['paused'] and st['src'] == src and not bar(ui)['on'] and ui.js(PLAYING) == [list(hs.values())[0]]
    set_range(ui, '.plPos', 0)
    ui.until(AUDIO + '.currentTime<1')
    assert bar(ui)['at'] == '0:00'
    ui.click_sel('#player .plToggle')
    ui.until("%s.currentTime>0 && %s.currentTime<5 && !%s.paused" % (AUDIO, AUDIO, AUDIO))


def test_big_file_seeks_by_range(ui, monkeypatch):
    """大きな音のファイルは、飛んだ先だけを読みに来る（Range）"""
    ids = first_songs(ui, 1)
    put_songs(ui, ids, wav_id=ids[0])
    asked, real = [], ui.serve.Handler._song_audio
    monkeypatch.setattr(ui.serve.Handler, '_song_audio', lambda self, t: asked.append(self.headers.get('Range')) or real(self, t))
    ui.open('recommend')
    press_play(ui, '#main')
    assert ui.js(ST)['len'] == 60
    set_range(ui, '.plPos', 55)
    ui.until("%s.currentTime>55 && %s.readyState>=3" % (AUDIO, AUDIO))
    assert asked[0] == 'bytes=0-' and all(x and x.startswith('bytes=') for x in asked)
    assert any(int(x[6:].split('-')[0]) > 8_000_000 for x in asked[1:]), asked


def test_keyboard_does_not_mix_with_list_keys(ui):
    """▶ にフォーカスしてスペース・Enter を押すと鳴る・止まるだけ（一覧のスペース＝固定・Enter＝開くにならない）"""
    ids = first_songs(ui, 2)
    put_songs(ui, ids)
    ui.open('recommend')
    ui.click_sel('#main .recItem .num', index=1)                # 行を選んで開いた
    assert ui.js("document.querySelectorAll('.reasons').length") == 1
    ui.js("document.querySelectorAll('#main .playBtn')[1].focus({preventScroll:true}); true")
    ui.key(' ')
    ui.until("!!%s && !%s.paused && %s.currentTime>0" % (AUDIO, AUDIO, AUDIO))
    for kind in ('keyDown', 'keyUp'):                           # ui.key の Enter は文字の入力（text）が無く、ボタンを押したことにならない
        ui.call('Input.dispatchKeyEvent', type=kind, key='Enter', code='Enter', windowsVirtualKeyCode=13, **({'text': '\r'} if kind == 'keyDown' else {}))
    ui.until(AUDIO + '.paused')
    assert ui.js("document.querySelectorAll('.reasons').length") == 1
    assert ui.serve.STORE.q1("SELECT COUNT(*) AS n FROM user_marks")['n'] == 0


def test_label_mark_stays(ui):
    """小さな画面の曲の行（押すと取り込みの印が変わるラベル）の ▶ は、印を変えない。帯が出ても小さな画面は開いたまま"""
    put_songs(ui, first_songs(ui, 3))
    practice_list(ui)
    open_practice(ui, 1)
    ui.click_sel('.prFromSets')
    ui.until("document.querySelectorAll('.prSetsDlg .playBtn').length===3")
    press_play(ui, '.prSetsDlg', 1)
    ui.key(' ')
    assert ui.js("document.querySelectorAll('.prSetsDlg input:checked').length") == 0 and ui.js(AUDIO + '.paused')
    ui.click_sel('.prSetsDlg .prPickName', index=1)             # 行のほかの所では今までどおり変わる
    assert ui.js("document.querySelectorAll('.prSetsDlg input:checked').length") == 1


@pytest.mark.parametrize('screen,rows', [('home', 'ul.chg li.chgImp'), ('home', '.revTable tbody tr'), ('similar', '.simCmp tbody tr')])
def test_other_screens(ui, screen, rows):
    """ホームの2か所・似ている人の共通曲: ▶ を押しても「自分のリプレイ」の行は開かない"""
    put_songs(ui, ['LB%03d' % i for i in range(1, 60)][:40])
    ui.open(screen)
    if screen == 'similar':
        ui.click_sel('table.list tbody tr', index=0)
    ui.until("!!document.querySelector('%s .playBtn')" % rows)
    press_play(ui, rows)
    assert ui.js("document.querySelectorAll('.replayLine').length") == 0
    assert ui.js(PLAYING + '.length') == 1


@pytest.mark.parametrize('rows', ['ul.chg li.chgImp', '.revTable tbody tr'])
def test_home_hides_the_button_until_hover(ui, rows):
    """ホームの2か所は切り取って載せるので、▶ は行にマウスを乗せた時・キーで選んだ時・鳴らしている曲だけに見せる"""
    put_songs(ui, ['LB%03d' % i for i in range(1, 60)][:40])
    ui.open('home')
    ui.until("!!document.querySelector('%s .playBtn')" % rows)
    shown = "getComputedStyle(document.querySelector('%s .playBtn')).opacity" % rows
    ui.call('Input.dispatchMouseEvent', type='mouseMoved', x=2, y=2)
    ui.until(shown + "==='0'", what='乗せる前は見せない')
    at = ui.js("(()=>{const e=document.querySelector('%s .playBtn').closest('li,tr'); e.scrollIntoView({block:'center'}); "
               "const r=e.getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height/2];})()" % rows)
    ui.call('Input.dispatchMouseEvent', type='mouseMoved', x=at[0], y=at[1])
    ui.until(shown + "==='1'", what='乗せると見える')
    ui.call('Input.dispatchMouseEvent', type='mouseMoved', x=2, y=2)
    ui.until(shown + "==='0'")
    ui.js("document.querySelector('%s .playBtn').focus({preventScroll:true}); true" % rows)
    ui.until(shown + "==='1'", what='キーで選ぶと見える')


def test_volume_is_remembered(ui):
    """音の大きさは設定に覚え、開き直しても（ポートが変わっても）同じ大きさで鳴る。動かしている間は音だけ変える"""
    put_songs(ui, first_songs(ui, 1))
    ui.open('recommend')
    press_play(ui, '#main')
    ui.js("(()=>{const p=document.querySelector('.plVol'); p.value=70; p.dispatchEvent(new Event('input'));})(); true")
    assert ui.js(ST)['vol'] == 0.7 and ui.serve.SETTINGS.get('play_volume') == 30
    set_range(ui, '.plVol', 55)
    end = time.time() + 5
    while ui.serve.SETTINGS.get('play_volume') != 55 and time.time() < end:
        ui.wait(0.05)
    ui.open('recommend')
    press_play(ui, '#main')
    assert ui.js(ST)['vol'] == 0.55 and ui.js("document.querySelector('.plVol').value") == '55'


def test_asks_once_per_screen(ui, monkeypatch):
    """手元の曲を聞くのは画面を開いた時だけ（行の描き直しでは聞かない）。一覧が来るのは変わった時だけ"""
    put_songs(ui, first_songs(ui, 3))
    asked, real = [], ui.serve.API['songs/local']
    monkeypatch.setitem(ui.serve.API, 'songs/local', lambda body: asked.append(real(body)) or asked[-1])
    ui.open('recommend')
    ui.until("document.querySelectorAll('.playBtn').length===3")
    for i in (0, 1, 0, 1):
        ui.click_sel('#main .recItem .num', index=i)            # 開く・閉じるたびに一覧を描き直す
    assert ui.js("document.querySelectorAll('.playBtn').length") == 3 and len(asked) == 1
    ui.click_sel('#nav button', text='ホーム')
    ui.until("!document.body.dataset.busy")
    end = time.time() + 10
    while len(asked) < 2 and time.time() < end:   # 重い時は、聞くのが少し遅れる
        time.sleep(0.05)
    ui.wait(0.2)                                  # 2回より多く聞かないか
    assert len(asked) == 2 and 'hashes' in asked[0] and 'hashes' not in asked[1]


def test_marks_appear_when_ready(ui, monkeypatch):
    """まだ調べている間は ▶ が出ないだけで画面は使え、調べ終わったら、出ている画像・後から見えた画像に付く"""
    hs = put_songs(ui, first_songs(ui, 12))
    ready = []

    def local(body):
        return {'gen': 1, 'running': False, 'hashes': list(hs.values())} if ready else {'gen': 0, 'running': True, 'hashes': []}
    monkeypatch.setitem(ui.serve.API, 'songs/local', local)
    ui.resize(1280, 600)
    ui.open('recommend')
    assert ui.js("document.querySelectorAll('.recItem').length") > 5 and ui.js("document.querySelectorAll('.playBtn').length") == 0
    ready.append(1)
    ui.until("document.querySelectorAll('#main .recItem .playBtn').length===12")


def test_missing_file(ui):
    """押した時に曲が消えていた: 知らせを出し、▶ が消える。ほかの曲はそのまま鳴る"""
    ids = first_songs(ui, 2)
    put_songs(ui, ids)
    ui.open('recommend')
    ui.until("document.querySelectorAll('.playBtn').length===2")
    d = os.path.join(ui.serve.SETTINGS.get('beat_saber_dir'), 'Beat Saber_Data', 'CustomLevels', 'folder ' + ids[0])
    os.remove(os.path.join(d, 'song.egg'))
    ui.click_sel('#main .playBtn', index=0)
    ui.until("document.getElementById('toast').classList.contains('err')")
    assert '再生できませんでした' in ui.js("document.getElementById('toast').textContent") and bar(ui) is None
    for n in os.listdir(d):
        os.remove(os.path.join(d, n))
    os.rmdir(d)
    ui.click_sel('#main .playBtn', index=0)
    ui.until("document.querySelectorAll('.playBtn').length===1", what='消えた曲の ▶ が消える')
    assert '見つかりませんでした' in ui.js("document.getElementById('toast').textContent")
    press_play(ui, '#main')
    assert bar(ui)['name'].startswith('<img')


def test_broken_audio(ui):
    """音の頭の印はあるが中身が壊れている: 帯を閉じて知らせを出す"""
    ids = first_songs(ui, 1)
    put_songs(ui, ids)
    p = os.path.join(ui.serve.SETTINGS.get('beat_saber_dir'), 'Beat Saber_Data', 'CustomLevels', 'folder ' + ids[0], 'song.egg')
    with open(p, 'wb') as f:
        f.write(b'OggS' + b'broken' * 1000)
    ui.open('recommend')
    ui.click_sel('#main .playBtn')
    ui.until("document.getElementById('toast').classList.contains('err')")
    assert bar(ui) is None and '再生できませんでした' in ui.js("document.getElementById('toast').textContent")


@pytest.mark.parametrize('width,height,scale', ((1280, 900, 100), (960, 640, 145)))
def test_bar_overlaps_nothing(ui, width, height, scale):
    """帯は画面の下の端にぴったり収まり、本文・小さな画面・下の知らせと重ならない（最小の窓・文字最大でも）"""
    ui.serve.SETTINGS.update({'ui_scale': scale})
    put_songs(ui, first_songs(ui, 2))
    ui.resize(width, height)
    ui.open('recommend')
    press_play(ui, '#main')
    ui.click_sel('.presetTab.add')
    ui.js("import('/js/main.js').then(m=>{m.toast('知らせ '.repeat(20), 'err'); return 1;})")
    ui.wait(0.4)
    r = ui.js("(()=>{const q=s=>{const b=document.querySelector(s).getBoundingClientRect(); return [b.top,b.bottom];};"
              " return {bar:q('#player'), main:q('#main'), back:q('.modalBack'), dlg:q('.modal'), toast:q('#toast'), h:innerHeight};})()")
    top = r['bar'][0]
    assert abs(r['bar'][1] - r['h']) <= 1 and r['main'][1] <= top + 1 and r['dlg'][1] <= top + 1 and r['toast'][1] < top and r['dlg'][0] >= 0, r
    ui.click_sel('#player .plToggle')                           # 小さな画面が開いていても押せる
    assert ui.js(AUDIO + '.paused') and ui.js("!!document.querySelector('.modal')")


def test_language_switch(ui):
    """鳴らしている間に言語を切り替えると、帯の字も変わる"""
    put_songs(ui, first_songs(ui, 1))
    ui.open('recommend')
    press_play(ui, '#main')
    ui.serve.SETTINGS.update({'lang': 'en'})
    ui.js("import('/js/main.js').then(m=>m.reload()).then(()=>1)")
    ui.until("document.querySelector('.plVolBox').textContent==='Volume'")
    assert bar(ui)['tip'] == 'Pause' and ui.js("document.querySelector('.playBtn').title") == 'Pause'
