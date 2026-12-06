"""Draft weekly updates to data/entries.json with Claude, for human review.

Runs weekly on GitHub Actions. Claude searches the web for developments
since the register's as-of date and returns proposed changes as JSON.
This script checks them, applies them to data/entries.json and writes a
summary for the pull request. Nothing goes live until the author merges
that pull request on GitHub.

Needs the repository secret ANTHROPIC_API_KEY. Uses only the standard library.
Optional environment variables: MODEL, MAX_SEARCHES, PR_BODY (output path),
MOCK_RESPONSE (path to a saved JSON answer, for testing without the API).
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "entries.json"
API = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("MODEL", "claude-sonnet-5-5")
MAX_SEARCHES = int(os.environ.get("MAX_SEARCHES", "12"))
# Prices used only for the cost estimate shown in the pull request (USD).
PRICE_IN, PRICE_OUT, PRICE_SEARCH = 2 / 1e6, 10 / 1e6, 10 / 1000
STATUSES = {"force", "deadline", "draft", "court", "watch"}
EDITABLE = {"status", "date", "shown", "due", "due_label", "title", "body", "what", "who", "so_what", "sources"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UA = "Mozilla/5.0 (compatible; IndiaTechPolicyTracker/1.0)"


def set_output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def build_prompt(data, today):
    compact = [{k: e.get(k) for k in ("id", "sector", "status", "date", "due", "title", "what")} for e in data["entries"]]
    sectors = sorted({e["sector"] for e in data["entries"]})
    return f"""You maintain the India Tech Policy Tracker, a public register of Indian AI and technology policy developments written for companies operating in India. Today is {today}. The register was last reviewed on {data['as_of']}.

Search the web for developments between {data['as_of']} and {today} that matter to this register:
1. Changes to entries already in the register (a draft finalised, a case decided or listed, a deadline moved, a consultation opened or closed).
2. Significant new Indian developments in these sectors: {', '.join(sectors)}. Include government notifications, regulator circulars, court rulings, bills and formal consultations. Skip opinion pieces, company announcements and minor news.

Current register (id, sector, status, date, due, title, what):
{json.dumps(compact, ensure_ascii=False)}

Rules:
- Report only facts you found in search results during this task, each with the date it happened. Never rely on memory for anything after {data['as_of']}.
- Every update and every new entry must cite at least one source URL that you actually saw in results. Prefer government sites (gov.in, nic.in, rbi.org.in, sebi.gov.in, sci.gov.in) and established outlets.
- At most 8 changes in total. If nothing material happened, return empty lists.
- Status is one of: force (in force), deadline (a dated compliance deadline ahead), draft (draft or consultation), court (in court), watch (signal to watch).
- Use "due" (YYYY-MM-DD) only for a fixed future date, with "due_label" as a short phrase for the timeline.
- Style: plain sentences under 25 words, specific dates and numbers, no em dashes, British spelling. "what" is 2 to 4 sentences of fact. "who" names affected parties. "so_what" is one or two sentences of practical advice for a company; the author will rewrite it.
- For updates, include only the fields that change. Write "what" in full if you change it.

