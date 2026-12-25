# ホームの画面: 欄の並び（カードとタイル → 前回からの変化 → 上下の人と分布 → 前回のプレイリストの結果）、前回のプレイリストの結果
# （2段の見出しの表・このリストの総PP と出した時の見込み）と、上下の人の表・タイルの「前回の出力から」。値は API（views.home）の値と
# 同じものが出ているかを見る（作り物のデータは前のテストの取得で変わることがある）
import time

from conftest import many_improved, many_passed, since_export
from fakerankwhy import ABOVE, ALL, fake_rank_why, person

# ホームの本文（#main の子）の並び。欄は見出しの名前、横に並べる2つ（.grid2）は「 / 」でつなぐ。統計の公開の知らせ・PP のずれの警告は「知らせ」
SECTIONS = """[...document.getElementById('main').children].map(e =>
  e.matches('.homeSrc') ? '切り替え' : e.matches('.pageHead') ? '見出し' : e.matches('.warn') ? '知らせ' : e.matches('.cta') ? 'ボタン'
  : e.matches('.homeTop:has(> .profCard + .tiles)') ? 'カードとタイル'
  : e.matches('.grid2') ? [...e.children].map(c => c.querySelector('h2')?.textContent).join(' / ')
  : e.matches('section.card') ? e.querySelector('h2')?.textContent : e.outerHTML.slice(0, 80))"""
# 上から 今の自分（カードとタイル）→ 前回からの変化 → 上下の人と分布 → 前回のプレイリストの結果 →「プレイリストを見る」（2026-12-12 の利用者の要望）
HOME_ORDER = ['見出し', 'カードとタイル', '前回からの変化', '上下 10 人 / 周辺の PP の分布', '前回のプレイリストの結果', 'ボタン']
# 欄の上の端（画面の上での並びが本文の並びと同じか）
SECTION_TOPS = "[...document.querySelectorAll('#main > .homeTop, #main > section.card, #main > .grid2, #main > .cta')].map(e => e.getBoundingClientRect().top)"


def home_order(ui):
    """ホームの本文の並び（知らせ・警告は、ある時だけ見出しのすぐ後に出るので除く）"""
    return [x for x in ui.js(SECTIONS) if x != '知らせ']


def pct(v):
    return '—' if v is None else '%.2f%%' % (100 * v)


def plus(v):
    return '+%.2f' % max(0.0, v)


def signed_delta(v, digits):
    """home.js の delta() の文字（▲ / ▼ と絶対値。0 は ±0）"""
    if v is None:
        return '—'
    if abs(v) < 10 ** -digits / 2:
        return '±0'
    return ('▲ ' if v > 0 else '▼ ') + '{:,.{}f}'.format(abs(v), digits)


