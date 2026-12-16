# Demo video script (about 2.5 minutes)

**Before recording**

- `make up`, then open http://localhost:3000 in a clean browser window at 1500 px wide.
- Run alert `Aceec5e18409f` a few minutes earlier, so a finished case is ready.
- Pick a second alert with status "Not run" for the live part. Record in the morning or late
  evening, when the free model service is less busy.

| Time | Show | Say |
|---|---|---|
| 0:00 | The alert queue | "Banks get thousands of money-laundering alerts a day, and more than nine in ten are false alarms. An analyst can spend an hour on each. This does the first pass in about a minute." |
| 0:15 | Click **Investigate** on the second alert; steps tick off | "Three agents work in parallel: one reads the payments, one follows the network of accounts, one screens sanctions and news. Then the system recommends closing or escalating, and drafts the report." |
| 0:40 | Open the finished case `Aceec5e18409f` | "Here is one it escalated. Only two counterparties, so it looks harmless. But the money was passed on in a similar amount within days, as one link in a chain." |
| 1:00 | Click an AI sentence; its evidence lights up | "Every sentence links to its evidence. And the AI never writes a number: it writes a placeholder, and code fills in the real value. So it can't invent an amount." |
| 1:20 | The **Past alerts** tab | "A risk model shows how similar past alerts turned out, and why. I tested whether the AI decides better than this model. It doesn't, and alone it would have closed 10 of 60 real cases. So the AI explains, and code controls what may close." |
| 1:45 | Ask: "Did the biggest recipient pay anyone else?" | "Investigators can ask follow-up questions. The answer is cited too." |
| 2:05 | Choose **Override**, show that a reason is required, then approve instead | "A person makes the final call, and every step is logged." |
| 2:20 | The **History** tab, then the README results table | "I measured each part, and kept only what helped. The code, the decisions and the results are on GitHub." |

**If the live run is slow**, cut to the finished case and say "this takes about a minute".
