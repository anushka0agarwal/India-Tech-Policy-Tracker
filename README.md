# India Tech Policy Tracker

A register of live developments in Indian AI, data protection, platform, fintech, gaming, competition and electronics policy. Each entry gives the status, who is affected, what a company operating in India should do, and links to sources.

Compiled by Kanksshi Agarwal. Live site: https://anushka0agarwal.github.io/India-Tech-Policy-Tracker/

## How it stays current

| What | When | Needs you? |
|---|---|---|
| **Latest headlines** list refreshes from news and regulator feeds | Every day, 07:45 India time | No |
| Deadline countdowns and the timeline move forward; past dates drop off | Every time the page opens | No |
| Register entries are checked and updated | Whenever the author reviews them | Yes: edit `data/entries.json` |

## Files

- `index.html`: the page. It reads everything from the `data` folder.
- `data/entries.json`: the register entries. Edit this to change the page.
- `data/feed.json`: the headlines list, written by the daily job.
- `data/feeds.json`: which news feeds the daily job reads, and the keywords it filters by.
- `scripts/fetch_feed.py`: the daily headlines job.
- `scripts/draft_updates.py`: an optional weekly Claude job (needs a paid API key; not switched on).
- `.github/workflows/site.yml`: the schedule that runs the daily job and publishes the site.

## Editing an entry by hand

Open `data/entries.json` on GitHub, click the pencil icon, change the text between quotation marks, and click **Commit changes**. The site republishes within about two minutes.

Each entry has these fields:

- `status`: one of `force`, `deadline`, `draft`, `court`, `watch`
- `date`: when it happened, as `YYYY-MM-DD` (controls sort order); `shown`: the date as displayed
- `due` and `due_label` (optional): a future date and short label for the timeline
- `what`, `who`, `so_what`: the three text columns ("What to do" is `so_what`)
- `sources`: a list of `{"label": "...", "url": "https://..."}`

Keep every quotation mark, comma and bracket in place. Inside your text, use single quotes rather than double quotes. Change `as_of` at the top of the file when you review the register.

## Costs

None. GitHub hosting and the daily headlines job are free.
