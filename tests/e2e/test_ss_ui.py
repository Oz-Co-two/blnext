# ScoreSaber 対応の段階 2・3 の画面（ホームの BL / SS の切り替え・似ている人の画面のタブの印・設定の「ScoreSaber のプレイヤー」・セットの「データの取り先」・タブの印・ScoreSaber のセットの一覧・書き出しの名前の印）。
# データは作り物（fixture_data が ScoreSaber の DB も作る。設定の ss_player_id は入っていない）。ScoreSaber への問い合わせは作り物の ScoreSaber に向け、
# 本物のブラウザは開かない（open_browser を差し替える）
import json, os, time

from conftest import FakeRefresher
from test_home_ui import CARD_CHECK, HOME_ORDER, SECTIONS
from test_screens import fake_ss_find, ss_home, ss_set
from test_stats_warn import click_write, quiet, toast_has

MARKS = "[...document.querySelectorAll('.presetTabs .presetTab .srcMark')].map(m=>m.textContent)"
SRC = "document.querySelector('input[name=set_source][value=%s]')"


def test_bl_only_has_no_tab_marks(ui):
    """ScoreSaber を使っていない人のタブには印を出さない（全部 BL なので）。名前はゲームの中の名前（[BL] 付き）"""
    ui.serve.SETTINGS.add_preset('ワンセイバー', copy_from='p1')
    ui.open('recommend')
    assert ui.js(MARKS) == []
    assert ui.js("document.querySelector('.plTitle').innerText") == '[BL] 次回おすすめ'
    ui.open('settings')
    assert ui.js("document.getElementById('titleMark').innerText").startswith('ゲームの中の名前: [BL] 次回おすすめ')
    # ScoreSaber は選べず、選ぶ所へ案内する
    assert ui.js(SRC % 'ss' + '.disabled') is True and ui.js(SRC % 'bl' + '.checked') is True
    ui.click_sel('.srcNeed .linkBtn')
    assert ui.js("(()=>{const r=document.querySelector('.row[data-key=ss_player_id]').getBoundingClientRect();"
                 "return r.top>=0 && r.bottom<=innerHeight;})()")


def test_choose_ss_player_and_switch_a_set(ui, monkeypatch):
    s = ui.serve
    fake = FakeRefresher(total=3)
    monkeypatch.setattr(s, 'REFRESHER', fake)
    fss = fake_ss_find(s, monkeypatch)
    ui.open('settings')
    # BeatLeader の自分から探す（同じ ID の人がいなければ BeatLeader の名前で探す。押した時だけ）
    assert not fss.calls
    ui.click_sel('.ssBox .ssFindMe')
    ui.until("document.querySelectorAll('.ssResults .result').length>0", what='候補')
    assert fss.calls
    ui.click_sel('.ssResults .result button', text='この人にする')
    toast_has(ui, 'ScoreSaber からもデータを取得します')
    pid = s.SETTINGS.get('ss_player_id')
    assert pid and fake.started == 1
    # 選んだ時に始めた取得（ふり）が終わるまで待つ。終わると上の帯（#strip）の進み具合が消えて本文が上へ約 40px ずれるので、その間に
    # 押すと別の所（「名前: …」の行）を押してしまう（全部の画面のテストを同時に流す重い時に、下の「外す」で落ちた）
    end = time.time() + 10
    while fake.running and time.time() < end:
        time.sleep(0.05)
    ui.until("!document.querySelector('#strip.on')", what='取得の帯が消える')
    # 描き直した後: ScoreSaber を選べる・タブに印（ScoreSaber のプレイヤーがある時は BL のセットにも）
    ui.until(SRC % 'ss' + ' && !' + SRC % 'ss' + '.disabled', what='ScoreSaber を選べる')
    assert ui.js(MARKS) == ['BL']
    # このセット（スタンダード）を ScoreSaber にする: 効かない項目が隠れ、名前の印が [SS] になる
    assert ui.js("!!document.querySelector('.row[data-key=min_clear]')")
    ui.click_sel('input[name=set_source][value=ss]')
    toast_has(ui, 'ScoreSaber に切り替えました')
    ui.until("!document.querySelector('.row[data-key=min_clear]') && !!document.querySelector('.ssHidden')", what='隠した項目')
    assert s.SETTINGS.values('p1')['source'] == 'ss'
    assert ui.js("document.getElementById('titleMark').innerText").startswith('ゲームの中の名前: [SS] 次回おすすめ')
    assert ui.js("!!document.querySelector('.row[data-key=unplayed_tech_drop]')") is False
    assert ui.js(MARKS) == ['SS']
    # BeatLeader に戻すと出る
    ui.click_sel('input[name=set_source][value=bl]')
    toast_has(ui, 'BeatLeader に切り替えました')
    ui.until("!!document.querySelector('.row[data-key=min_clear]')", what='項目が戻る')
    # 外す: ScoreSaber のセットが無ければ1回で外す
    ui.click_sel('.ssBox .ssOff')
    toast_has(ui, 'ScoreSaber のプレイヤーを外しました')
    assert s.SETTINGS.get('ss_player_id') == ''