def test_home_section_order(ui, monkeypatch):
    """欄の並びは上から カードとタイル → 前回からの変化 → 上下の人と分布 → 前回のプレイリストの結果 →「プレイリストを見る」。
    幅・文字の大きさを変えても画面の上での並びは同じで、崩れない。前回のプレイリストの結果が無い時は、ほかの欄の並びはそのまま"""
    for width, scale in ((1600, 100), (1280, 100), (960, 100), (700, 100), (1280, 145), (960, 145)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        where = '%d・%d%%' % (width, scale)
        assert home_order(ui) == HOME_ORDER, where
        tops = ui.js(SECTION_TOPS)
        assert len(tops) == 5 and tops == sorted(tops) and len(set(tops)) == 5, (where, tops)
        assert ui.layout_issues() == [], where
    ui.serve.SETTINGS.update({'ui_scale': 100})
    ui.resize(1280)
    real = ui.serve.views.home
    monkeypatch.setattr(ui.serve.views, 'home', lambda *a, **k: {**real(*a, **k), 'review': None})
    ui.open('home')
    assert home_order(ui) == [x for x in HOME_ORDER if x != '前回のプレイリストの結果']
    assert ui.layout_issues() == []


BY = "document.querySelector('.chgCol[data-key=passedBy] > .chgBox')"
WHY = "[...document.querySelectorAll('.rankWhy > p')].map(e=>e.textContent)"
BOX = "[...%s.children].map(e=>e.className || e.tagName)" % BY


def test_rank_why(ui, monkeypatch):
    """国内順位の動きの理由（計算は unit/test_rank_why.py）: 「抜かれた人」の欄の枠の中にだけ、短く出す。一覧に人がいなければ「ありません」の代わりに出し
    （範囲の外で抜かれたかもしれないので「ありません」はうそになる）、「〜位の中にはいません」は言い切れる時だけ。理由が無い時は今までどおり「ありません」"""
    plain = "[...document.querySelector('.chgGrid').parentNode.children].map(e=>e.classList[0])"
    ui.open('home')
    assert ui.js("!!document.querySelector('.rankWhy')") is False and ui.js(BOX) == ['mute small'] and ui.js(plain) == ['cardHead', 'chgGrid']
    assert ui.js(BY + '.textContent') == 'ありません'
    # 範囲より上に入った分だけ（一番多い形）: 2行。「抜いた人」の欄は「ありません」のまま
    fake_rank_why(ui.serve, monkeypatch, **ABOVE)
    ui.open('home')
    assert ui.js(WHY) == ['1,201〜1,500位の中にはいません', '1,201位より上に 2人入りました（1,340位 → 1,342位）']
    assert ui.js(BOX) == ['rankWhy'] and ui.js(plain) == ['cardHead', 'chgGrid'] and ui.js("document.querySelectorAll('.rankWhy').length") == 1
    assert ui.js("document.querySelector('.chgCol[data-key=passed] > .chgBox').textContent") == 'ありません'
    assert ui.js("[...document.querySelectorAll('.rankWhy > p')].map(e=>e.title)")[1].endswith(' の更新までの、国内順位の動きです')
    # 範囲の中にいないと言い切れない時（取得の途中で順位が動いて、数が合わないなど）は、その行を出さない
    fake_rank_why(ui.serve, monkeypatch, **{**ABOVE, 'none': False})
    ui.open('home')
    assert ui.js(WHY) == ['1,201位より上に 2人入りました（1,340位 → 1,342位。取得しているのは 1,201〜1,500位）'] and ui.js(BOX) == ['rankWhy']
    # 範囲の中に新しく入った人・いなくなった人も。順位と範囲は1か所だけ。名前を省いた文は、指を置くと全員が出る（いなくなった人の名前は、いつも指を置いた時だけ）
    why = fake_rank_why(ui.serve, monkeypatch, **ALL)
    ui.open('home')
    new = why['inNew']
    assert 'ありません' not in ui.js(BY + '.textContent') and 'いません' not in ui.js(BY + '.textContent')
    assert ui.js(WHY) == ['1,201位より上に 2人入りました（1,340位 → 1,346位。取得しているのは 1,201〜1,500位）',
                          '範囲の中に 5人入りました（1,206位 %s・1,279位 %s・1,280位 New Player 3 ほか2人）' % (new[0]['name'], new[1]['name']),
                          '範囲の中から 1人いなくなりました']
    tips = ui.js("[...document.querySelectorAll('.rankWhy > p')].map(e=>e.title)")
    assert 'どちらかは分かりません' in tips[1] and '1,282位 New Player 5' in tips[1] and 'どちらかは分かりません' in tips[2]
    assert tips[2].endswith('前の順位: 1,333位 Player Gone') and not any('合わない分' in x for x in tips)
    assert ui.js('window.__xss') is None and ui.js("document.querySelectorAll('.rankWhy img').length") == 0
    # 名前の文が1行目なら、順位と範囲は最後の行に分ける（続けると、その人の順位に見える）
    fake_rank_why(ui.serve, monkeypatch, to=1341, inNew=[person(1339, 'Player New')])
    ui.open('home')
    assert ui.js(WHY) == ['範囲の中に 1人入りました（1,339位 Player New）', '1,340位 → 1,341位。取得しているのは 1,201〜1,500位']
    # 範囲より上から減った時・数が合わない分がある時（指を置いた時の説明に書く）
    fake_rank_why(ui.serve, monkeypatch, to=1341, out=-2, inNew=[person(1339, 'Player New')], rest=2)
    ui.open('home')
    assert ui.js(WHY) == ['1,201位より上から 2人いなくなりました（1,340位 → 1,341位。取得しているのは 1,201〜1,500位）', '範囲の中に 1人入りました（1,339位 Player New）']
    assert all('合わない分があります' in x for x in ui.js("[...document.querySelectorAll('.rankWhy > p')].map(e=>e.title)"))
    # 内訳が分からない時は1行だけ
    fake_rank_why(ui.serve, monkeypatch)
    ui.open('home')
    assert ui.js(WHY) == ['だれに抜かれたかは分かりません（1,340位 → 1,343位。取得しているのは 1,201〜1,500位）'] and ui.js(BOX) == ['rankWhy']


GONE = [person(1333, 'Player Gone')]
NEW = [person(1339, 'Player New')]
RANGE = '取得しているのは 1,201〜1,500位'


def test_rank_why_when_the_rank_did_not_drop(ui, monkeypatch):
    """順位が同じ時・上がった時の文（2026-12-24 の利用者の要望）: 同じ時は「1,340位のまま」、「だれに抜かれたか」は書かない"""
    in_range, no_by = '1,201〜1,500位の中にはいません', '1,201〜1,500位の中に、抜かれた人はいません'
    up, down = '1,201位より上に 2人入りました', '1,201位より上から 2人いなくなりました'
    new, gone = '範囲の中に 1人入りました（1,339位 Player New）', '範囲の中から 1人いなくなりました'
    for to, pos in ((1340, '1,340位のまま'), (1336, '1,340位 → 1,336位')):
        full = '（%s。%s）' % (pos, RANGE)
        for empty, kw, want in (
                (True, {'none': True, 'out': 2}, [in_range, up + '（%s）' % pos]),
                (True, {'none': True, 'out': -2}, [no_by, down + '（%s）' % pos]),
                (True, {'none': True, 'inGone': GONE}, [no_by, gone + '（%s）' % pos]),
                (True, {'none': True, 'out': 2, 'inGone': GONE}, [no_by, up + '（%s）' % pos, gone]),
                (True, {'none': True, 'out': -2, 'inGone': GONE}, [no_by, down + '（%s）' % pos, gone]),
                (True, {'inNew': NEW}, [new, '%s。%s' % (pos, RANGE)]),
                (True, {'inNew': NEW, 'inGone': GONE}, [new, gone, '%s。%s' % (pos, RANGE)]),
                (True, {'out': -2, 'inNew': NEW, 'inGone': GONE}, [down + full, new, gone]),
                (True, {'rest': 1}, ['%s。%sなので、ほかの動きは分かりません' % (pos, RANGE)]),
                (False, {'out': 2}, [up + full]),
                (False, {'out': -2}, [down + full]),
                (False, {'inGone': GONE}, [gone + full]),
                (False, {'out': -2, 'inGone': GONE}, [down + full, gone]),
                (False, {'inNew': NEW}, [new, '%s。%s' % (pos, RANGE)]),
                (False, {'rest': -1}, ['%s。%sなので、ほかの動きは分かりません' % (pos, RANGE)])):
            with monkeypatch.context() as m:
                if not empty:
                    many_passed(ui.serve, m, n_by=1, n_passed=0)
                fake_rank_why(ui.serve, m, to=to, **kw)
                ui.open('home')
                assert ui.js(WHY) == want and ui.js(BOX) == (['rankWhy'] if empty else ['rankWhy', 'chg']), (to, empty, kw)
                assert not any('下がった分' in x or '抜かれたか' in x for x in ui.js("[...document.querySelectorAll('.rankWhy > p')].map(e=>e.title)"))
    ui.serve.SETTINGS.update({'lang': 'en'})
    fake_rank_why(ui.serve, monkeypatch, to=1340, out=-2, none=True)
    ui.open('home')
    assert ui.js(WHY) == ['No one within #1,201–#1,500 passed you', '2 player(s) left from above #1,201 (still #1,340)']
    fake_rank_why(ui.serve, monkeypatch, to=1340, rest=1)
    ui.open('home')
    assert ui.js(WHY) == ['Still #1,340. Only ranks #1,201–#1,500 are fetched, so the other moves are unknown']


def test_rank_why_with_the_list(ui, monkeypatch):
    """一覧に人がいる時は一覧の上（枠の中で一緒にスクロールし、枠の高さは伸ばした曲の枠とそろう）。狭い列・文字が最大でも折り返して全部読める"""
    many_passed(ui.serve, monkeypatch)
    many_improved(ui.serve, monkeypatch)
    fake_rank_why(ui.serve, monkeypatch, **ALL)
    for width, scale, col in ((1280, 100, 0), (960, 100, 0), (960, 100, 800), (1280, 145, 0), (960, 145, 0), (700, 100, 0)):
        where = (width, scale, col)
        ui.serve.SETTINGS.update({'ui_scale': scale, 'home_improved_width': col})
        ui.resize(width)
        ui.open('home')
        assert ui.js(BOX) == ['rankWhy', 'chg'] and ui.js(BY + ".querySelectorAll('ul.chg > li').length") == 25, where
        assert len(ui.js(WHY)) == 3 and ui.layout_issues() == [], where
        fit = ui.js("(()=>{const b=%s, w=b.querySelector('.rankWhy'), r=w.getBoundingClientRect(), u=b.querySelector('ul').getBoundingClientRect();"
                    "return {wide:w.scrollWidth<=w.clientWidth+1, above:r.bottom<=u.top+1, inside:r.right<=b.getBoundingClientRect().right+1, scroll:b.scrollHeight>b.clientHeight};})()" % BY)
        assert fit == {'wide': True, 'above': True, 'inside': True, 'scroll': True}, where
        tall = ui.js("[...document.querySelectorAll('.chgBox')].map(b=>Math.round(b.offsetHeight))")
        if ui.js("getComputedStyle(document.querySelector('.chgGrid')).gridTemplateColumns.split(' ').length") == 3:
            assert len(set(tall)) == 1, (where, tall)
    # 範囲より上に入った分だけの時も、一覧に人がいれば範囲は文の中に入れる。内訳が分からない時は「ほかの動き」
    fake_rank_why(ui.serve, monkeypatch, **{**ABOVE, 'none': False})
    ui.open('home')
    assert ui.js(WHY) == ['1,201位より上に 2人入りました（1,340位 → 1,342位。取得しているのは 1,201〜1,500位）']
    fake_rank_why(ui.serve, monkeypatch)
    ui.open('home')
    assert ui.js(WHY) == ['1,340位 → 1,343位。取得しているのは 1,201〜1,500位なので、ほかの動きは分かりません'] and ui.js(BOX) == ['rankWhy', 'chg']


def test_rank_why_in_english(ui, monkeypatch):
    ui.serve.SETTINGS.update({'lang': 'en'})
    fake_rank_why(ui.serve, monkeypatch, **ALL)
    ui.open('home')
    got = ui.js(WHY)
    assert got[0] == '2 player(s) entered above #1,201 (#1,340 → #1,346; ranks fetched: #1,201–#1,500)' and got[2] == '1 player(s) left the range'
    assert got[1].startswith('5 player(s) entered the range (#1,206 ') and got[1].endswith(' and 2 more)')
    fake_rank_why(ui.serve, monkeypatch)
    ui.open('home')
    assert ui.js(WHY) == ["The app can't tell who passed you (#1,340 → #1,343; ranks fetched: #1,201–#1,500)"]
    fake_rank_why(ui.serve, monkeypatch, **ABOVE)
    ui.open('home')
    assert ui.js(WHY) == ['No one within #1,201–#1,500', '2 player(s) entered above #1,201 (#1,340 → #1,342)'] and 'None' not in ui.js(BY + '.textContent')
    assert ui.layout_issues() == []


def test_rank_why_from_the_data(ui):
    """DB の取得の回から本物の計算で出る（作り物のデータの前の回から 3・4位の 2人を除いて、今の回で新しく入ったことにする。テストの後で戻す）"""
    st = ui.serve.STORE
    prev = st.q1('SELECT MAX(run_at) AS t FROM player_snapshots WHERE run_at<(SELECT MAX(run_at) FROM player_snapshots)')['t']
    old = st.q('SELECT * FROM player_snapshots WHERE run_at=?', (prev,))
    rank, n = ui.serve.views.home(st, ui.serve.SETTINGS)['me']['countryRank'], len(old)
    names = [st.q1('SELECT name FROM players WHERE player_id=?', (r['player_id'],))['name'] for k in (3, 4) for r in old if r['country_rank'] == k]
    try:
        with st.tx():
            st.conn.execute('DELETE FROM player_snapshots WHERE run_at=? AND country_rank IN (3, 4)', (prev,))
            st.conn.execute('UPDATE player_snapshots SET country_rank=country_rank-2 WHERE run_at=? AND country_rank>4', (prev,))
        ui.open('home')
        assert ui.js(WHY) == ['範囲の中に 2人入りました（3位 %s・4位 %s）' % tuple(names), '%d位 → %d位。取得しているのは 1〜%d位' % (rank - 2, rank, n)]
    finally:
        with st.tx():
            for r in old:
                st.upsert('player_snapshots', r, ['run_at', 'player_id'])


HEADS = r"""(()=>{const g=document.querySelector('.chgGrid'), top=s=>[...g.querySelectorAll(s)].map(e=>Math.round(e.getBoundingClientRect().top));
return {card: document.querySelector('.cardHead:has(+ .chgGrid) .when').textContent, heads:[...g.querySelectorAll('.chgHead')].map(e=>e.children.length),
  since:[...g.querySelectorAll('.chgSince')].map(e=>e.textContent), when:[...g.querySelectorAll('.chgSince')].every(e=>e.classList.contains('when')), boxes:top('.chgBox'),
  gap:[...g.querySelectorAll('.chgCol')].map(c=>{const b=c.querySelector('.chgBox').getBoundingClientRect().top; return Math.round(b-c.querySelector('.chgHead').getBoundingClientRect().bottom);}),
  tips:[...g.querySelectorAll('.chgSince')].map(e=>e.title), cols:getComputedStyle(g).gridTemplateColumns.split(' ').length};})()"""
STAMP = "(ts=>new Date(ts*1000).toLocaleString('ja-JP', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'}))(%d)"


def test_people_since_the_last_export(ui, monkeypatch):
    """抜いた人・抜かれた人の見出しに、いつから数えたかを出す: ふだんは「前回の出力（時刻）から」（カードの下の時刻と同じ）、出力した後にまだ更新していない・
    比べる元の無い時は伸ばした曲と同じ時から。カードの頭の日付は伸ばした曲の物。3列の枠の上の端はどの幅・文字の大きさでもそろい、
    伸ばした曲の列（切り取って載せる）は見出しと枠の間が空かない"""
    home = lambda: ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)
    ui.open('home')
    d, r = home(), ui.js(HEADS)
    prev = ui.js(STAMP % d['prevAt'])
    assert d['peopleSince'] == {'at': d['prevAt'], 'to': d['dataAt'], 'exportAt': None}      # 作り物のデータは、出力の前に取得していない
    assert r['card'] == '伸ばした曲は %s から' % prev and r['heads'] == [1, 2, 2] and r['since'] == [prev + ' から'] * 2 and r['when']
    assert all('出力した後に更新すると' in x for x in r['tips'])
    since_export(ui.serve)
    ui.open('home')
    d, r = home(), ui.js(HEADS)
    want = '前回の出力（%s）から' % ui.js(STAMP % d['sinceExport']['exportAt'])
    assert d['peopleSince']['exportAt'] == d['sinceExport']['exportAt'] and r['since'] == [want] * 2 and r['card'] == '伸ばした曲は %s から' % prev
    assert ui.js(CARD_TEXT)['since'] == want and not any('出力した後に更新すると' in x for x in r['tips'])
    many_improved(ui.serve, monkeypatch)
    many_passed(ui.serve, monkeypatch, n_by=0, n_passed=6)
    fake_rank_why(ui.serve, monkeypatch, **ALL)
    for width, scale, col in ((1600, 100, 0), (1280, 100, 0), (960, 100, 0), (960, 100, 800), (1280, 145, 0), (960, 145, 0), (700, 100, 0)):
        where = (width, scale, col)
        ui.serve.SETTINGS.update({'ui_scale': scale, 'home_improved_width': col})
        ui.resize(width)
        ui.open('home')
        r = ui.js(HEADS)
        assert ui.layout_issues() == [], where
        assert r['gap'][0] <= 1 and r['since'] == [want] * 2, (where, r)
        if r['cols'] == 3:
            assert max(r['boxes']) - min(r['boxes']) <= 1, (where, r)
        else:
            assert r['boxes'] == sorted(set(r['boxes'])) and max(r['gap']) <= 1, (where, r)
    # 比べられる回がまだ無い時は日付を出さず、「次の更新から」
    real = ui.serve.views.home
    monkeypatch.setattr(ui.serve.views, 'home', lambda *a, **k: {**real(*a, **k), 'peopleSince': None, 'passed': [], 'passedBy': [], 'rankWhy': None})
    ui.open('home')
    assert ui.js(HEADS)['since'] == [] and ui.js(BY + '.textContent') == '次の更新から表示します' and ui.layout_issues() == []


