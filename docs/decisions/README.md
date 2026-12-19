# Design decisions

The choices that shaped the system, each with the problem, what was chosen, and what was
measured.

| | Decision | In one line |
|---|---|---|
| 001 | [A small system on purpose](001-simplify-scope.md) | Three analysts, a code-only citation check, and closing gated by a risk score |
| 002 | [Data spike on HI-Small](002-data-spike.md) | Profile the data before fixing the monitoring rules |
| 003 | [A hosted open-weight model](003-hosted-model.md) | Open weights behind a standard interface, so a bank could host it |
| 004 | [A stronger risk score, shown to the model](004-risk-score-v3.md) | 150 small trees and a new network tool: alerts safely closable 31% → 54% |
| 005 | [Code limits what may close](005-automatic-closing.md) | The model can keep a case open, never close a risky one |
