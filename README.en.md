# blnext — next-session playlists for BeatLeader

A Windows app that picks, from BeatLeader's public data, the ranked maps most likely to raise your total PP (weighted PP) the next time you play,
and turns them into a Beat Saber playlist.

日本語: [README.md](README.md)

![The Playlists screen](web/guide/en/rec.webp)

## What it does

- **Picks the songs to play next**: For each map, it estimates the accuracy you are likely to get the next time you play (Est. acc), the expected total PP gain and the chance of clearing it that day, and picks the maps most likely to raise your total PP. The estimates use your own records and those of players near your country rank.
- **Presets at different difficulty levels**: You can keep several lists with different conditions, such as Steady, Balanced and Challenging. The ★ range, the number of songs and the difficulty can be changed per preset. Presets you will not use for a while can be archived and restored later (while archived, they do not affect the other presets' lists).
- **Practice lists**: Collect songs yourself (songs to practice, favorites, maps by mappers you like and so on), and a playlist is made from them each time. Collect songs from playlists already in the game, songs you marked as favorites in the game, the lists of your presets or a search by mapper or song name (unranked songs can be added too). For each list, choose how songs are picked: longest since played (only the songs you play are swapped), most to gain, or half and half. Practice lists are separate from the presets for gaining PP (days you play a practice song still count toward the cooldown of those presets).
- **Puts them in the game**: Three ways: write to the Beat Saber folder, BSManager's one-click install, or save a .bplist file.
- **Review**: Open the app after playing to see, for each song in the last list, the estimate and the result, the total PP gained (on the last day you improved and in total since the export), the maps you improved and the players you passed or who passed you. The improved maps include every map you improved, including first clears and maps played outside the playlist, with ★, the accuracy gain, the number of misses, the map PP and the total PP gain. A small "blnext" mark at the right end of the headings shows which app it is when you crop it and post it on social media. At the top of Home, a profile card shows your PP, global rank and country rank with the change since the last export.
- **Watch your replays**: Click a song to show buttons that open your replay of it on BeatLeader or ScoreSaber (if you use it). They open in your browser; on ScoreSaber, only replays that are still kept can be watched.
- **Play songs you already have**: For songs in your Beat Saber folder, click the ▶ on the song image to play them in the app (no songs are downloaded).
- **No repeats in a row**: The app counts the days you played and rests songs you played on several days in a row or could not clear for several days.
- **ScoreSaber too (if you want)**: Choose your ScoreSaber player with "Use ScoreSaber too" on Home (ScoreSaber setup), and it makes three playlists at different difficulty levels from ScoreSaber data too (when you update to a new version, the app asks "Use ScoreSaber too?" once; you can also continue from the end of the first-time setup). Each preset uses BeatLeader, ScoreSaber or "BeatLeader + ScoreSaber" (only maps ranked on both, picking the ones that raise your total PP on both), and playlist names in the game start with "[BL]", "[SS]" or "[BL+SS]". Home can switch between the BeatLeader and ScoreSaber views. Stars, PP and ranks are those of ScoreSaber's current ranking (PPv3). ScoreSaber has no attempt history or acc / pass / tech ratings, so ScoreSaber presets do not show the clear chance and so on (nor the JD of your PB, which the app reads only from BeatLeader replays).
- **Update from inside the app**: When a new version is available, the app tells you and updates itself.
- **Japanese and English**: On the first launch, the language follows the Windows display language (Japanese on Japanese Windows, otherwise English); you can change it with "Language" under "Display" in Settings. Other languages can be used by installing a language pack (a translation file).

## Getting started

1. Download `blnext-<version>.zip` from [Releases](https://github.com/Oz-Co-two/blnext/releases) and extract it anywhere you like (avoid places you cannot write to, such as inside Program Files).
2. Start `blnext.exe`. If "Windows protected your PC" appears, click "More info" → "Run anyway" (this app is made by an individual and is not code-signed).
3. In the "Getting started" screen, enter your BeatLeader display name or ID and choose yourself (no sign-in needed). It fetches the data in about a minute and makes three playlists at different difficulty levels (10 songs each).
4. Put them in the game and play; afterwards, open the app and check the results.

"Guide" at the top of the app explains how to play with it and how to read each screen.

### Requirements

- Windows 11 (the screens use Microsoft Edge WebView2, which is included in Windows 11)
- The mod "PlaylistManager", so that the game can read playlists
- A BeatLeader account and scores on ranked maps (and, if you use ScoreSaber too, scores on ScoreSaber ranked maps)

## Make your BeatLeader stats public (recommended)

If your BeatLeader stats are private, the app cannot read your failed and quit attempts, so the clear chance and the "no repeats in a row" feature do not work.

1. Sign in to [beatleader.com](https://beatleader.com/settings#scores), open Settings at the top right and choose "Scores" on the left
2. Turn on "Public history (auto-synced)" under "SCORE HISTORY" (not "Show history" on the left)
3. Press "Save" at the bottom of the page

![BeatLeader's settings page](web/guide/bl-public-history.png)

It is free to change, and earlier history becomes readable too. When it is on, other people can also see your number of attempts, failed plays and when you played. Your rank and PP do not change. You can turn it back off at any time.

## Network and data

- The app only talks to BeatLeader (it sends your player ID to the public API and also reads the start of your PB replays), ScoreSaber (only if you choose a ScoreSaber player; it sends your player ID to the public API), BeatSaver (song images, and the names and difficulties of songs not in your fetched data when you import a playlist from the game into a practice list; only the song hashes are sent), jsDelivr (a public file used to check for ranked map changes) and GitHub (checking for and downloading new versions). It never sends your data anywhere else.
- When you click a song, the app asks ScoreSaber (if you use it), and BeatLeader too for maps not in your fetched data, whether you have a score and a replay for that one map. If a practice list contains unranked songs, the app also asks BeatLeader at the end of a refresh for your records on the unranked songs in the current playlist and in what you last put in the game.
- Only when you press "From a playlist in the game…" in a practice list does the app read the playlists in `Playlists` in your Beat Saber folder and the songs you marked as favorites in the game (only the favorites in the game's PlayerData.dat). It never changes them, and it does not use other records such as your scores.
- Requests to BeatLeader and ScoreSaber are kept well below their rate limits. If less than 12 hours (configurable) have passed since the last fetch, the app does not fetch automatically when it starts.
- To play songs you already have, the app reads the songs in your Beat Saber folder (`CustomLevels`) and the song table made by the SongCore mod (`UserData/SongCore/SongHashData.dat`). It never changes them, sends them anywhere or downloads songs.
- Settings and fetched data are kept in `config`, `data`, `logs` and `exports` next to `blnext.exe`. There is no installer; to remove the app, delete the folder.

## Troubleshooting and reporting problems

- Settings → "About this app" → "Report a problem" opens the [Issues](https://github.com/Oz-Co-two/blnext/issues) page with the app version and your Windows version filled in.
- If the app does not start, right-click the downloaded zip → "Properties" → check "Unblock", then extract it again (the mark on files from the internet can stop components from loading).
- Attaching the files in the folder opened by "Open log folder" in the same place makes the cause easier to find. The log may contain the URLs sent to BeatLeader and ScoreSaber (your and other players' IDs, and names you typed when searching for a player) and, after a failure, the location of the app's folder.

## Translations

The app's screens can be translated with language packs (a single JSON file). How to make one: [Making a language pack](docs/language-packs.en.md).
To get a translation bundled with the official app, see [CONTRIBUTING.md](CONTRIBUTING.md#english); the people who helped translate are listed in
[TRANSLATORS.md](TRANSLATORS.md).

## Development

Python 3.14 and pywebview (WebView2). The screens are HTML, CSS and plain ES Modules, with no Node.js or build tools.

```
py -3.14 -m venv .venv-build
.venv-build\Scripts\pip install pywebview numpy pyinstaller pytest pytest-cov pillow

.venv-build\Scripts\python.exe serve.py              # open the screens in a browser to check them
.venv-build\Scripts\python.exe app.py                # start as a desktop app
.venv-build\Scripts\python.exe tools\run_tests.py    # tests (unit, screen operations, screen comparison; uses headless Edge)
```

- The specification is [`docs/spec.md`](docs/spec.md), what was investigated before implementing is in [`docs/investigation.md`](docs/investigation.md), how to run the tests is in [`tests/README.md`](tests/README.md) and the development rules are in [`CLAUDE.md`](CLAUDE.md) (detailed notes on how things work and why are in [`docs/開発メモ/`](docs/開発メモ/)). These documents are in Japanese.
- The core is `core/` (fetch → store → estimate → output), the local server is `serve.py` and the screens are `web/`.
- The PP calculation is a port of BeatLeader's formula (PPv4.1) (`core/estimate/ppcalc.py`). The ScoreSaber formula (PPv3) is in `core/estimate/sspp.py`, and ScoreSaber data is kept in a separate database (`data/blnext-ss.db`).

## License

[GNU General Public License v3](LICENSE). No warranty. The components used are listed in [`THIRD_PARTY_NOTICES.txt`](THIRD_PARTY_NOTICES.txt).
The app's framework is taken from [NLM (Non-Linear Mapper, Oz-Co2 edition)](https://github.com/Oz-Co-two/nlm-oz-co2).

This is not an official app of BeatLeader, ScoreSaber or Beat Saber.