def test_removing_ss_player_asks_twice_when_ss_sets_exist(ui):
    s = ui.serve
    ss_set(ui)
    ui.open('settings')
    ui.click_sel('.ssBox .ssOff')
    assert 'もう一度押すと外します' in ui.js("document.querySelector('.ssBox .ssOff').innerText")
    assert s.SETTINGS.get('ss_player_id') == ui.ss_id
    ui.click_sel('.ssBox .ssOff')
    toast_has(ui, 'ScoreSaber のプレイヤーを外しました')
    assert s.SETTINGS.get('ss_player_id') == ''
    # ScoreSaber のセットはリストを作れない案内（タブも出て、ほかのセットへ移れる）
    ui.open('recommend')
    ui.until("!!document.querySelector('.card.empty')", what='案内')
    assert '「ScoreSaber のプレイヤー」を選んでください' in ui.js("document.querySelector('.card.empty').innerText")
    ui.click_sel('.presetTab', text='スタンダード')
    ui.until("!!document.querySelector('.recList')", what='BeatLeader のセット')


def test_ss_set_list_and_export(ui, monkeypatch):
    s = ui.serve
    pid = ss_set(ui)
    s.STORE.set_meta('stats_public', 0)   # BeatLeader の統計が非公開でも、ScoreSaber のセットの操作では警告しない
    opened = []
    monkeypatch.setattr(s, 'open_browser', opened.append)
    ui.open('recommend')
    assert ui.js(MARKS) == ['BL', 'SS']
    assert ui.js("document.querySelector('.plTitle').innerText") == '[SS] 次回おすすめ（ScoreSaber）'
    # BeatLeader にしか無い物は出さない
    ui.click_sel('.recList .recRow:has(.badge.played) .songName')
    ui.until("!!document.querySelector('.reasons')", what='理由')
    text = ui.js("document.querySelector('.reasons').innerText")
    assert 'JD' not in text and 'BeatLeader の評価' not in text and '自分のリプレイ' in text   # リプレイの行は test_replays_ui.py
    assert not ui.js("!!document.querySelector('.condItem[data-key=difficulty] .condHint')")   # pass の上限・クリアの見込みの下限の説明
    # クールダウンは BeatLeader で遊んだ日も合わせて数えるので、初プレイの項目も出す。ほかに共通のセットが無いので案内は無い
    assert 'BeatLeader で遊んだ日と、ScoreSaber で自己ベストを出した日を合わせて数えます' in ui.js("document.querySelector('.condItem[data-key=replay_gap_days]').innerText")
    assert ui.js("!!document.getElementById('cond_unplayed_fail_days')") and not ui.js("!!document.querySelector('.coolShared')")
    # 譜面のページは ScoreSaber の物（画面からは譜面の ID だけ）
    ui.click_sel('.reasons .ssLb')
    toast_has(ui, 'ScoreSaber のこの譜面のページを開きました')
    lid = ui.js("document.querySelector('.recList .recRow:has(.badge.played)').dataset.id")
    assert opened == ['https://scoresaber.com/leaderboard/' + lid]
    # 書き込む: 名前の頭に [SS]。統計の警告は出さない
    click_write(ui)
    toast_has(ui, '曲を書き込みました')
    quiet(ui)
    path = os.path.join(s.SETTINGS.get('beat_saber_dir'), 'Playlists', s.SETTINGS.values(pid)['output_filename'])
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    assert d['playlistTitle'] == '[SS] 次回おすすめ（ScoreSaber）' and d['playlistDescription'].startswith('[SS] ')
    # 出力の記録は ScoreSaber の DB に
    assert s._ss_if_any().q1('SELECT COUNT(*) AS n FROM exports')['n'] == 1