def test_review_table(ui):
    ui.open('home')
    # 2段の見出し: 狙い（推定精度・総PP見込み）・前の自己ベスト・今回の結果（精度・曲のPP・総PP の最後に伸ばした日の分・出力から）
    run = ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)['review']['runs'][0]
    assert run['day']   # 作り物のデータは出力の後に1曲伸ばしてある
    day = '今日' if run['day'] == time.strftime('%Y-%m-%d') else '%d/%d' % tuple(int(v) for v in run['day'].split('-')[1:])
    assert ui.js("[...document.querySelectorAll('.revTable .grpHead')].map(e=>e.textContent)") == ['出した時の狙い', '今回の結果']
    assert ui.js("[...document.querySelectorAll('.revTable thead .grpVals')].map(e=>[...e.children].map(x=>x.textContent))") == [
        ['推定精度', '総PP見込み'], ['精度', '曲のPP', '%sの分総PP' % day, '出力から総PP']]
    assert '前の自己ベスト' in ui.js("document.querySelector('.revTable thead').textContent")
    # 値は API と同じ
    rows = ui.js("[...document.querySelectorAll('.revTable tbody tr')].map(r=>({id:r.dataset.id, status:r.dataset.status,"
                 "vals:[...r.querySelectorAll('.rvV')].map(v=>v.textContent), before:r.children[5].textContent}))")
    assert [r['id'] for r in rows] == [x['id'] for x in run['items']]
    for r, x in zip(rows, run['items']):
        assert r['status'] == x['status'] and r['before'] == pct(x['before'])
        est, exp, acc, pp, on_day, gain = r['vals']
        assert est == pct(x['est']) and exp == plus(x['expGain'])
        if x['status'] in ('improved', 'firstClear'):
            assert (acc, pp, gain) == (pct(x['acc']), '%.1f' % x['pp'], plus(x['contrib']))
            assert on_day == (plus(x['dayContrib']) if x['dayContrib'] is not None else '—')
        elif x['status'] == 'notPlayed':
            assert (acc, pp, on_day, gain) == ('—', '', '', '')
    assert any(r['status'] == 'improved' for r in rows)
    head = ui.js("document.querySelector('.revSum').textContent")
    assert head.startswith('このリスト総PP %s（出した時の見込み %s' % (plus(run['gain']), plus(run['expected'])))
    assert 'うち %sの分 %s' % (day, plus(run['dayGain'])) in head
    assert '遊んだ %d / %d曲' % (run['played'], len(run['items'])) in head
    assert ui.layout_issues() == []


