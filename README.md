# ella-fincrime

ELLA (Evidence-Led, Look-only Assistant) is a planned web-based assistant for financial-crime investigators. It reads
from transaction, order, settlement and KYC sources and from existing transaction monitoring and case management
systems, then triages alerts and recommends a disposition with cited evidence. It never writes to those systems and
never runs workflow. A person takes every action.

Status: planning. There is no code yet.

Start with [PLAN.md](PLAN.md). The detailed design documents are in [docs/](docs/).

Licence: not yet chosen. Until a licence file is added, all rights are reserved. The intended terms are in
[docs/licence-analysis.md](docs/licence-analysis.md) and need legal review first.

## Before you commit

    git config core.hooksPath .githooks

The pre-commit hook scans staged files for secrets, oversized files, files that must never be tracked, and any terms
listed in `.denylist.local`. That file is git-ignored; create it locally with one term per line.
