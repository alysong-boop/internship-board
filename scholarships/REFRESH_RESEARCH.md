# Refresh research (monthly, run inside Claude Code)

The daily job only re-reads pages it already knows. This session finds what it can't: new awards, new
cycles, moved pages, and sources that were blocked. Run it about once a month.

**How to start:** open Claude Code in this repo and say:

> Follow scholarships/REFRESH_RESEARCH.md

## Rules (same as the first research pass)
- Official pages only: the sponsor's own site or the university/state page. No scraping of Scholarships.com, Fastweb, Niche or similar. Do not use their listings as a source of facts, only as a hint of a name to look up on the official site.
- Verify name, sponsor, amount, deadline, eligibility and URL on the official page before adding anything. Never invent or infer an amount or deadline. If unknown or rolling, say so in `deadline_text` and leave `deadline: null`.
- Do not get around CAPTCHAs or bot checks. Note the source as `blocked` and tell the user to look by hand.
- Never put private facts (GPA, citizenship, need, heritage) in any file other than `profile_private.yaml`.

## Steps
1. Run `.venv/bin/python scholarship_main.py --research-report`. It lists awards with unknown or passed deadlines, awards not verified for 60+ days, sources that were blocked or not found, pages flagged as gone, and the Needs-review queue.
2. **Deadlines and cycles.** For each award in the first two lists, open its official page. Update `scholarships/scholarships.yaml`: `deadline`, `deadline_text`, `amount`, `verified: <today>`. If the new cycle's dates are not posted, leave them and say so.
3. **Needs review.** For each entry in `scholarships/review_queue.yaml`, read the official page. If it is a real, applicable award, add a full entry to `scholarships.yaml` (copy the shape of a neighbor; `eligibility.requires` tokens must exist in `rules.yaml` `requires_map`) and delete it from the queue. If not applicable, delete it from the queue and say why in your report.
4. **Blocked / not found sources.** Retry each in `scholarships/sources.yaml` with `status: blocked` or `not_found`. Try the browser pane for 403s. Fix URLs, update `status` and `note`.
5. **Discovery.** Search the official sites for categories that are still thin, then add what you verify:
   - U-M: College of Engineering, ChemE, LSA (Italian), Honors, Financial Aid, Global Engagement, UROP/SURE, Weiser Center, Center for Entrepreneurship.
   - Louisiana: LOSFA / Board of Regents, Community Foundation of Southwest Louisiana, Calcasieu Parish and Lake Charles civic groups, Knights of Columbus (Louisiana), Diocese of Lake Charles, Saint Louis Catholic alumni.
   - Organizations: AIChE, ACS, Alpha Chi Sigma, SWE, Delta Gamma Foundation, Tau Beta Pi, Omega Chi Epsilon, IFT, NIAF and other Italian-American groups, packaging and plastics societies.
   - National: STEM, ChemE, research, PhD-track, study abroad, Italian, entrepreneurship, sustainability.
   Add every new source page you used to `sources.yaml` (set `role: index` for list pages so the daily job watches them).
6. **Check your work.** Run `.venv/bin/python -m unittest discover -s tests` (it validates ids, fields and `requires` tokens) and `.venv/bin/python scholarship_main.py --dry-run`.
7. **Report** to the user: what was added, what changed, what is still unverified or blocked, and anything they must check by hand. Do not commit unless they ask.
