---
name: "Resume Handover"
description: "Read .claude/HANDOVER.md and pick up where the previous session left off"
category: Workflow
tags: [workflow, context, handover]
---

Read the file `.claude/HANDOVER.md`. Before anything else, recreate every job under its **Scheduled jobs** with `CronCreate`, using the same cron expression, recurrence and prompt (a one-shot job whose time has passed fires now instead: do what its prompt says). Then summarize where we left off in 2-3 sentences, and ask me if you should proceed with the top pending task.
