# Forever Crew

A small website for a crew of friends' WoW Forever characters: their cards, a ding feed, great gear upgrades and a
chart of levels over time. Every hour a GitHub Action looks everyone up on Blizzard's API, saves what changed and
publishes the page with GitHub Pages.

## Set it up on github.com

Everything happens in the browser, signed in to your own GitHub account. No git or other tools are needed.

1. **Create a repository.** Make it **public**, because GitHub Pages is free only for public repositories. Tick **Add a
   README file**. Name it, for example, `forever-crew`. Blizzard's API terms don't allow their trademarks in a site's
   name or address, so leave out words like "wow", "warcraft" and "blizzard".
2. **Add your Blizzard key.** Go to **Settings → Secrets and variables → Actions → New repository secret**. Add
   `BLIZZARD_CLIENT_ID` and `BLIZZARD_CLIENT_SECRET` as two secrets, with the values from your client on
   develop.battle.net.
3. **Turn on Pages.** Go to **Settings → Pages → Build and deployment** and set **Source** to **GitHub Actions**.
4. **Upload the files.** On the repository's main page, choose **Add file → Upload files**. Drag in everything in this
   folder: `crew.json`, `README.md`, `.gitignore`, and the folders `.github`, `data`, `scripts` and `site`. Then commit.
   - Finder hides names that start with a dot. Press **⌘⇧.** (Command-Shift-period) in the folder to show `.github`
     and `.gitignore`.
   - Afterwards, check that the repository shows a `.github` folder. If it doesn't, choose **Add file → Create new
     file**, type `.github/workflows/update.yml` as the name, paste in that file's contents and commit.
5. **Watch the first update.** Uploading starts the first run: open the **Actions** tab and click it. When it's green,
   about a minute later, the site is at `https://<your-username>.github.io/<repository-name>/`. The link also shows on
   the finished run.

After that it runs by itself every hour, at about 17 minutes past. To run it right away, go to **Actions → Update
Forever Crew → Run workflow**.

## Add or remove someone

On github.com, open `crew.json`, click the pencil icon, add a line and commit:

```json
{"name": "Firstname Surname", "region": "eu", "player": "Sam"}
```

Put a comma between lines. `player` is optional and shows as "Played by Sam" on the card. The site updates right after
the commit.

A character only shows up when all of these are true:
- it is level 10 or higher
- it has logged out at least once
- its Battle.net account allows community sites and apps (Account Settings → Privacy → Game Data & Profile)

Taking a line out deletes everything the site keeps about that character at the next update.

## Change the page or the script later

Upload only the files that changed, never the whole folder again.

1. On github.com, open the folder the file belongs in, for example `site` for `index.html`.
2. Choose **Add file → Upload files**, drag the file in and commit. It replaces the file with the same name, and the
   site updates about a minute later.

Never upload `data/` or `site/portraits/` again. The hourly run keeps newer versions there, and an old copy would undo
them.

## Good to know

- **The API is undocumented.** Blizzard hasn't documented the WoW Forever part of its API yet. It works, but it could
  change.
  - If every lookup fails, the run fails, GitHub emails you, and the page keeps showing the last good data.
  - If one character fails, the run log shows a warning and the next hour tries again.
- **Missing characters.** If Blizzard stops finding one character while it still finds the others, its data is deleted
  after 30 days, as Blizzard's API terms require. This happens, for example, if its owner turns off community sites and
  apps.
- **Item levels come from Wowhead**, fetched once per item. If Wowhead stops answering, weapons still get their damage
  per second from Blizzard. Other new items then have no item level, so fewer of them count as great upgrades.
- **Gear score** is calculated here with the GearScore addon's item formula. It is a different number from the one
  ClassicArmory shows.
- **Scheduled runs can pause.** GitHub pauses them in a public repository after 60 days without activity. If nobody
  plays for two months, nothing changes, so GitHub may email you; turn it back on in the Actions tab.
- **Blizzard's API terms** also require crediting Blizzard, having a privacy policy (`site/privacy.html`) and keeping
  the site free.
- **New client secret:** if you create one on develop.battle.net, update the `BLIZZARD_CLIENT_SECRET` secret.

## What's where

| Path | What it holds |
| --- | --- |
| `crew.json` | Who is on the site |
| `data/` | Characters, level history, gear, great upgrades, and a cache of item levels. The hourly run commits changes here. |
| `site/` | The page (`index.html`), the privacy page and the portraits |
| `scripts/update.py` | The hourly lookup and comparison |
| `scripts/test_update.py` | Its tests, which also run before every update: `python3 -I scripts/test_update.py` |
| `.github/workflows/update.yml` | The hourly schedule and the publishing step |

The level history and upgrades before December 9, 2026 came from ClassicArmory lookups. The levels marked "Noted by
hand" were told by a player.
