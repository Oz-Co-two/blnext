# データの取り先（BeatLeader / ScoreSaber）の小道具（2026-12-09。ScoreSaber 対応の段階 1。docs/spec.md の「ScoreSaber 対応」）。
#  - BeatLeader が前提で ScoreSaber を足す。セットごとに取り先を選ぶ（設定の source。'bl' / 'ss'。初期値 'bl'）
#  - データは取り先ごとに別の DB（data/blnext.db・data/blnext-ss.db。同じ表の形。core/store/db.py の Store(source=…)）。
#    譜面の ID・ランク譜面・★・人が BeatLeader と ScoreSaber で全部別物なので混ぜない。推定の部品は store を受け取るので同じ物を使う
#  - プレイヤーは BeatLeader が player_id、ScoreSaber が ss_player_id（どちらも全部のセットで共通）
#  - 「今後出さない」は曲（hash・モード・難易度）で両方に効かせる（never_keys）。印はその曲を出した方の DB の user_marks に残す
#  - クールダウンは両方の遊んだ日を合わせて数える（core/estimate/assemble.py の read_other_plays）
BL, SS = 'bl', 'ss'
SOURCES = (BL, SS)
DB_FILES = {BL: 'blnext.db', SS: 'blnext-ss.db'}
PLAYER_KEYS = {BL: 'player_id', SS: 'ss_player_id'}
# ゲームの中のプレイリスト名の頭に付ける印（2026-12-09 に利用者が決めた。書き出す時に必ず付ける＝game_title）
MARKS = {BL: '[BL]', SS: '[SS]'}


def game_title(title, source):
    """ゲームの中のプレイリスト名（書き込む・ワンクリック・ファイルに保存・全部のセットを渡す、のどれも同じ）。頭に取り先の印
    （[BL] / [SS]）を必ず付ける。利用者が頭に同じ印を書いていても二重にしない（大文字・小文字と印の後ろの空白は問わない）。
    画面に出す「ゲームの中の名前」もこれで作る（設定画面の名前の欄の近く・プレイリストの画面のまとめ）"""
    mark = MARKS[source if source in SOURCES else BL]
    t = (title or '').strip()
    if t[:len(mark)].upper() == mark:
        t = t[len(mark):].lstrip()
    return '%s %s' % (mark, t) if t else mark


def of(values):
    """セットの値（Settings.values）の取り先。無い・知らない値は 'bl'"""
    v = values.get('source') if isinstance(values, dict) else None
    return v if v in SOURCES else BL


def player_of(values, source=None):
    """その取り先の自分のプレイヤーの ID（未設定なら ''）"""
    return values.get(PLAYER_KEYS[source or of(values)]) or ''


def other_of(source):
    """もう片方の取り先"""
    return SS if source == BL else BL


def other_player_key(source):
    """その取り先では使わない方のプレイヤーの項目（保存したリストの設定の比べ方で外す）"""
    return PLAYER_KEYS[other_of(source)]


def song_key(hash_, mode, difficulty):
    """取り先をまたいで同じ譜面を指す鍵（hash は小文字に）"""
    return ((hash_ or '').lower(), mode or '', difficulty or '')


def never_keys(stores):
    """「今後出さない」にした譜面の鍵（song_key）の集合。stores の全部の DB の印を合わせる（BeatLeader で外した曲は ScoreSaber でも外す）"""
    out = set()
    for st in stores:
        if st is None:
            continue
        for r in st.q("SELECT l.hash, l.mode, l.difficulty FROM user_marks m JOIN leaderboards l ON l.leaderboard_id=m.leaderboard_id "
                      "WHERE m.mark='never'"):
            out.add(song_key(r['hash'], r['mode'], r['difficulty']))
    return out


def same_song_ids(store, key):
    """その DB で鍵（song_key）の譜面の ID の並び（「今後出さない」を外す時に、両方の DB の印を消すため）"""
    h, mode, diff = key
    return [r['leaderboard_id'] for r in store.q('SELECT leaderboard_id FROM leaderboards WHERE lower(hash)=? AND mode=? AND difficulty=?',
                                                  (h, mode, diff))]


def source_of_conn(conn):
    """DB の接続から取り先（meta の source。無ければ 'bl'）。review.py・tools/play_report.py のように接続だけを持つ所で使う"""
    try:
        r = conn.execute("SELECT value FROM meta WHERE key='source'").fetchone()
    except Exception:
        return BL
    v = r[0] if r else None
    return v if v in SOURCES else BL