def test_cooldown_shared_between_sets(ui):
    """「ほかのセットと同じ曲を入れない」がオンのセット（BeatLeader と ScoreSaber をまたぐ）はクールダウンの値が共通: プレイリストの画面と
    設定画面に案内を出し、組に入った時・ほかのセットで変えた時に値が古いまま残らない"""
    s = ui.serve
    s.SETTINGS.rename_preset('p1', '着実')
    pid = ss_set(ui)
    s.SETTINGS.update({'exclude_other_sets': True, 'replay_gap_days': 5}, preset='p1')
    gap = lambda p: s.SETTINGS.values(p)['replay_gap_days']
    val = lambda i: ui.js("document.getElementById('%s_replay_gap_days').value" % i)
    note = "[...document.querySelectorAll('.coolShared')].map(x=>x.innerText)"
    put = "(()=>{const e=document.getElementById('%s_replay_gap_days'); e.value='%s'; e.dataset.old='1'; e.dispatchEvent(new Event('change'));})()"
    # プレイリストの画面（ScoreSaber のセット。オフなので案内は無い）でオンにすると、組の値になり、案内が出る
    ui.open('recommend')
    assert val('cond') == '3' and ui.js(note) == []
    ui.click_sel('#cond_exclude_other_sets')
    ui.until("document.getElementById('cond_replay_gap_days').value==='5'", what='組の値')
    assert ui.js(note) == ['「ほかのセットと同じ曲を入れない」がオンのセット（BL着実・SSScoreSaber）で共通'] and gap(pid) == 5
    # ここで変えると、ほかのセット（BeatLeader）の値も変わる。タブで開くと新しい値が出ている
    ui.js(put % ('cond', '6'))
    ui.until("document.getElementById('cond_replay_gap_days').value==='6' && !document.getElementById('cond_replay_gap_days').dataset.old", what='保存して描き直す')
    ui.click_sel('.presetTab', text='着実')
    # タブを描き直す間は .presetTab.on が無いことがある（重い時に null の innerText で JS が例外を出した）
    ui.until("(document.querySelector('.presetTab.on')?.innerText || '').includes('着実') && !!document.querySelector('.coolShared')", what='着実のセット')
    assert gap('p1') == gap(pid) == 6 and val('cond') == '6'
    # 設定画面: クールダウンの5項目に案内。オフにすると消えて、値は残る
    ui.open('settings')
    assert ui.js("[...document.querySelectorAll('.row .coolShared')].map(x=>x.closest('.row').dataset.key)") == [
        'replay_gap_days', 'replay_streak_days', 'replay_rest_weeks', 'unplayed_fail_days', 'unplayed_rest_weeks']
    assert set(ui.js(note)) == {'「比べる用のセットどうしで同じ曲を入れない」がオンのセット（BL着実・SSScoreSaber）で共通'}
    ui.click_sel('#set_exclude_other_sets')
    ui.until("!document.querySelector('.coolShared')", what='案内が消える')
    ui.js(put % ('set', '2'))
    ui.until("document.getElementById('set_replay_gap_days').classList.contains('saved')", what='保存')
    assert gap('p1') == 2 and gap(pid) == 6
    # もう一度オンにすると、その場で組の値に戻る
    ui.click_sel('#set_exclude_other_sets')
    ui.until("document.getElementById('set_replay_gap_days').value==='6' && document.querySelectorAll('.row .coolShared').length===5", what='組の値')
    assert gap('p1') == 6


