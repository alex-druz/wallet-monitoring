# Incident 04: a win for a round the wallet never saw

| | |
|---|---|
| **Symptom** | "Transaction not found" in "Business errors and rejected requests"; a player says a win was not paid |
| **Severity** | High for the player: the game showed a win, the balance did not change |
| **Root cause** | The win came for a `roundId` with no bet in the wallet |
| **Outcome** | The wallet rejected the win with error 5; the round needs a manual check with the provider |

## What the dashboard showed

- **Business errors and rejected requests**: a steady line of `Transaction not found`
- **Errors**: no change. This is a **business error** (`level: warn`, HTTP 200), not a failure, so it does not
  show up as red. Easy to miss if only the red numbers are watched

## Investigation

**1. Find the rejected wins**

```logql
{service="wallet", level="warn"} | json | endpoint="win" | errorCode="5"
```

```json
{"time": "2026-12-12T13:34:49.378Z", "service": "wallet", "level": "warn", "event": "wallet_request",
 "endpoint": "win", "playerId": "player-1003", "roundId": "round-1797082489-1971",
 "transactionId": "round-1797082489-1971-win", "amount": 2, "httpStatus": 200, "errorCode": 5,
 "description": "Transaction not found", "durationMs": 1,
 "notes": ["no bet in round round-1797082489-1971, rejecting the win"]}
```

The `notes` field says it directly: there is **no bet in this round**.

**2. Look for the bet of that round on both sides**

```logql
{service=~"wallet|provider"} |= "round-1797082489-1971"
```

| Time (UTC) | Side | Line (short) |
|---|---|---|
| 13:34:49.378 | wallet | `win` 2 SEK → `errorCode: 5`, `Transaction not found` |
| 13:34:49.379 | provider | `win` → `errorCode: 5`, `outcome: business_error` |

Only the win, on both sides. **The provider never sent a bet for this round.** If the bet were in the provider's
log but not in the wallet's, the cause would be different: the bet got lost on the way (see incident 01).

**3. How often does it happen?**

```logql
sum(count_over_time({service="wallet"} | json | endpoint="win" | errorCode="5" [1h]))
```

About one rejected win per minute in this setup (the `win_no_bet` scenario is 2% of rounds).
In production even one a day is worth a ticket: every case is a player who saw a win and did not get it.

## Possible causes in a real integration

| What the logs show | Likely cause |
|---|---|
| No bet on either side | The provider sent a win for a round it did not start: a bug on the provider side, or the bet was sent to another environment (staging vs production) |
| A bet in the provider's log, none in the wallet's | The bet never reached the wallet: a network problem or a timeout before the request arrived |
| A bet in the wallet with another `roundId` | The provider changed the `roundId` between the bet and the win |
| A bet that was refunded | The win came after the round was cancelled |

## Why the wallet is right to reject it

Paying a win without a bet would let a broken or misused integration create money: the player gets paid for a
round they never paid into. So the wallet says no and keeps a clear trace (`errorCode: 5` plus a note).
The player's problem is real, though, and needs a human: the provider checks its round, and if the round was
real, the win is paid manually or the round is re-sent correctly.

## Actions

| Who | Action |
|---|---|
| Support | Collect `playerId`, `roundId`, time; send them to the provider with the wallet log line |
| Provider | Check its own log for the round: was the bet sent, to which environment, with which `roundId` |
| Wallet team | Nothing to fix in the wallet; keep the note in the log, it saves time in every ticket |
| Monitoring | Watch business errors too: alert when `errorCode="5"` on wins goes above a normal level |

## The same search in AWS CloudWatch Logs Insights

```
fields @timestamp, playerId, roundId, transactionId, amount
| filter service = "wallet" and endpoint = "win" and errorCode = 5
| sort @timestamp desc
```