def test_since_last_export(ui):
    # 出力が無い（作り物のデータの出力は最初の取得より前＝比べる元が無い）時は、上下の人の表に2列を出さない
    ui.open('home')
    assert ui.js("document.querySelectorAll('.nbTable thead tr').length") == 1
    assert ui.js("[...document.querySelectorAll('.tileSub')].some(e=>e.textContent.startsWith('前回の出力から'))") is False
    since_export(ui.serve)
    ui.open('home')
    d = ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)
    assert d['sinceExport']['at']
    assert ui.js("[...document.querySelectorAll('.nbTable thead th')].map(e=>e.textContent)") == [
        '国内', '名前', 'PP', '自分との差', '前回の出力から', '順位', 'PP']
    assert ui.js("document.querySelector('.nbTable').closest('.card').querySelector('.cardHead .when').textContent").startswith('前回の出力 ')
    cells = ui.js("[...document.querySelectorAll('.nbTable tbody tr')].map(r=>[...r.children].slice(-2).map(c=>c.textContent))")
    assert cells == [[signed_delta(n['rankMove'], 0), signed_delta(n['ppMove'], 2)] for n in d['neighbors']]
    me = next(n for n in d['neighbors'] if n['self'])
    assert me['ppMove'] > 0                                   # 作り物のデータは2回目の取得の前に自分の曲を1つ伸ばした
    assert ui.js("document.querySelector('.nbTable tr.me').children[5].textContent") == signed_delta(me['ppMove'], 2)
    # タイル: 先週からの下に、前回の出力から
    subs = ui.js("[...document.querySelectorAll('.tile')].slice(0,3).map(t=>[...t.querySelectorAll('.tileSub')].map(e=>e.textContent))")
    assert [s[0].split(' ')[0] for s in subs] == ['先週から'] * 3
    assert subs[1][1] == '前回の出力から ' + signed_delta(d['me']['pp'] - d['me']['exportPp'], 2)
    assert ui.layout_issues() == []
    # 狭い時（表の値を縦に積む）・文字を最大にした時も崩れない
    for w in (960, 700):
        ui.resize(w)
        ui.open('home')
        assert ui.layout_issues() == [], w
    assert ui.js("getComputedStyle(document.querySelector('.revTable tbody .grpVals')).flexDirection") == 'column'
    ui.serve.SETTINGS.update({'ui_scale': 145})
    ui.resize(960)
    ui.open('home')
    assert ui.layout_issues() == []


# 「自分が伸ばした曲」の1行の文字の部品（★・曲名・難易度・モード・印・精度・増え・日時などの項目・曲のPP・総PP・カバー画像）の矩形が
# 重ならず、行（li）の左右からはみ出さず、曲名の幅が潰れない（10em か、短い曲名はその幅）。「曲のPP」「総PP」は行の右端にそろう
# （2段なら2つとも右端、下の段で1行に並んだら「総PP」が右端で「曲のPP」はその左。2026-12-12 の利用者の要望「右に寄っている情報は常に右に」）。
# 返り値は崩れの文字のリスト（無ければ空）と、右端の「曲のPP」「総PP」を下の段に回しているか（行ごと）
ROW_CHECK = r"""(()=>{
const col=document.querySelector('.chgCol[data-key=improved]'), bad=[], stacked=[];
for(const li of col.querySelectorAll('li.chgImp')){
  const id=li.dataset.id, L=li.getBoundingClientRect();
  const parts=[...li.querySelectorAll('.songCover,.chgStar,.song,.chgName>.mute,.chgMode,.chgTag,.revTag,.chgAcc>b,.chgAccV,.chgAcc>.delta,'
    + '.chgMeta .chgMI,.chgSongPp,.chgSongGain')].map(e=>[e.className||e.tagName, e.getBoundingClientRect()]);
  for(let i=0;i<parts.length;i++){ const [n,a]=parts[i];
    if(a.left<L.left-1||a.right>L.right+1) bad.push(id+': '+n+' が行の外');
    for(let j=i+1;j<parts.length;j++){ const b=parts[j][1];
      const w=Math.min(a.right,b.right)-Math.max(a.left,b.left), h=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
      if(w>1&&h>1) bad.push(id+': '+n+' と '+parts[j][0]+' が重なる'); } }
  const song=li.querySelector('.song');
  if(song.offsetWidth<Math.min(song.scrollWidth, 120)) bad.push(id+': 曲名の幅 '+song.offsetWidth+'（'+song.scrollWidth+'）');
  const s=li.querySelector('.chgSong').getBoundingClientRect(), p=li.querySelector('.chgPp').getBoundingClientRect();
  const sp=li.querySelector('.chgSongPp').getBoundingClientRect(), sg=li.querySelector('.chgSongGain').getBoundingClientRect();
  if(Math.abs(p.right-L.right)>2||Math.abs(sg.right-L.right)>2) bad.push(id+': 総PP が右端にない');
  if(Math.abs(sp.right-L.right)>2&&!(Math.abs(sp.top-sg.top)<2&&sp.right<=sg.left)) bad.push(id+': 曲のPP が右端にない');
  stacked.push(p.top>=s.bottom-1);
}
return {bad, stacked};})()"""