def test_add_set_with_source(ui):
    s = ui.serve
    s.SETTINGS.update({'ss_player_id': ui.ss_id})
    ui.open('recommend')
    ui.click_sel('.presetTab.add')
    ui.until("!!document.querySelector('.modal .srcChoice')", what='取り先の欄')
    assert ui.js("document.querySelector('.srcChoice input[value=bl]').checked") is True   # 写すセットの取り先
    ui.js("document.querySelector('.modal input[type=text]').value='SS のセット'; true")
    ui.click_sel('.srcChoice input[value=ss]')
    ui.click_sel('.modal .modalFoot button', text='作る')
    ui.until("!document.querySelector('.modal')", what='閉じる')
    p = next(p for p in s.SETTINGS.presets(brief=True) if p['name'] == 'SS のセット')
    assert p['source'] == 'ss' and s.SETTINGS.active_preset() == p['id']
    ui.until("document.querySelector('.presetTab.on .srcMark') && document.querySelector('.presetTab.on .srcMark').textContent==='SS'",
             what='SS の印のタブ')


# ---- 段階 3（ホーム・似ている人の画面のタブ・設定の名前） ----
BRAND = r"[...document.querySelectorAll('.brandMark')].map(b=>b.textContent.replace(/\s+/g,''))"
CARD_SRC = "[document.querySelector('.profCard .profSrc .profSrcName')?.textContent, document.querySelector('.profCard').dataset.source]"
# 切り替えとカードの取り先の印（公式のアイコン＝img.srcIcon か「BL」「SS」の文字の印＝.srcMark）。[種類, 取り先, 文字]
BADGES = ("[...document.querySelectorAll('.homeSrc .presetTab, .profCard .profSrc')].map(b=>{const m=b.querySelector('.srcIcon,.srcMark');"
          "return m ? [m.tagName==='IMG' ? 'icon' : 'mark', m.dataset.src, m.textContent] : null;})")


def test_bl_only_home_is_unchanged(ui, monkeypatch):
    """BeatLeader だけの人のホームには切り替えも取り先の名前も出さない（今までと同じ）。公式のアイコンも聞かない。
    足したのは見出しの右の小さな「ScoreSaber も使う」のボタンだけ（ScoreSaber の準備。test_ss_setup_ui.py）"""
    asked = []
    monkeypatch.setitem(ui.serve.API, 'home/srcicons', lambda body: asked.append(body) or {'icons': {'bl': None, 'ss': None}})
    ui.serve.SETTINGS.update({'home_source': 'ss'})   # ScoreSaber のプレイヤーが無ければ効かない
    ui.open('home')
    ui.wait(0.3)
    assert asked == [] and ui.js("!!document.querySelector('.srcIcon, #main .srcMark')") is False
    assert ui.js("!!document.querySelector('.homeSrc')") is False
    assert ui.js(BRAND) == ['blnext', 'blnext']
    assert 'さんの今' in ui.js("document.querySelector('.pageHead h1').innerText")
    assert ui.js("!!document.querySelector('.profCard') && !document.querySelector('.profCard .profSrc')")   # カードにも取り先の名前を出さない
    assert ui.js("[...document.querySelectorAll('#main button')].filter(b=>/ScoreSaber/.test(b.textContent)).map(b=>b.className)") == ['small ssStart']


