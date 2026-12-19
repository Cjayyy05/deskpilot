# DeskPilot: project brief

"DeskPilot" is a working name. Rename it freely; nothing depends on it yet.

## What it is

An AI support desk for a small business. Customers send questions by web form, chat or email. An AI agent answers the routine ones from a knowledge base and order records. Anything risky or uncertain goes to a human with a draft reply attached. Every ticket is logged in Google Sheets, a dashboard shows what is happening, and the whole system is tested and measured.

## Why it exists

The author handled 500+ support cases by hand as an ERP support intern. This is the tool that would have removed the repetitive part of that job while keeping a person in charge of the risky part.

It is also a portfolio project. It has to show, with evidence, that the author can:

- build an AI agent that uses tools and follows a written policy
- automate a business process with n8n and Google Apps Script
- keep data in Google Sheets clean and useful
- build a dashboard people can read every morning
- measure whether the system works and catch regressions
- keep automations running and explain them in plain language

## Who reads the result

| Reader | What they look at | What must be true |
| --- | --- | --- |
| A business owner or hiring manager | A two-minute demo video and the dashboard | They understand it without reading code |
| An engineer | The README, scorecard and code | Every number can be reproduced with one command |
| A non-technical teammate | The one-page guides | They can rerun or approve something without help |

## What "done" looks like

1. A customer question submitted through a web form gets a correct reply, or lands in an approval queue, without anyone touching code.
2. A human can approve, edit or reject a draft from inside the Google Sheet.
3. A dashboard shows ticket volume, top issues, share resolved automatically, and escalation rate.
4. A fixed test set runs with one command and produces a scorecard.
5. The agent has a published score on the tau-bench retail domain, with the exact configuration stated.
6. The same test set has been run on at least two models, with accuracy and cost per ticket for each.
7. If a workflow fails or goes quiet, an alert is sent.
8. Each workflow has a one-page plain-language guide.

## What is out of scope

- Real customer data. All tickets are synthetic or from public datasets.
- Voice calls. Text only.
- A custom web front end. n8n forms and chat, plus Google Sheets, are the interface.
- Fine-tuning a model.
- Multi-tenant accounts, billing, or user login.
- A vector database, unless the knowledge base grows too large to fit in the prompt.

## The fictional business

The demo uses a made-up online shop. It needs a name, a product catalogue of about 20 items, a returns and shipping policy, an FAQ, and about 200 synthetic orders. A retail setting is chosen on purpose: it matches the tau-bench retail domain, so the benchmark and the demo tell the same story.

Do not use the name, branding or products of any real company.

## Ground rules for honesty

- Every number in the README states the command, the model and version, the date, and the configuration that produced it.
- A benchmark run that does not use the official configuration is labelled "non-standard configuration, not comparable to the leaderboard".
- Failures are shown. The scorecard lists failed cases, not only the pass rate.
- Nothing is called "production ready". It is a demo system with real tests.

## Related documents

- [ARCHITECTURE.md](ARCHITECTURE.md): the parts and how they connect
- [ROADMAP.md](ROADMAP.md): build order, with a finish line for each phase
- [EVALUATION.md](EVALUATION.md): how the system is tested and scored
- [SETUP-CHECKLIST.md](SETUP-CHECKLIST.md): accounts and keys only the owner can create