# 伸ばした曲の枠: 先頭10曲がスクロールなしに見え（10曲目の下の端が枠の中）、11曲目からは枠の中でスクロールする。3列の枠の高さ
ROWS_CHECK = r"""(()=>{
const box=document.querySelector('.chgCol[data-key=improved] > .chgBox'), lis=[...box.querySelectorAll('li')], B=box.getBoundingClientRect();
return {n: lis.length, top: box.scrollTop, scroll: box.scrollHeight>box.clientHeight+1, tenth: lis[9].getBoundingClientRect().bottom<=B.bottom+0.5,
  eleventh: lis[10].getBoundingClientRect().bottom>B.bottom, heights: [...document.querySelectorAll('.chgBox')].map(b=>b.clientHeight),
  cols: getComputedStyle(document.querySelector('.chgGrid')).gridTemplateColumns.split(' ').length};})()"""


# 幅・文字の大きさ（ui_scale）・右端の2つを下の段に回すか。1280・145% は3列が横に並んだまま伸ばした曲の列が狭い（利用者の画面。
# 左の情報を折り返して、右端の2つは右に残す）、960・145% は 133% に抑えて縦に並ぶ（scale.js の MIN_W）、700 は縦に並ぶ。
# 下の段に回すのは、3列が横に並ぶ一番狭い所（伸ばした曲の枠の中身が 380px ほど。1100・145%・780・100%）だけ。
# 枠の中身が 386〜400px ほどの時は、右端の2つの幅（PP の桁）で行ごとに分かれるので、ここには入れない
ROW_CASES = [(1600, 100, False), (1280, 100, False), (960, 100, False), (1280, 145, False), (960, 145, False), (700, 100, False),
             (1280, 130, False), (1100, 145, True), (780, 100, True)]


def test_improved_rows_fit(ui, monkeypatch):
    # 「自分が伸ばした曲」は、どの幅・文字の大きさでも文字が重ならず、曲名が消えない。右端の「曲のPP」「総PP」は行の右端にそろい、
    # 列が狭い時は先に左を折り返し、とても狭い時だけ曲の情報の下の段に回す（右寄せのまま）。枠の高さは先頭10曲が入る高さ
    # （2026-12-08・12-12 の利用者の要望）
    many_improved(ui.serve, monkeypatch)
    home = ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)
    assert len(home['improved']) == 12
    for width, scale, stacked in ROW_CASES:
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        ui.wait(0.2)   # 行の高さを測り直すのは次の描画の時（home.js の watchChg）
        where = '%d・%d%%' % (width, scale)
        r = ui.js(ROW_CHECK)
        assert r['bad'] == [], where
        assert r['stacked'] == [stacked] * 12, where
        rows = ui.js(ROWS_CHECK)
        assert rows['n'] == 12 and rows['top'] == 0 and rows['scroll'] and rows['tenth'] and rows['eleventh'], (where, rows)
        if rows['cols'] == 3:
            assert len(set(rows['heights'])) == 1, (where, rows)   # 横に並ぶ3列の枠は同じ高さ（人の列も伸ばした曲の枠に合わせる）
        else:
            assert max(rows['heights'][1:]) <= 360 < rows['heights'][0], (where, rows)   # 縦に並ぶ時、人の枠は 360px まで
        assert ui.layout_issues() == [], where
    # 開いたまま幅・文字の大きさを変えても、枠の高さを測り直す（ResizeObserver。ループのエラーを出さない＝ui の後始末が確かめる）
    ui.serve.SETTINGS.update({'ui_scale': 100})
    ui.resize(1600)
    ui.open('home')
    wide = ui.js("document.querySelector('.chgGrid').style.getPropertyValue('--chgMax')")
    ui.resize(960)
    ui.until("document.querySelector('.chgGrid').style.getPropertyValue('--chgMax') !== %r" % wide, what='幅を変えた後の枠の高さ')
    r = ui.js(ROW_CHECK)
    assert r['bad'] == [] and r['stacked'] == [False] * 12   # 幅 960 では右端のまま
    assert all(ui.js(ROWS_CHECK)[k] for k in ('tenth', 'eleventh'))
    ui.resize(1100)   # 文字を大きくすると、右端の2つが下の段に回る（並べ方は流れで決まる＝開いたままでも変わる）
    ui.js("(()=>{const e=document.getElementById('fontScale'); e.value='3'; e.dispatchEvent(new Event('input')); return true;})()")
    ui.until("document.documentElement.style.zoom === '1.45'", what='文字の大きさ')
    ui.wait(0.3)
    r = ui.js(ROW_CHECK)
    assert r['bad'] == [] and r['stacked'] == [True] * 12
    assert all(ui.js(ROWS_CHECK)[k] for k in ('tenth', 'eleventh'))
    assert ui.layout_issues() == []