def test_home_switch_between_bl_and_ss(ui):
    s = ui.serve
    ss_home(ui)
    s.SETTINGS.update({'home_source': 'bl'})
    s.STORE.set_meta('stats_public', 0)   # BeatLeader の統計の知らせは BeatLeader の表示だけ
    ui.open('home')
    ui.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=bl]')", what='切り替え')
    bl_name = ui.js("document.querySelector('.pageHead h1').innerText")
    assert ui.js("!!document.querySelector('.statsNotice')") and ui.js(BRAND) == ['blnext·BeatLeader'] * 2
    assert ui.js(CARD_SRC) == ['BeatLeader', 'bl']   # プロフィールのカードにも取り先の名前（ScoreSaber を使う時だけ）
    # 並び: 切り替え・見出し・知らせ（統計の知らせなど）は上のまま、欄は BeatLeader だけの人と同じ並び（test_home_ui.py の test_home_section_order）
    order = ui.js(SECTIONS)
    n = order.count('知らせ')
    assert n >= 1 and order == ['切り替え', '見出し'] + ['知らせ'] * n + HOME_ORDER[1:]
    ui.click_sel('.homeSrc .presetTab[data-source=ss]')
    ui.until("!!document.querySelector('.homeSrc .presetTab.on[data-source=ss]')", what='ScoreSaber の表示')
    assert s.SETTINGS.get('home_source') == 'ss'
    assert ui.js("document.querySelector('.pageHead h1').innerText") == 'SS Player 15 さんの今' != bl_name
    assert ui.js("!!document.querySelector('.statsNotice')") is False
    assert ui.js(BRAND) == ['blnext·ScoreSaber'] * 2
    assert ui.js(SECTIONS) == ['切り替え'] + HOME_ORDER
    # プロフィールのカードは ScoreSaber の自分の値（出力の後に ScoreSaber から取得していないので差は出さない）
    ss_me = s.views.home(s._ss()[0], s.SETTINGS)['me']
    assert ui.js(CARD_SRC) == ['ScoreSaber', 'ss']
    assert ui.js("document.querySelector('.profName').textContent") == 'SS Player 15'
    assert ui.js("[...document.querySelectorAll('.profVal')].map(e=>e.textContent)") == ['#{:,}'.format(ss_me['rank']), '#{:,}'.format(ss_me['countryRank'])]
    assert ui.js("document.querySelector('.profPpVal').textContent") == '{:,.2f}pp'.format(ss_me['pp'])
    # 振り返り: ScoreSaber のセットだけのタブ（SS の印）・「記録なし」（ScoreSaber には伸ばさなかったプレイの記録が無い）・伸びなかった は無い
    assert ui.js("[...document.querySelectorAll('.revTabs .presetTab .srcMark')].map(m=>m.textContent)") == ['SS', 'SS']
    counts = ui.js("document.querySelector('.revCounts').innerText")
    assert '記録なし' in counts and '伸びなかった' not in counts and 'まだ' not in counts
    # 伸ばした曲（初クリアも）・抜いた人・目標の人は ScoreSaber のデータ。挑戦の回数は無い
    assert ui.js("document.querySelectorAll('.chgCol[data-key=improved] li').length") == 2
    assert ui.js("document.querySelector('.chgCol[data-key=passed]').innerText").count('SS Player 14') == 1
    assert '挑戦' not in ui.js("document.querySelector('.chgCol[data-key=improved]').innerText")
    assert 'SS Player 10' in ui.js("document.querySelector('.tiles').innerText")
    # 戻す
    ui.click_sel('.homeSrc .presetTab[data-source=bl]')
    ui.until("document.querySelector('.pageHead h1') && document.querySelector('.pageHead h1').innerText===%r" % bl_name, what='BeatLeader の表示')
    assert s.SETTINGS.get('home_source') == 'bl'


class FakeIcons:
    """serve.SRC_ICONS の代わり（作り物のアイコン＝アプリのアイコンの PNG。他社のロゴはリポジトリに入れない）。have に無い取り先は None"""
    def __init__(self, serve, have=('bl', 'ss')):
        with open(os.path.join(serve.WEB_DIR, 'icons', 'app.png'), 'rb') as f:
            self.png = f.read()
        self.have, self.asked = set(have), []

    def get(self, src):
        self.asked.append(src)
        return self.png if src in self.have else None


