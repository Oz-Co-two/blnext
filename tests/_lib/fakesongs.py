# 作り物の「手元にある曲」（Beat Saber のフォルダの CustomLevels と SongCore の表。core/local_songs.py のテスト用）。音は無音の短い物をその場で作る
# （ゲームの曲は Ogg Vorbis だが、標準の部品だけで作れるのは Ogg Opus なので、.egg の中身はそれ。どちらも Chromium が Ogg として鳴らす）
import hashlib, json, os, struct, time, wave


def _crc(data):
    c = 0
    for b in data:
        c ^= b << 24
        for _ in range(8):
            c = (c << 1 ^ 0x04c11db7 if c & 0x80000000 else c << 1) & 0xffffffff
    return c


def ogg(seconds=40):
    """無音の Ogg（Opus）。1ページに1秒（20ミリ秒の無音の塊 50 個）"""
    out, seq = [], 0

    def page(packets, granule, flag=0):
        nonlocal seq
        head = struct.pack('<4sBBqIII', b'OggS', 0, flag, granule, 1, seq, 0) + bytes([len(packets)]) + bytes(len(p) for p in packets)
        raw = head + b''.join(packets)
        out.append(raw[:22] + struct.pack('<I', _crc(raw)) + raw[26:])
        seq += 1
    page([b'OpusHead' + struct.pack('<BBHIhB', 1, 2, 0, 48000, 0, 0)], 0, 2)
    page([b'OpusTags' + struct.pack('<I', 4) + b'test' + struct.pack('<I', 0)], 0)
    for i in range(seconds):
        page([b'\xf8\xff\xfe'] * 50, 48000 * (i + 1), 4 if i == seconds - 1 else 0)
    return b''.join(out)


def wav(path, seconds=60, rate=44100):
    """無音の .wav（60 秒で約 10MB。ブラウザが一度に全部は読まない大きさ）"""
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        for _ in range(seconds):
            w.writeframes(bytes(4 * rate))


def make_song(bs, folder, *, v4=False, name='作り物の曲', audio='song.egg', data=None, start=12.5, old=3600, info='Info.dat'):
    """曲のフォルダを1つ作る（日時は old 秒前）。audio は Info.dat に書く音のファイルの名前、data はその中身（None なら ogg()。b'' なら作らない）。
    返り値 (フォルダ, 自分で計算した hash)"""
    d = os.path.join(str(bs), 'Beat Saber_Data', 'CustomLevels', folder)
    os.makedirs(d, exist_ok=True)
    if v4:
        files = {'AudioData.dat': '{"a":1}', 'Easy.dat': '{"e":1}', 'Lightshow.dat': '{"l":1}', 'Hard.dat': '{"h":1}'}
        doc = {'version': '4.0.1', 'song': {'title': name}, 'audio': {'songFilename': audio, 'audioDataFilename': 'AudioData.dat', 'previewStartTime': start},
               'difficultyBeatmaps': [{'beatmapDataFilename': n, 'lightshowDataFilename': 'Lightshow.dat'} for n in ('Easy.dat', 'Hard.dat')]}
        order = ['AudioData.dat', 'Easy.dat', 'Lightshow.dat', 'Hard.dat', 'Lightshow.dat']
    else:
        files = {'ExpertStandard.dat': '{"x":1}', 'HardOneSaber.dat': '{"y":2}'}
        doc = {'_version': '2.0.0', '_songName': name, '_songFilename': audio, '_previewStartTime': start, '_difficultyBeatmapSets': [
            {'_beatmapCharacteristicName': 'Standard', '_difficultyBeatmaps': [{'_beatmapFilename': 'ExpertStandard.dat'}, {'_beatmapFilename': 'Gone.dat'}]},
            {'_beatmapCharacteristicName': 'OneSaber', '_difficultyBeatmaps': [{'_beatmapFilename': 'HardOneSaber.dat'}]}]}
        order = ['ExpertStandard.dat', 'HardOneSaber.dat']   # Gone.dat は無い（飛ばす）
    files[info] = json.dumps(doc, ensure_ascii=False)
    for n, text in files.items():
        with open(os.path.join(d, n), 'w', encoding='utf-8', newline='') as f:
            f.write(text)
    if data is None:
        data = ogg()
    if data and os.path.basename(audio) == audio:
        with open(os.path.join(d, audio), 'wb') as f:
            f.write(data)
    touch(d, old)
    return d, hashlib.sha1(''.join(files[n] for n in [info] + order).encode('utf-8')).hexdigest()


