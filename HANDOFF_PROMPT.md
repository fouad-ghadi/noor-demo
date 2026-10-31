# Handoff prompt — paste everything below the line into a new Claude Code session

> Open the new session in `C:\Users\fouad\noor-demo` (Windows, PowerShell). `CLAUDE.md` loads automatically and
> already describes the NOOR project; this prompt adds what happened in the last session (19–22 Nov 2026).
> This file is not committed: delete it once you have pasted it, or ask Claude to add it to `.gitignore`.

---

I'm Fouad (GitHub `fouad-ghadi`), a student at École Centrale Casablanca, working on Windows with PowerShell. I'm a beginner with tooling, so give me exact PowerShell commands step by step. Read `CLAUDE.md` first: it describes the NOOR Demo project (FastAPI + SQLite backend, React frontend, live on https://noor-demo.onrender.com, every push to `main` redeploys). My rules: run the frontend build before any commit, warn me before any push (the site is live), keep `CLAUDE.md` up to date, French comments and French commit messages.

Here is what was done in the previous session and what comes next. There are three threads.

## 1. NOOR Demo: audit done, fixes NOT applied yet (main next step)

A full repo audit (`/ponytail-audit`) was run. **No code was changed.** Findings 1 and 2 were confirmed by calling the backend services on a copy of `backend/noor.db` (the real DB was not touched).

**Must fix**
1. **Unknown product id breaks the doctor list or planning page.** `backend/app/services/visit_service.py:154-155` (`submit_report`: `visit.products` / `visit.samples`) and `backend/app/services/doctor_service.py:251-262` (`_apply_prescriptions`) store product ids without checking they exist. SQLite doesn't enforce foreign keys (no `PRAGMA foreign_keys`). Proven: a report with `product_ids=[9999]` then makes `list_visits` crash (`'NoneType' object has no attribute 'brand_name'` in `VisitOut.from_model`); a doctor created with prescription `{product_id: 9999, status: "regulier"}` makes `list_doctors` crash. The supervisor's views break too.
   Fix: before saving, look the ids up in `products` and return HTTP 400 "Produit inconnu" for unknown ones (about 4 lines in each place, covering the products, samples and prescriptions lists).
2. **A date with a time zone gives a 500, but the visit is already saved, one hour off.** `backend/app/schemas/visit.py:116, 122, 129, 137` (`planned_at` in `VisitCreate` and `VisitReschedule`, `new_planned_at`, `actual_at`) accept aware datetimes like `...T09:00:00Z`. The visit is committed with the time zone dropped, then `from_model` crashes comparing naive and aware datetimes. The user retries, which creates duplicates.
   Fix: use Pydantic `NaiveDatetime` on those 4 fields, so the request is refused with a 422 before anything is saved. The React app already sends naive local strings (`${date}T${time}:00`, `toApiDateTime` in `frontend/src/lib/format.ts`), so it doesn't need to change.

**Should fix**

3. **No automated tests at all.** Add one pytest file with a temporary SQLite DB covering:
   - a rep asking for another rep's `delegue_id` gets 403 (`services/access.py`);
   - the supervisor sees only their team;
   - an unknown product gets 400 (finding 1).

   `pytest` is a dev-only dependency. Note: `fastapi.testclient` needs `httpx2`, which is not installed in `backend/.venv`; either install it as a dev dependency or test the services directly.
4. **Two thresholds for "behind on objectives".** `services/objective_service.py:30` marks a rep "en_retard" below 90% of where they should be, while `services/alert_service.py:125` only raises the alert below 85%. A rep at 87% sees "En retard" but gets no alert.
   Fix: one threshold for both, e.g. the alert fires when `progress.status == "en_retard"`.
5. **Two ways to count "days since last visit".** `services/alert_service.py:78` uses `(current - last_dt).days`, i.e. full 24-hour periods. The lists use calendar days (`doctor_service.days_since`).
   Fix: use `days_since(last_dt)` in `alert_service` (one line).

**Nice to have**

6. `doctor_service.get_doctor_detail` (line ~206) lazy-loads product names one by one. Reuse `visit_service._load_options()`.
7. Delete the unused `frontend/src/components/ui/progress.tsx` and `separator.tsx` (−53 lines; `radix-ui` stays because other components use it).

The fake login (`X-User-Id` header, plain-text passwords) is a documented demo choice, not a bug. Not audited in depth: the frontend pages, `seed.py`, the AI placeholder modules (`backend/app/ai`, `api/ai.py`), the Render logs.

**What I want next:** fix 1 and 2 first (small diff, French comments), add the test from 3, run the frontend build, show me the diff, and wait for my OK before committing and pushing to `main`. Then 4 and 5. After that, the roadmap in `CLAUDE.md`: check the UptimeRobot monitor and the nightly reseed, the AI modules (one per student, `docs/EXTENSIONS_IA.md`), Playwright tests, and the Impeccable UI pass (rep dashboard first).

## 2. Ponytail plugin (Claude Code): current state

- Ponytail ("lazy senior dev" mode, https://github.com/DietrichGebert/ponytail, MIT) is installed **through the Claude desktop app**: the skills `ponytail`, `ponytail-audit`, `ponytail-review` and more. The duplicate copy installed from the command line (`ponytail@ponytail` plus its marketplace) was **uninstalled**. A leftover folder `~/.claude/plugins/cache/ponytail` is inert.
- Level last used: `lite`. Commands: `/ponytail lite|full|ultra|off`, `/ponytail-audit`, `/ponytail-review`.
- **The band** (the bar above the prompt box showing task cost, tokens, agent time, reuse and tests) is **ON**. The switch is the file `~/.claude/.ponytail-band` (content `off` = hidden, no file = shown). In the last session, `/ponytail band` didn't flip it by itself (the hooks didn't fire), so the file was edited by hand. Check whether `/ponytail band` works in the new session.
- The band's cost is an estimate at API list prices, not my bill. The task log and board are in `~/.config/ponytail/band/` (local only; no webhook configured).
- Conflict to watch: ponytail asks for few comments, but `CLAUDE.md` asks for French comments readable by the jury. **CLAUDE.md wins.**

## 3. Laprophan (LPH) IPO — personal, not part of NOOR (only if I ask)

- I subscribed to **14 shares at 341 MAD** (Type II tranche). Total blocked: **4,821.26 MAD** (fees 0.99% incl. VAT).
- Report written: `C:\Users\fouad\Desktop\Laprophan_LPH_IPO_Analysis_2026-11-19.pdf` (16 pages). Sources: the prospectus PDFs on my Desktop plus press.
- **Dates:** allocation **23/11/2026** (check that "Quantité attribuée" = 14 in the broker app), first listing **25/11/2026**, settlement 30/11. Sessions 1–5 can move ±20% per session (session 1 range 272.80–409.20), then ±10%.
- **Press results (not official yet; official results on 25/11):** ~7x oversubscribed, ~44,000 subscribers, Type I ~9x, Type II ~1.6x. That level puts my expected allocation at 14/14.
- **Break-even sell price:** 347.82 MAD. Scenario estimates for session 1 were A 10% (limit-up), B 30% (+10–20%), C 30% (+3–10%), D 17% (flat), E 13% (below). The full playbook is in the PDF.
- Valuation after the IPO shares are counted: bear 251 / base 338 / bull 460 MAD.
- Claude is not a licensed financial adviser: any update should be analysis and options, and I make the decisions.
- Possible follow-up: update the report with the official BVC results and the session-1 opening price on 25/11.