def test_home_source_icons(ui, monkeypatch):
    """ScoreSaber を使う時: 切り替えのボタンとプロフィールのカードの取り先の名前の左に、公式のアイコン（アプリがためた物を home/srcicons が
    data: URL で返す）。来るまで・無い時は「BL」「SS」の文字の印。切り替えた後は覚えたアイコンをすぐ出す（聞き直さない）。崩れない"""
    s = ui.serve
    fake = FakeIcons(s)
    monkeypatch.setattr(s, 'SRC_ICONS', fake)
    ss_home(ui)
    ui.open('home')
    ui.until("document.querySelectorAll('.srcIcon').length===3", what='公式のアイコン')
    assert ui.js(BADGES) == [['icon', 'bl', ''], ['icon', 'ss', ''], ['icon', 'ss', '']]
    assert ui.js(CARD_SRC) == ['ScoreSaber', 'ss'] and sorted(fake.asked) == ['bl', 'ss']
    assert ui.js("[...document.querySelectorAll('.srcIcon')].every(i=>i.naturalWidth>0 && i.getAttribute('src').startsWith('data:image/png;base64,')"
                 " && i.alt==='')")
    # 大きさ: 切り替えは 16px・カードは 20px（文字の大きさを変えても CSS の px のまま）
    assert ui.js("[...document.querySelectorAll('.srcIcon')].map(i=>i.offsetWidth)") == [16, 16, 20]
    for width, scale in ((1280, 100), (700, 100), (960, 145)):
        s.SETTINGS.update({'ui_scale': scale})
        ui.resize(width)
        ui.open('home')
        ui.until("document.querySelectorAll('.srcIcon').length===3", what='公式のアイコン')
        r = ui.js(CARD_CHECK)
        assert r['bad'] == [] and r['w'] == 340 and r['h'] == 280, (width, scale, r)
        assert ui.layout_issues() == [], (width, scale)
    s.SETTINGS.update({'ui_scale': 100})
    ui.resize(1280)
    # 切り替えた後（ページは読み直さない）: 覚えたアイコンをすぐ出す
    ui.open('home')
    ui.until("document.querySelectorAll('.srcIcon').length===3", what='公式のアイコン')
    n = len(fake.asked)
    ui.click_sel('.homeSrc .presetTab[data-source=bl]')
    ui.until("!!document.querySelector('.profCard[data-source=bl]')", what='BeatLeader の表示')
    assert ui.js(BADGES) == [['icon', 'bl', ''], ['icon', 'ss', ''], ['icon', 'bl', '']] and ui.js(CARD_SRC) == ['BeatLeader', 'bl']
    ui.wait(0.2)
    assert len(fake.asked) == n
    # 無い時（ScoreSaber のアイコンが取れなかった）: その取り先だけ文字の印
    fake.have = {'bl'}
    ui.open('home')
    ui.until("document.querySelectorAll('.srcIcon').length===2", what='BeatLeader のアイコン')
    assert ui.js(BADGES) == [['icon', 'bl', ''], ['mark', 'ss', 'SS'], ['icon', 'bl', '']]
    assert ui.js("document.querySelector('.homeSrc .srcMark').title") == ''   # セットのタブ向けの説明は出さない
    # 1つも無い時（ネットに出ない・まだ取れていない）: 文字の印のまま
    fake.have = set()
    s.SETTINGS.update({'home_source': 'ss'})
    ui.open('home')
    ui.wait(0.3)
    assert ui.js(BADGES) == [['mark', 'bl', 'BL'], ['mark', 'ss', 'SS'], ['mark', 'ss', 'SS']]
    assert ui.layout_issues() == []


def test_ss_home_without_data(ui):
    ui.serve.SETTINGS.update({'ss_player_id': '123456', 'home_source': 'ss'})   # 選んだが、まだ取得していない人
    ui.open('home')
    ui.until("!!document.querySelector('.card.empty')", what='案内')
    assert 'ScoreSaber のデータがまだありません' in ui.js("document.querySelector('.card.empty').innerText")
    assert ui.js(BADGES) == [['mark', 'bl', 'BL'], ['mark', 'ss', 'SS']]   # 切り替えの印（ネットに出ないので文字の印）
    ui.click_sel('.homeSrc .presetTab[data-source=bl]')
    ui.until("!!document.querySelector('.tiles')", what='BeatLeader の表示')


