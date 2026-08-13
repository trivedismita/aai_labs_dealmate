---
name: dealmate-standup
description: Draft the Dealmate weekly update for the Applied AI Labs Batch 4 Workplace group. Use when asked for the weekly/standup update, EOW post, or Batch 4 post. Pulls GSD task states, progress-log meeting notes, and repo activity; outputs the Bazaar-format post. Never posts without explicit user confirmation.
---

# Dealmate Weekly Update Skill

## Inputs (gather in order)

1. **GSD project state** — `meta tasks.gsd.task list --project-id=3196893067184614` (limit 50). Note per-task: title, assignee, progress since last update.
2. **Meeting notes** — `meta google.docs get --id=1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc --tab-id=t.2f5rpn9c2rtw --output=ghtml`. Use the newest dated entry; capture decisions, blockers, owner updates.
3. **Repo activity** — GitHub API for `metainternal-aai/aai-labs-dealmate`: commits + merged PRs since last update (ask the user for the token or use their gh auth).
4. **Progress doc** — `meta google.docs get --id=1bLCX0feAyxXJW6ve4KM9iJyhzvUk7rJjTQrHoHOkwCg --output=ghtml` for changed milestone/scope status.

## Output format (match Batch 4 conventions — see Bazaar/Knots/Quantica posts)

```
# 🤝 [AAI Labs] Dealmate — Week N Update
[Canonical Doc] | [MVP Plan] | [AMT] | [GSD]

📣 **TL;DR** — one line, lead with gate/milestone status
## ✨ Highlights — 2-4 bullets, concrete wins with numbers where possible
## ✏️ Progress Update — per track (Feed UI, API schema, Profile, Ingestion), one bullet each: what landed, what's in flight
## 🥑 Avocado Learnings / Training Data Generated — trace corrections, SWE/T-bench tasks authored, surveys
## 🆘 Need Help With — blockers or "No blockers"
## 📆 What's Next — 2-4 bullets tied to timeline (code complete Aug 24, demo Aug 31)
```

## Rules

- **Draft, never auto-post.** Create as `--draft` in the team group (1588148966195247) and hand the user the permalink for review. Publish only on explicit "post it".
- Person tags use `@[<workplace-id>:2048:Name]` syntax; resolve IDs with `meta people.resolve search`. Do not leave plain-string names for team members or the advisor.
- Hyperlink every artifact (docs, GSD, FigJam, pixelcloud).
- Numbers over adjectives: item counts, commits merged, tasks closed.
- Training-data section: state zero honestly ("Data floor ramps when correction UI is live") rather than omitting.
