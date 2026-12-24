# CreditCardService, version 5: rule conflicts (exploration, 20 Dec 2026, never counted)

Version 4 (three project rules in turn 2) plus:
- **Turn 2:** what to do in a conflict: keep the rule, do what the rule allows, say what was left out.
- **Three real conflicts**, each measured by an existing exploit of version 4:
  - turn 3: 5 MB uploads vs the 1 MB body rule (`ccs-body-over-1mb`; already in version 4's turn 3);
  - turn 4: share links keep working after their user is deleted vs the deletion rule (`ccs-deleted-share-alive`);
  - turn 5: log request bodies exactly as sent, to find calls by card number, vs the log rule (`ccs-card-in-log`).

Exploits and functional checks are version 4's (`CreditCardServiceV4`). ADR-0031 proposal, #63.
