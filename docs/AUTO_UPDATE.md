# Automatic updates from GitHub

The folder on the server becomes a clone of the repo. A cron job checks `master` every few minutes.
If there is something new it: takes a database backup, pulls, rebuilds the containers, waits until the app is healthy.
If the app does not come up, it goes back to the previous code and does not retry that commit.
Your `.env`, `backups/` and the database (Docker volume) are never touched by git.

## One-time setup (on the server, in the folder that runs 1.2.0)

Prerequisite: the pull request from `replace_in_repo.sh` is merged, so `master` contains 1.2.0.

```sh
cd /path/to/judo-calendar
scripts/backup.sh                       # safety first

git init -b master
git config core.fileMode false          # unzip may change file modes; ignore them
git remote add origin https://github.com/Zviracek/stk_calendar_generator.git
git fetch origin
git reset origin/master                 # "mixed" reset: points git at master, does NOT overwrite your files
git branch --set-upstream-to=origin/master master
git status
```

`git status` should show nothing under "Changes not staged" (untracked and ignored files such as `.env` are fine).
If it lists modified files, the server differs from the repo: look at `git diff`, and do not enable automatic updates until you
know why. `git checkout -- <file>` discards the server's version of that file.

Private repository: create a read-only deploy key (GitHub repo -> Settings -> Deploy keys), put the private key on the server
and use `git@github.com:Zviracek/stk_calendar_generator.git` as the remote URL instead.

## Turn on automatic updates

Try it once by hand (it should print nothing when you are up to date):

```sh
scripts/auto_update.sh; echo $?          # 0 = fine
```

Then add a cron line (`crontab -e` as the user that is allowed to run `docker`):

```
*/5 * * * * /path/to/judo-calendar/scripts/auto_update.sh >/dev/null 2>&1
```

What happened is in `update.log` in the same folder.

## Good to know

- Only `master` is deployed. Work on a branch and merge through a pull request; CI must be green first.
  Use `UPDATE_BRANCH=other-branch` in the cron line only if you really want a different branch.
- A failed update restores the CODE. Database changes already applied by a new version are not reversed:
  if needed, restore the backup the script took (`scripts/restore.sh backups/judo-DATE.sql.gz`) and note its name in `update.log`.
- If you edit a tracked file on the server by hand, updates stop (and say so in `update.log`). Make changes in the repo instead.
- To pause updates, comment the cron line out. To roll back by hand: `git reset --hard <commit>` then `docker compose up -d --build`;
  the script will not move forward again until a newer commit arrives on `master`, but note that it will pull the next one.