def touch(path, ago):
    t = time.time() - ago
    os.utime(path, (t, t))


def write_table(bs, hashes, ago=0):
    """SongCore の表 {フォルダの名前: hash}（鍵の形は本物と同じ）。日時は ago 秒前"""
    path = os.path.join(str(bs), 'UserData', 'SongCore', 'SongHashData.dat')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'.\\Beat Saber_Data\\CustomLevels\\' + k: {'directoryHash': 1, 'songHash': v.upper()} for k, v in hashes.items()}, f)
    touch(path, ago)
    return path


def put_songs(a, ids, wav_id=None):
    """画面のテスト（App）の Beat Saber のフォルダに、作り物のデータの譜面 ids の曲を置く（hash は SongCore の表に書く。2.x と 4.x を交互に）。1曲目はとても長い
    名前・2曲目は HTML のタグに見える名前。wav_id の曲だけ大きな .wav。置いたファイルはテストの後始末（a.cleanup）が消す。返り値 {ID: hash}"""
    from fakebl import _hash
    bs = a.serve.SETTINGS.get('beat_saber_dir')
    names = ['とても長い曲の名前のテスト_ABCDEFGHIJKLMNOPQRSTUVWXYZ_ABCDEFGHIJKLMNOPQRSTUVWXYZ', '<img src=x onerror="window.__xss=1">']
    table, files = {}, []
    for i, lb in enumerate(ids):
        big = lb == wav_id
        d, _ = make_song(bs, 'folder %s' % lb, name=names[i] if i < 2 else 'Local ' + lb, v4=i % 2 == 1, audio='song.wav' if big else 'song.egg', data=b'' if big else None)
        if big:
            wav(os.path.join(d, 'song.wav'))
            touch(d, 3600)
        table['folder %s' % lb] = _hash(lb)
        files += [os.path.join(d, n) for n in os.listdir(d)]
    a.cleanup = getattr(a, 'cleanup', []) + files + [write_table(bs, table)]
    return {lb: table['folder %s' % lb] for lb in ids}


AUDIO = "document.querySelector('#player audio')"


def press_play(a, box='', index=0):
    """box の中の index 番目の ▶ を押して、音が進むまで待つ（▶ は手元の曲の一覧が来てから付くので、付くのを待ってから押す）"""
    sel = (box + ' .playBtn').strip()
    a.until('document.querySelectorAll(%s).length>%d' % (json.dumps(sel), index), what='▶ が付く')
    a.click_sel(sel, index=index)
    a.until("(()=>{const x=%s; return !!x && !x.paused && x.readyState>=3 && x.currentTime>0 && Number.isFinite(x.duration);})()" % AUDIO, what='鳴り始める')


def pause_at(a, sec):
    """止めて、位置のつまみを sec 秒に動かす（撮る時に同じ絵になるように）"""
    a.js("%s.pause(); (()=>{const p=document.querySelector('.plPos'); p.value=%d; for(const n of ['input','change']) p.dispatchEvent(new Event(n));})(); true" % (AUDIO, sec))
    a.until("%s.paused && !%s.seeking && Math.abs(%s.currentTime-%d)<1" % (AUDIO, AUDIO, AUDIO, sec), what='止まる')


def first_songs(a, n=4):
    """今のおすすめのリストの先頭の n 曲の譜面の ID"""
    return [c['leaderboard_id'] for c in a.serve._api_recommend({})['items'][:n]]