Reply with your findings as one JSON object inside a ```json code block, exactly in this shape:
{{
  "summary": "One or two sentences on what changed this week.",
  "updates": [
    {{"id": "existing-id", "reason": "what happened, with date", "changes": {{"status": "...", "what": "...", "sources": [{{"label": "Publisher, D Mon YYYY", "url": "https://..."}}]}}}}
  ],
  "new_entries": [
    {{"sector": "one of the sectors above", "status": "...", "date": "YYYY-MM-DD", "shown": "D Mon YYYY", "title": "...", "body": "Issuing body", "what": "...", "who": "...", "so_what": "...", "sources": [{{"label": "...", "url": "https://..."}}]}}
  ],
  "pending": ["optional replacement list of undated items still awaited, or omit"]
}}"""


def call_claude(prompt):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        print("ANTHROPIC_API_KEY is not set. Add it under Settings > Secrets and variables > Actions. Skipping.")
        return None, {}
    messages = [{"role": "user", "content": prompt}]
    usage = {"input_tokens": 0, "output_tokens": 0, "web_search_requests": 0}
    body = None
    for _ in range(6):  # continue through pause_turn, at most a few times
        payload = {
            "model": MODEL, "max_tokens": 16000, "messages": messages,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": MAX_SEARCHES,
                       "user_location": {"type": "approximate", "country": "IN"}}],
        }
        req = urllib.request.Request(API, data=json.dumps(payload).encode(), headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                body = json.loads(r.read())
        except urllib.error.HTTPError as e:
            sys.exit(f"Claude API error {e.code}: {e.read().decode(errors='replace')[:800]}")
        u = body.get("usage", {})
        usage["input_tokens"] += u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        usage["output_tokens"] += u.get("output_tokens", 0)
        usage["web_search_requests"] += (u.get("server_tool_use") or {}).get("web_search_requests", 0)
        if body.get("stop_reason") != "pause_turn":
            break
        messages.append({"role": "assistant", "content": body["content"]})
    text = "".join(b.get("text", "") for b in body.get("content", []) if b.get("type") == "text")
    return text, usage


def extract_json(text):
    m = re.findall(r"```json\s*(\{.*?\})\s*```", text, re.S)
    raw = m[-1] if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)


def check_url(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status < 400
    except urllib.error.HTTPError as e:
        return e.code in (401, 403, 405, 429)  # page exists but blocks scripts
    except Exception:
        return False


def valid_sources(srcs):
    return isinstance(srcs, list) and srcs and all(
        isinstance(s, dict) and s.get("label") and str(s.get("url", "")).startswith("https://") for s in srcs)


def slug(t):
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:48]


def main():
    today = date.today().isoformat()
    data = json.loads(DATA.read_text(encoding="utf-8"))
    by_id = {e["id"]: e for e in data["entries"]}

    if os.environ.get("MOCK_RESPONSE"):
        text, usage = Path(os.environ["MOCK_RESPONSE"]).read_text(encoding="utf-8"), {}
    else:
        text, usage = call_claude(build_prompt(data, today))
    if text is None:
        set_output("changed", "false")
        return
    try:
        plan = extract_json(text)
    except ValueError as e:
        print("Could not read Claude's answer as JSON:", e)
        print(text[:3000])
        set_output("changed", "false")
        return

    applied, rejected, links = [], [], []

    for u in plan.get("updates", []) or []:
        e = by_id.get(u.get("id"))
        ch = {k: v for k, v in (u.get("changes") or {}).items() if k in EDITABLE}
        problem = None
        if not e:
            problem = f"unknown id {u.get('id')!r}"
        elif not ch:
            problem = "no editable fields"
        elif "status" in ch and ch["status"] not in STATUSES:
            problem = f"bad status {ch['status']!r}"
        elif any(k in ch and ch[k] and not DATE_RE.match(str(ch[k])) for k in ("date", "due")):
            problem = "bad date format"
        elif "sources" in ch and not valid_sources(ch["sources"]):
            problem = "sources missing or not https"
        elif "sources" not in ch:
            problem = "no source cited for the change"
        if problem:
            rejected.append(f"Update to `{u.get('id')}`: {problem}")
            continue
        # keep earlier sources too, new ones first, no duplicates
        old_srcs = e.get("sources", [])
        urls = {s["url"] for s in ch["sources"]}
        ch["sources"] = ch["sources"] + [s for s in old_srcs if s["url"] not in urls]
        e.update(ch)
        e["updated"] = today
        applied.append(("update", e, u.get("reason", ""), list(ch.keys())))
        links += [s["url"] for s in ch["sources"] if s["url"] in urls]

    for n in plan.get("new_entries", []) or []:
        need = ("sector", "status", "date", "shown", "title", "body", "what", "who", "so_what", "sources")
        missing = [k for k in need if not n.get(k)]
        if missing or n["status"] not in STATUSES or not DATE_RE.match(n["date"]) or not valid_sources(n["sources"]):
            rejected.append(f"New entry `{n.get('title', '?')}`: missing or invalid {missing or 'status, date or sources'}")
            continue
        n = {k: n[k] for k in n if k in EDITABLE | {"sector"}}
        n["id"] = base = slug(n["title"])
        i = 2
        while n["id"] in by_id:
            n["id"] = f"{base}-{i}"
            i += 1
        n["updated"] = today
        data["entries"].append(n)
        by_id[n["id"]] = n
        applied.append(("new", n, "", []))
        links += [s["url"] for s in n["sources"]]

    if isinstance(plan.get("pending"), list) and plan["pending"] and applied:
        data["pending"] = [str(p) for p in plan["pending"]][:8]

    if not applied:
        print("No changes proposed this week.", plan.get("summary", ""))
        for r in rejected:
            print("Rejected:", r)
        set_output("changed", "false")
        return

    data["as_of"] = today
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    bad_links = [u for u in dict.fromkeys(links) if not check_url(u)]
    cost = usage.get("input_tokens", 0) * PRICE_IN + usage.get("output_tokens", 0) * PRICE_OUT + usage.get("web_search_requests", 0) * PRICE_SEARCH

    lines = ["## Register updates drafted by Claude", "", plan.get("summary", "").strip(), "",
             "**Nothing here is live until you merge.** Before merging, open each source and check the facts. "
             "Rewrite every \"What to do\" note marked below in your own words. "
             "To edit, open the **Files changed** tab, click the three dots on `data/entries.json` and choose **Edit file**.", ""]
    if bad_links:
        lines += ["### Links that did not open", "Check these by hand; remove or replace any that are wrong.", ""] + [f"- {u}" for u in bad_links] + [""]
    for kind, e, reason, fields in applied:
        if kind == "update":
            lines += [f"### Updated: {e['title']}", f"*{reason}*  ", f"Changed: {', '.join(fields)}", "", f"> {e['what']}", ""]
            if "so_what" in fields:
                lines += [f"What to do (drafted, rewrite in your words): {e['so_what']}", ""]
        else:
            lines += [f"### New: {e['title']}", f"{e['sector']} · {e['status']} · {e['shown']}", "", f"> {e['what']}", "",
                      f"Who is affected: {e['who']}", "", f"What to do (drafted, rewrite in your words): {e['so_what']}", ""]
        lines += ["Sources: " + " · ".join(f"[{s['label']}]({s['url']})" for s in e["sources"][:4]), ""]
    if rejected:
        lines += ["### Proposals rejected by the checks", ""] + [f"- {r}" for r in rejected] + [""]
    if usage:
        lines += [f"<sub>Model {MODEL} · {usage.get('web_search_requests', 0)} searches · estimated cost ${cost:.2f}</sub>"]

    out = Path(os.environ.get("PR_BODY", ROOT / "pr_body.md"))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(applied)} changes applied, {len(rejected)} rejected, {len(bad_links)} links to check. Summary in {out}")
    set_output("changed", "true")


if __name__ == "__main__":
    main()