def test_improved_few_rows(ui, monkeypatch):
    # 伸ばした曲が10曲より少なければ、全部がスクロールなしに入る（上限は 360px より低くしない）
    many_improved(ui.serve, monkeypatch, n=6)
    for width, scale in ((1600, 100), (1280, 145)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        ui.wait(0.2)
        box = "document.querySelector('.chgCol[data-key=improved] > .chgBox')"
        assert ui.js(f"{box}.querySelectorAll('li').length") == 6
        assert ui.js(f"{box}.scrollHeight <= {box}.clientHeight")
        assert int(ui.js("document.querySelector('.chgGrid').style.getPropertyValue('--chgMax')").rstrip('px')) >= 360
        assert ui.js(ROW_CHECK)['bad'] == []


# ---- 「自分が伸ばした曲」の列の幅（2026-12-13 の利用者の要望「点数を獲得した曲の一覧の横幅を、アプリ全体の横幅とは別に調整して固定できるように」） ----
# 列の右の端のつまみを引いて決め、設定 home_improved_width に覚える（CSS の px＝文字の大きさで拡大する前。0＝窓に合わせる）。
# 窓が狭い時は入る幅まで縮める（抜いた人・抜かれた人に 120px ずつと列の間を残す）

GRIP = '.chgCol[data-key=improved] > .chgGrip'
# 3列の幅（CSS の px。拡大した後の画面の幅を倍率で割る）・並べる所の幅・幅を決めているか・1列に縦に並ぶか
COLS = r"""(()=>{const g=document.querySelector('.chgGrid'), z=g.getBoundingClientRect().width/g.offsetWidth;
return {w:[...g.querySelectorAll(':scope > .chgCol')].map(c=>Math.round(c.getBoundingClientRect().width/z*10)/10), grid:g.clientWidth,
  fixed:g.classList.contains('fixedW'), one:getComputedStyle(g).gridTemplateColumns.split(' ').length===1};})()"""
# 曲のカバー画像が曲の情報の左にある（列が狭くても、カバーだけの段にならない）
COVER_BESIDE = r"""[...document.querySelectorAll('.chgCol[data-key=improved] li.chgImp')].every(li=>
  li.querySelector('.songCover').getBoundingClientRect().right<=li.querySelector('.chgSong').getBoundingClientRect().left)"""
REST = 2 * 120 + 2 * 18   # 狭い時に抜いた人・抜かれた人に残す幅（base.css の --chgRest）


def near(a, b, tol=1.0):
    return abs(a - b) <= tol


def saved_width(ui, want, timeout=5.0):
    """設定 home_improved_width が want になるまで待つ（保存は離した後に API で届く）。なった時 True、ならなければ今の値"""
    end = time.time() + timeout
    while time.time() < end:
        if ui.serve.SETTINGS.get('home_improved_width') == want:
            return True
        time.sleep(0.05)
    return ui.serve.SETTINGS.get('home_improved_width')


def grip_drag(ui, dx, release=True):
    """つまみを dx（画面の px）だけ引く。release=False なら押したまま（引いている途中）"""
    p = ui.find(GRIP)
    x, y = p['x'], p['y']
    ui.call('Input.dispatchMouseEvent', type='mouseMoved', x=x, y=y)
    ui.call('Input.dispatchMouseEvent', type='mousePressed', x=x, y=y, button='left', buttons=1, clickCount=1)
    for i in (1, 2, 3):
        ui.call('Input.dispatchMouseEvent', type='mouseMoved', x=x + dx * i / 3, y=y, button='left', buttons=1)
    if release:
        ui.call('Input.dispatchMouseEvent', type='mouseReleased', x=x + dx, y=y, button='left', buttons=0, clickCount=1)
    ui.wait(0.15)


def grip_dblclick(ui):
    p = ui.find(GRIP)
    for n in (1, 2):
        ui.call('Input.dispatchMouseEvent', type='mousePressed', x=p['x'], y=p['y'], button='left', buttons=1, clickCount=n)
        ui.call('Input.dispatchMouseEvent', type='mouseReleased', x=p['x'], y=p['y'], button='left', buttons=0, clickCount=n)
    ui.wait(0.15)


def rows_ok(ui, where):
    """伸ばした曲の1行が崩れず（ROW_CHECK）、先頭10曲が枠に入り、横に並ぶ3列の枠の高さがそろい、画面が崩れない"""
    ui.wait(0.2)   # 枠の高さを測り直すのは次の描画の時（watchChg）
    assert ui.js(ROW_CHECK)['bad'] == [], where
    rows = ui.js(ROWS_CHECK)
    assert rows['tenth'] and rows['eleventh'] and rows['scroll'], (where, rows)
    if rows['cols'] == 3:
        assert len(set(rows['heights'])) == 1, (where, rows)
    assert ui.layout_issues() == [], where


def test_improved_width_grip(ui, monkeypatch):
    # つまみを引くと列の幅が変わり、離した時に1回だけ保存する（引く間は保存しない）。抜いた人・抜かれた人は残りを分け合う。
    # 開き直しても同じ幅。下限（カバー画像が曲の情報の左に残る 320px）・上限（ほかの2列に 120px ずつ）で止まる。
    # キー（←→・Home・End）でも動かせ、ダブルクリックで窓に合わせる（0）に戻る
    many_improved(ui.serve, monkeypatch)
    many_passed(ui.serve, monkeypatch)   # 長い名前の人の列を細くしても崩れない
    saves = []
    update = ui.serve.SETTINGS.update
    monkeypatch.setattr(ui.serve.SETTINGS, 'update',
                        lambda changes, **k: (saves.append(changes.get('home_improved_width')) if isinstance(changes, dict) else None, update(changes, **k))[1])
    ui.open('home')
    c = ui.js(COLS)
    auto = c['w']
    assert not c['fixed'] and c['grid'] == 1066 and near(auto[0], (1066 - 36) * 3 / 5) and near(auto[1], auto[2])   # 今までどおり 3:1:1
    assert 'ダブルクリックで窓に合わせます' in ui.js(f"document.querySelector('{GRIP}').title")
    # つまみは伸ばした曲の列と抜いた人の列の間
    g = ui.js(f"(()=>{{const a=document.querySelector('{GRIP}').getBoundingClientRect(), c=[...document.querySelectorAll('.chgCol')].map(e=>e.getBoundingClientRect());"
              "return a.left>=c[0].right && a.right<=c[1].left;})()")
    assert g
    # 引いている間は形だけ変わり、保存しない
    grip_drag(ui, -200, release=False)
    c = ui.js(COLS)
    assert c['fixed'] and near(c['w'][0], auto[0] - 200) and saves == []
    assert ui.js("document.querySelector('.chgGrid').classList.contains('resizing')")
    ui.call('Input.dispatchMouseEvent', type='mouseReleased', x=ui.find(GRIP)['x'], y=ui.find(GRIP)['y'], button='left', buttons=0, clickCount=1)
    want = round(auto[0] - 200)
    assert saved_width(ui, want) is True and saves == [want]
    c = ui.js(COLS)
    assert near(c['w'][0], want) and near(c['w'][1], c['w'][2]) and near(c['w'][1], (1066 - 36 - want) / 2)   # 残りを2列で分ける
    assert not ui.js("document.querySelector('.chgGrid').classList.contains('resizing')")
    rows_ok(ui, '引いた後')
    # 開き直しても同じ幅
    ui.open('home')
    c = ui.js(COLS)
    assert c['fixed'] and near(c['w'][0], want)
    rows_ok(ui, '開き直した')
    # 下限: カバー画像が曲の情報の左に残る幅で止まる
    grip_drag(ui, -2000)
    assert saved_width(ui, 320) is True
    assert near(ui.js(COLS)['w'][0], 320) and ui.js(COVER_BESIDE)
    rows_ok(ui, '下限')
    # 上限: 抜いた人・抜かれた人に 120px ずつ残す
    grip_drag(ui, 2000)
    assert saved_width(ui, 1066 - REST) is True
    c = ui.js(COLS)
    assert near(c['w'][0], 1066 - REST) and near(c['w'][1], 120) and near(c['w'][2], 120)
    rows_ok(ui, '上限')
    # キー: ←→ は 10px ずつ（押すのをやめた時に保存）、Home・End は端まで
    n = len(saves)
    ui.js(f"document.querySelector('{GRIP}').focus()")
    ui.key('ArrowLeft')
    assert saved_width(ui, 1066 - REST - 10) is True and near(ui.js(COLS)['w'][0], 1066 - REST - 10)
    ui.key('Home')
    assert saved_width(ui, 320) is True and near(ui.js(COLS)['w'][0], 320)
    ui.key('ArrowRight')
    assert saved_width(ui, 330) is True
    ui.key('End')
    assert saved_width(ui, 1066 - REST) is True
    assert saves[n:] == [1066 - REST - 10, 320, 330, 1066 - REST]   # 1回押すごとに1回
    # ダブルクリックで窓に合わせる（0。今までの 3:1:1）
    grip_dblclick(ui)
    assert saved_width(ui, 0) is True
    c = ui.js(COLS)
    assert not c['fixed'] and all(near(a, b) for a, b in zip(c['w'], auto))
    assert saves[-1] == 0 and 0 not in saves[:-1]   # 1回目の押して離す（動かしていない）は保存しない
    rows_ok(ui, '窓に合わせる')


def test_improved_width_window_and_scale(ui, monkeypatch):
    # 決めた幅は、窓が狭くて入らない時は入る幅まで縮み（横にはみ出さない）、広げれば戻る。1列に縦に並ぶ時も決めた幅
    # （入らなければ本文の幅）で、人の列も同じ幅。文字の大きさを変えても列の幅（CSS の px）は同じ＝列の中の並び方が同じ
    many_improved(ui.serve, monkeypatch)
    many_passed(ui.serve, monkeypatch)
    ui.serve.SETTINGS.update({'home_improved_width': 790})
    ui.open('home')
    assert near(ui.js(COLS)['w'][0], 790)
    ui.resize(960)   # 開いたまま狭くする: 入る幅まで縮む
    ui.until("document.querySelector('.chgGrid').clientWidth < 1000", what='狭くした後の幅')
    c = ui.js(COLS)
    assert near(c['w'][0], c['grid'] - REST) and near(c['w'][1], 120) and not c['one']
    rows_ok(ui, '960 で縮んだ')
    ui.resize(1280)   # 広げれば決めた幅に戻る
    ui.until("document.querySelector('.chgGrid').clientWidth === 1066", what='広げた後の幅')
    assert near(ui.js(COLS)['w'][0], 790)
    # 1列に縦に並ぶ時: 決めた幅（入らなければ本文の幅）。人の列も同じ幅
    for value, width in ((790, None), (400, 400)):
        ui.serve.SETTINGS.update({'home_improved_width': value})
        ui.resize(700)
        ui.open('home')
        c = ui.js(COLS)
        assert c['one'] and c['fixed'], value
        assert all(near(w, width or c['grid']) for w in c['w']), (value, c)
        rows_ok(ui, '700・%d' % value)
    # 1列の時もつまみで引ける（列の右の端）
    grip_drag(ui, 100)
    assert saved_width(ui, 500) is True and all(near(w, 500) for w in ui.js(COLS)['w'])
    # 文字の大きさを変えても、列の幅は CSS の px で同じ（並べられる幅が狭くなって入らなければ縮む）
    ui.serve.SETTINGS.update({'home_improved_width': 400})
    heights = {}
    for width, scale in ((1280, 100), (1280, 145), (1600, 130)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        c = ui.js(COLS)
        assert near(c['w'][0], 400) and not c['one'], (width, scale, c)
        heights[(width, scale)] = ui.js("[...document.querySelectorAll('.chgCol[data-key=improved] li.chgImp')].map(li=>li.offsetHeight)")
        rows_ok(ui, '%d・%d%%' % (width, scale))
    # 列の中の並び方（行の高さ。拡大の端数で 1〜2px は違う）が同じ。画像も本文の幅で小さくしない（base.css の .chgGrid.fixedW .songCover）
    base = heights[(1280, 100)]
    assert all(len(v) == len(base) and all(abs(x - y) <= 2 for x, y in zip(v, base)) for v in heights.values()), heights
    # 文字を大きくして並べられる幅が狭い時は、引いて広げても入る幅で止まる
    ui.serve.SETTINGS.update({'ui_scale': 145})
    ui.resize(1280)
    ui.open('home')
    grip_drag(ui, 2000)
    c = ui.js(COLS)
    assert near(c['w'][0], c['grid'] - REST) and saved_width(ui, round(c['grid'] - REST)) is True, c
    rows_ok(ui, '1280・145% の上限')
    # 決めた幅のまま、いろいろな幅・文字の大きさで崩れない
    for value in (320, 600):
        ui.serve.SETTINGS.update({'home_improved_width': value})
        for width, scale in ((1600, 100), (1280, 145), (960, 145), (960, 100), (780, 100), (700, 100)):
            ui.serve.SETTINGS.update({'ui_scale': scale})
            ui.resize(width)
            ui.open('home')
            rows_ok(ui, '%d・%d%%・%dpx' % (width, scale, value))
            assert ui.js(COVER_BESIDE), (width, scale, value)



# ---- プロフィールのカード（数字のタイルの左。X などに貼るために切り取る） ----

def card_delta(v, digits, unit=''):
    """home.js の signed() の文字（BeatLeader のプロフィールの窓と同じ「+14.39pp」「−3」。0 は「±0」・無ければ「—」）"""
    if v is None:
        return '—'
    if abs(v) < 10 ** -digits / 2:
        return '±0' + unit
    return ('+' if v > 0 else '−') + '{:,.{}f}'.format(abs(v), digits) + unit


# カードの中の部品の矩形が重ならず、カードからはみ出さない。カードの大きさ（CSS の px）と、タイルとの位置
CARD_CHECK = r"""(()=>{
const c=document.querySelector('.profCard'), C=c.getBoundingClientRect(), bad=[];
const parts=[...c.querySelectorAll('.profAvatar,.profName,.profSrc,.profPpVal,.profPp>.delta,.profLbl,.profVal,.profDelta>.delta,.profSince,.profBrand')]
  .map(e=>[e.className, e.getBoundingClientRect()]);
for(let i=0;i<parts.length;i++){ const [n,a]=parts[i];
  if(a.left<C.left-1||a.right>C.right+1||a.top<C.top-1||a.bottom>C.bottom+1) bad.push(n+' がカードの外');
  for(let j=i+1;j<parts.length;j++){ const b=parts[j][1];
    const w=Math.min(a.right,b.right)-Math.max(a.left,b.left), h=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
    if(w>1&&h>1) bad.push(n+' と '+parts[j][0]+' が重なる'); } }
const T=document.querySelector('.homeTop > .tiles').getBoundingClientRect();
return {bad, w: c.offsetWidth, h: c.offsetHeight, side: C.right<=T.left && Math.abs(C.top-T.top)<1, below: T.top>=C.bottom,
  tileCols: getComputedStyle(document.querySelector('.homeTop > .tiles')).gridTemplateColumns.split(' ').length,
  tileH: T.height/(C.height/c.offsetHeight)};})()"""
CARD_TEXT = r"""(()=>{const c=document.querySelector('.profCard'), q=s=>{const e=c.querySelector(s); return e ? e.textContent : null;};
return {name: q('.profName'), src: q('.profSrc'), initial: q('.profInitial'), pp: q('.profPpVal'), ppDelta: q('.profPp > .delta'),
  ppClass: c.querySelector('.profPp > .delta')?.className || null,
  labels: [...c.querySelectorAll('.profLbl')].map(e=>e.textContent), vals: [...c.querySelectorAll('.profVal')].map(e=>e.textContent),
  deltas: [...c.querySelectorAll('.profDelta')].map(e=>e.textContent), since: q('.profSince'), sinceWhen: q('.profSince .when'),
  brand: q('.profBrand'), logo: c.querySelector('.profBrand img')?.getAttribute('src') || null,
  avatar: c.querySelector('.profAvatar img')?.getAttribute('src') || null, hasAvatar: c.querySelector('.profAvatar').classList.contains('has')};})()"""


def test_profile_card(ui):
    """プロフィールのカード: 名前・PP・世界順位・国内順位（国のコードの札）・blnext のロゴ。差は「前回の出力から」だけで、比べる元が無ければ
    出さない。横長にしない大きさ（幅 300〜360px・縦は横の 3/4 から同じくらい）で、どの幅・文字の大きさでも同じ形・重ならない・はみ出さない。
    広い時はタイルの左（タイルは 2×2）、狭い時はタイルの上。BeatLeader だけの人には取り先の名前を出さない"""
    ui.open('home')
    d = ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)
    me = d['me']
    c = ui.js(CARD_TEXT)
    assert c['name'] == me['name'] and c['src'] is None
    assert c['initial'] == me['name'].strip()[0].upper() and c['avatar'] is None and not c['hasAvatar']   # アバターが無い時は頭の1文字
    assert c['pp'] == '{:,.2f}pp'.format(me['pp'])
    assert c['labels'] == ['世界', '国内' + me['country'].upper()]
    assert c['vals'] == ['#{:,}'.format(me['rank']), '#{:,}'.format(me['countryRank'])]
    assert c['ppDelta'] is None and c['deltas'] == ['', '']             # 出力の前に取得していない（作り物のデータ）＝差は出さない
    assert c['since'] == '差は、出力した後に更新すると出ます' and c['sinceWhen'] is None
    assert c['brand'] == 'blnext' and c['logo'] == '/icons/app.svg'
    # 前回の出力から: タイルの2行目と同じ比べる元の差（上がった＝プラス）
    since_export(ui.serve)
    ui.open('home')
    d = ui.serve.views.home(ui.serve.STORE, ui.serve.SETTINGS)
    me = d['me']
    c = ui.js(CARD_TEXT)
    assert me['pp'] > me['exportPp']                                    # 作り物のデータは2回目の取得の前に自分の曲を1つ伸ばした
    assert c['ppDelta'] == card_delta(me['pp'] - me['exportPp'], 2, 'pp') and c['ppDelta'].startswith('+') and 'good' in c['ppClass']
    assert c['deltas'] == [card_delta(me['exportRank'] - me['rank'], 0), card_delta(me['exportCountryRank'] - me['countryRank'], 0)]
    assert c['since'].startswith('前回の出力（') and c['since'].endswith('）から') and c['sinceWhen']   # 時刻は class when（画面の比較が隠す）
    # 大きさ・並び・崩れ（幅・文字の大きさ。960・145% は 133% に抑えて縦に並ぶ。scale.js の MIN_W）
    for width, scale, side in ((1600, 100, True), (1280, 100, True), (960, 100, True), (700, 100, False), (1280, 145, True), (960, 145, False)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        where = '%d・%d%%' % (width, scale)
        r = ui.js(CARD_CHECK)
        assert r['bad'] == [], where
        assert 300 <= r['w'] <= 360 and 0.75 <= r['h'] / r['w'] <= 1.0, (where, r)   # 横長にしない（狭い時も引き伸ばさない）
        assert r['side'] == side and r['below'] == (not side) and r['tileCols'] == 2, (where, r)
        if side:
            assert abs(r['tileH'] - r['h']) <= 1, (where, r)               # 2×2 のタイルの高さはカードにそろう
        assert ui.layout_issues() == [], where


def test_profile_card_long_values(ui, monkeypatch):
    """長い名前・5桁の PP・6桁の順位・大きな差・下がった順位でも重ならず、カードの大きさは変わらない。下がった差は「−」で .bad"""
    real = ui.serve.views.home

    def home(store, settings):
        d = real(store, settings)
        d['me'].update(name='とても長いプレイヤーの名前のテスト_ABCDEFGHIJKLMNOPQRSTUVWXYZ', pp=21345.67, rank=123456, countryRank=12345,
                       exportPp=21222.22, exportRank=124690, exportCountryRank=12342)
        d['sinceExport'] = {'exportAt': d['dataAt'] - 3600, 'at': d['dataAt'] - 7200}
        return d
    monkeypatch.setattr(ui.serve.views, 'home', home)
    for width, scale in ((1280, 100), (700, 100), (1280, 145)):
        ui.serve.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        c = ui.js(CARD_TEXT)
        assert c['ppDelta'] == '+123.45pp' and c['deltas'] == ['+1,234', '−3'] and c['vals'] == ['#123,456', '#12,345']
        assert ui.js("document.querySelector('.profDelta[data-key=country] .delta').classList.contains('bad')")
        assert ui.js("(e=>e.scrollWidth>e.clientWidth)(document.querySelector('.profName'))")   # 長い名前は「…」で切る
        r = ui.js(CARD_CHECK)
        assert r['bad'] == [] and r['w'] == 340 and r['h'] == 280, (width, scale, r)
        assert ui.layout_issues() == [], (width, scale)


def test_profile_card_avatar(ui, monkeypatch):
    """アバター: アプリがためた画像を API（home/avatar）が data: URL で返し、来たら名前の頭の1文字の丸の上に重ねる。画面は URL を送らない"""
    import os
    s = ui.serve
    with open(os.path.join(s.WEB_DIR, 'icons', 'app.png'), 'rb') as f:
        png = f.read()
    asked = []

    class FakeAvatars:
        def get(self, url):
            asked.append(url)
            return (png, 'image/png') if url else None
    monkeypatch.setattr(s, 'AVATARS', FakeAvatars())
    url = 'https://cdn.assets.beatleader.com/test-avatar.png'
    pid = s.SETTINGS.get('player_id')
    old = s.STORE.q1('SELECT avatar FROM players WHERE player_id=?', (pid,))['avatar']
    try:
        with s.STORE.tx():
            s.STORE.conn.execute('UPDATE players SET avatar=? WHERE player_id=?', (url, pid))
        ui.open('home')
        ui.until("!!document.querySelector('.profAvatar.has img')", what='アバター')
        c = ui.js(CARD_TEXT)
        assert c['avatar'].startswith('data:image/png;base64,') and asked == [url]
        assert ui.js("getComputedStyle(document.querySelector('.profInitial')).visibility") == 'hidden'
        assert ui.js("(i=>i.naturalWidth>0 && i.getBoundingClientRect().width===i.parentElement.getBoundingClientRect().width)"
                     "(document.querySelector('.profAvatar img'))")
        assert ui.layout_issues() == []
    finally:
        with s.STORE.tx():
            s.STORE.conn.execute('UPDATE players SET avatar=? WHERE player_id=?', (old, pid))
    # 無い時（API が null）は頭の1文字の丸のまま
    asked.clear()
    ui.open('home')
    ui.until("document.body.dataset.screen==='home'", what='ホーム')
    ui.wait(0.3)
    assert ui.js("!document.querySelector('.profAvatar img') && getComputedStyle(document.querySelector('.profInitial')).visibility==='visible'")
