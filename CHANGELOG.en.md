# Changelog

Newest version first. The headlines shown in the app's update notice are the bold items at the start of a line (`- **...**`).

日本語: [CHANGELOG.md](CHANGELOG.md)

<!-- English translation of CHANGELOG.md. Keep the same versions in the same order, and the same number of bold headlines per version
as CHANGELOG.md: tools/make_release.py puts both into update.json (English is shown when the app is not in Japanese) and stops if they differ. -->

## v2.0.0

- **Available in English**: The screens are now translated into English. On the first launch, the language follows the Windows display language (English unless Windows is in Japanese); you can change it with "Language" under "Display" in Settings. With a language pack (a translation file), you can use other languages too. If you have been using the app, it stays in Japanese
- **Translations welcome**: You can now send a language pack for another language as a pull request on GitHub. How to send one is in CONTRIBUTING.md and docs/language-packs.en.md. You can export a language pack template from "Language packs…" under "Language" in Settings
- **Playlists from ScoreSaber too**: Choose yourself in "ScoreSaber player" in Settings (you can search with "Find me from BeatLeader"), and "Refresh" also fetches data from ScoreSaber together with BeatLeader. A preset whose "Data source" is ScoreSaber makes its list from ScoreSaber data. On Home, switch between the BeatLeader and ScoreSaber views with "View" at the top. When you use ScoreSaber, the preset tabs get a "BL" or "SS" mark. ScoreSaber has no attempt history or acc / pass / tech ratings, so ScoreSaber presets do not show the clear chance, BeatLeader's ratings and so on (nor the JD and RT of your PB, which the app reads only from BeatLeader replays)
- **A small window guides you through ScoreSaber setup**: It takes you step by step through choosing your ScoreSaber player, fetching the data and making three presets at different difficulty levels (Steady, Balanced, Challenging). The first time you start the new version, it asks "Use ScoreSaber too?" once. Later, you can open it from "Use ScoreSaber too" to the right of the Home heading, at the end of the first-time setup, or from "ScoreSaber player" in Settings
- **Playlist names in the game now start with "[BL]"**: So that you can tell BeatLeader playlists from ScoreSaber playlists ("[SS]"), this mark is always added to the start of the name when a playlist is written. Your existing BeatLeader playlists also get [BL] at the start of the name the next time you write them (the same file is overwritten, so you do not get extra playlists)
- **Click a song to watch your replay**: Click a song on the Playlists screen, in "Your improved maps" or "Last playlist results" on Home, or in the shared maps on the Similar players screen, and a "Your replay" row appears. "Watch on BeatLeader" and "Watch on ScoreSaber" (if you also use ScoreSaber) open your replay on that site in your browser. ScoreSaber often does not keep replays of older scores; when that is the case, the row says so
- **Rebuild the lists of all presets at once**: "Rebuild all presets" is now in the row of preset tabs on the Playlists screen. With one press, presets that leave out songs in other presets pick their songs again one at a time in turn, and the other presets are rebuilt one by one (before, you had to open each preset and press the button). To put the lists in the game, use "Write all presets" and so on as before
- **Profile card on Home**: To the left of the number tiles (above them when the window is narrow), a card shows your name, PP, global rank and country rank, with the change since the last export ("+14.39pp", "+16" and so on; plus means it went up). It appears in both the BeatLeader and the ScoreSaber view. The round picture is your BeatLeader or ScoreSaber profile picture (the app fetches and keeps it; if it cannot, the first letter of your name is shown)
- **New order on Home**: From the top: the profile card and numbers such as your country rank, "Changes since last time", the players above and below you and the PP distribution, then "Last playlist results" (before, "Last playlist results" was at the top)
- **Easier to tell the BeatLeader and ScoreSaber views apart on Home**: When you also use ScoreSaber, the "View" switch at the top of Home and the profile card show the BeatLeader and ScoreSaber icons (the app fetches them from each site the first time and keeps them; if it cannot, "BL" and "SS" marks are shown)
- **Player names in Settings**: The name from the fetched data is shown under the BeatLeader and ScoreSaber player IDs
- **Tabs on the Similar players screen only for presets whose table differs**: The similar players table differs between presets only when values that change how similar players are counted differ, such as "Min shared maps" and "Number of similar players" under "Calculation" in Settings. Presets with the same values share one tab, like "Steady, Balanced, Challenging", and when all presets are the same, no tabs are shown
- **Cooldown settings shared between presets**: To avoid songs you played in one preset coming back in another preset a few days later, presets that leave out songs in other presets ("No duplicate songs across compared presets" in Settings) now share the same cooldown days and weeks (also between BeatLeader and ScoreSaber presets). Changing it in one changes all of them. If the current values differ between presets, they are aligned to the one with the longer rest
- **When you also use ScoreSaber, play days are counted together**: The cooldown counts the days you played on BeatLeader and the days you set a PB on ScoreSaber together. Songs you played from a BeatLeader playlist also rest for a while in ScoreSaber playlists
- **"Your improved maps" on Home sorted by total PP gain**: Maps are sorted by their total PP gain (each map's "Total PP ▲"), largest first, in a box tall enough to show about 10 maps at a time. When the column is narrow, the map details wrap onto more lines, so text no longer overlaps and song names no longer disappear. "Map PP" and "Total PP" are right-aligned at any width (when very narrow, they go right-aligned on a row below the map details)
- **Set the width of the "Your improved maps" column**: Drag the handle at the right edge of the column left or right to set its width separately from the window width; the app remembers it (double-click to go back to fitting the window). If the window is too narrow, the column shrinks to fit
- **Fixed song images that sometimes did not appear**: On the Similar players screen, after choosing several players with many shared maps, the images of the songs near the top of the next shared-maps table you opened sometimes stayed as empty frames. The same could happen to song images on the Playlists screen and on Home
- **Fixed "Your improved maps" on Home sometimes becoming empty on days you did not play**: When only your country rank moved, because someone above you left the ranking or someone passed you, the maps you had improved before disappeared. They now stay until you improve a map again. "Players you passed" and "Players who passed you" also count from the last time you improved a map
- **Fixed windows whose buttons could be out of reach with large text**: Tall windows inside the app, such as the one about making your stats public, ran off the top and bottom of the screen. They now scroll inside

## v1.1.0

- **"Your improved maps" on Home now shows every map you improved**: Before, it showed only maps where you already had a PB, not maps you cleared for the first time. It now lists every map you improved, in a playlist or not. Maps cleared for the first time get a "First clear" mark and playlist maps a "Playlist" mark, and the heading shows the breakdown, like "(Playlist 3, other 2)". The total PP gain in the heading also includes first clears
- **★, accuracy gain and more in "Your improved maps" on Home**: For each map, it shows ★, the accuracy gain, when you improved it, the number of misses (FC for a full combo), modifiers, days since the previous PB, the number of attempts and the map's current PP. Maps that are not Standard (two sabers) also show the mode (One Saber and so on). Point at the ★ to see the map's pass, acc and tech
- **Archive presets**: Put away presets you will not use for a while with "Archive" in the row of preset tabs (or "Archive this preset" in Settings), and use them again later with "Restore". While archived, they do not appear in the tabs, "Write all presets", the group of presets that leave out each other's songs or the review on Home, and they do not affect other presets' lists. Their conditions, image, lists and pinned maps are kept. Playlists already in the game are not deleted, so delete them in the game or in BSManager if you do not need them
- **Total PP in "Last playlist results" on Home is split into "that day" and "since export"**: If you played the same list over several days, the total PP gain was the sum of all those days and looked larger than the gain on your BeatLeader profile (that day's gain). The gain on the last day you improved ("today", "11/18" and so on) is now shown next to it
- **A small "blnext" mark in Home headings**: It appears at the right end of the headings of "Your improved maps" and "Last playlist results". When you crop that part and post it on social media, people can tell which app it is

## v1.0.3

- **The Playlists screen opens right away**: When the app starts and when fetching finishes, the estimates for all presets are now calculated in the background in advance. Before, they were calculated the first time you opened the screen after starting or after a fetch, which could take a few seconds

## v1.0.2

- **Faster data fetching at startup**: The download of the song database used to check for ranked map changes (once a day, about 10 MB) now runs at the same time as fetching from BeatLeader. The first fetch of the day is a few seconds to a dozen or so seconds shorter (the number and spacing of requests to BeatLeader do not change)
- **Fixed Steady lists sometimes having no songs**: For players whose attempt history has no "failed" entries and only "restarted / quit" ones (common for people who restart before they fail), those days are no longer counted as days they could not clear. Lists made before can be refilled with "Rebuild" on the Playlists screen
- **Easy unplayed maps are no longer overestimated**: In ★ ranges where you have played few maps of nearby ★ (such as easy ★ for top players), no accuracy ceiling was applied, so easy unplayed maps were estimated in the 99% range and a single map could be expected to raise your total PP a lot. The range of nearby ★ is now widened, and the best you have done there is used as the ceiling

## v1.0.1

- **A confirmation before reporting a problem**: When you press "Report a problem", before the GitHub page opens, the app tells you that you need to sign in, what to write and how to attach the log
- **Wording fix**: The word "recommendations" left on the Settings screen was changed to "Playlists" to match the rest

## v1.0.0

- **First public version**: From BeatLeader's public data, it picks the songs most likely to raise your total PP the next time you play and turns them into a Beat Saber playlist
- **Getting started**: Just choose your player, and it makes playlists of 10 songs each at different difficulty levels (Steady, Balanced, Challenging)
- **Estimates for each song**: The estimated accuracy the next time you play, the expected total PP gain and the clear chance, calculated from your records and those of players ranked near you
- **Put them in the game**: Three ways: write to the Beat Saber folder, BSManager's one-click install, or save to a file
- **Review**: On Home, see the results of the last playlist (the estimate and result for each song and the total PP gain) and the map PP and total PP gain of the maps you improved
- **No repeats in a row**: The app counts the days you played and rests songs you played on several days in a row or could not clear for several days (works when your BeatLeader stats are public; explained with pictures)
- **Guide screen**: "Guide" at the top explains how to use the app and how to read each screen
- **Update from inside the app**: When a new version is available, the app tells you, shows what changed and updates itself (your settings and data are kept)
- **When something goes wrong**: Opening the app again brings the open window to the front (it never opens twice). From "About this app" in Settings, you can report a problem and open the log folder