def test_similar_tabs_have_source_marks(ui):
    ss_set(ui)
    ui.open('similar')
    ui.until("document.querySelectorAll('.simGroups .presetTab').length===2", what='タブ')
    assert ui.js("[...document.querySelectorAll('.simGroups .presetTab .srcMark')].map(m=>m.textContent)") == ['BL', 'SS']
    # ScoreSaber のセットのまとまり: ScoreSaber の人が並び、PP の内訳（BeatLeader にしか無い）の列は出さない
    assert ui.js("document.querySelector('.simGroups .presetTab.on .srcMark').textContent") == 'SS'
    names = ui.js("[...document.querySelectorAll('table.list tbody td.name')].map(e=>e.textContent)")
    assert names and all(n.startswith('SS Player') for n in names)
    assert ui.js("!!document.querySelector('.simMe')") is False and 'PP の内訳' not in ui.js("document.querySelector('table.list thead').innerText")
    ui.click_sel('.simGroups .presetTab', text='スタンダード')
    ui.until("!!document.querySelector('.simMe')", what='BeatLeader のまとまり')


def test_settings_show_player_names(ui):
    s = ui.serve
    ui.open('settings')
    bl = s.STORE.q1('SELECT name FROM players WHERE is_self=1')['name']
    assert ui.js("document.querySelector('.playerName[data-src=bl]').innerText") == '名前: ' + bl
    assert ui.js("!!document.querySelector('.playerName[data-src=ss]')") and ui.js("document.querySelector('.playerName[data-src=ss]').innerText") == ''
    assert ui.js("!!document.querySelector('.row[data-key=ss_target_country_rank]')") is False   # ScoreSaber を使わない人には出さない
    s.SETTINGS.update({'ss_player_id': ui.ss_id})
    ui.open('settings')
    assert ui.js("document.querySelector('.playerName[data-src=ss]').innerText") == '名前: SS Player 15'
    assert ui.js("!!document.querySelector('.row[data-key=ss_target_country_rank]')")


# ---- 枠の切り替え（PPv3。仕組みは unit/test_ss_realm.py・test_ss_realm_serve.py） ----

def test_ppv3_notice_after_the_fetch(ui, monkeypatch):
    """枠を切り替えた取得の後の知らせ: 長めに出し、「閉じる」で消せる（ほかの知らせより先）。仕上げの段階の名前も出る"""
    class Switching(FakeRefresher):
        def progress(self):
            p = super().progress()
            if p['running'] and self.done > 2:
                return {**p, 'blRunning': False, 'ss': {'phase': 'ssLists', 'done': 0, 'total': 0, 'skipped': 0}}
            return {**p, 'notices': [] if p['running'] else [{'code': 'ss-ppv3', 'detail': ''}], 'warnings': [{'code': 'ss-pool', 'detail': ''}]}
    fake = Switching(total=6)
    monkeypatch.setattr(ui.serve, 'REFRESHER', fake)
    ui.open('home')
    ui.click_sel('#refreshBtn')
    ui.until("document.querySelector('#strip').innerText.includes('ScoreSaber のセットの作り直し')", what='仕上げの段階')
    ui.until("document.querySelector('#toast').classList.contains('show')", what='知らせ')
    text = ui.js("document.querySelector('#toast').innerText")
    assert 'PPv3' in text and '★の範囲とリストも' in text and '一部の取得に失敗' not in text
    ui.click_sel('#toast button', text='閉じる')
    ui.until("!document.querySelector('#toast').classList.contains('show')", what='閉じると消える')


def test_review_made_before_ppv3_has_no_expectation(ui):
    """枠を切り替える前に出したリストの結果: 出した時の見込み（前の枠の PP）は出さない。推定精度はそのまま"""
    ss_home(ui)
    st = ui.serve._ss()[0]
    ui.open('home')
    ui.until("!!document.querySelector('.revTable')")
    assert '出した時の見込み' in ui.js("document.querySelector('.revSum').innerText")
    st.set_meta('realm_at', int(time.time()) + 1000)
    try:
        ui.open('home')
        ui.until("!!document.querySelector('.revTable')")
        text = ui.js("document.querySelector('.revSum').innerText")
        assert '見込み' not in text and '総PP' in text and '（' not in text
        cells = "[...document.querySelectorAll('.revTable tbody .rvV.%s')].map(e => e.innerText)"
        assert set(ui.js(cells % 'exp')) == {'—'} and all('%' in x for x in ui.js(cells % 'est'))
        assert ui.layout_issues() == []
    finally:
        st.conn.execute("DELETE FROM meta WHERE key='realm_at'")
