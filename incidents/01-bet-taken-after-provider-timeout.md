# Incident 01: the provider timed out, but the bet was taken

| | |
|---|---|
| **Symptom** | "Provider timeouts" on the dashboard is above 0; a player says a bet failed but the balance changed |
| **Severity** | High: money moved, and one side does not know about it |
| **Root cause** | The wallet answered after 6 s, the provider waits 5 s |
| **Outcome** | Handled correctly: the provider refunded the bet, the player got the money back |

## What the dashboard showed

- **Provider timeouts**: 1 (orange)
- **Slowest answer**: 6 s (red, over the provider's 5 s limit)
- **Errors**: the same moment shows a wallet line with `level="error"`, but it is not an HTTP 500

So the wallet did not fail. It was **too slow**, and the provider gave up.

## Investigation

**1. Find the timed-out call on the provider side**

```logql
{service="provider"} | json | outcome="timeout"
```

```json
{"time": "2026-12-09T05:53:50.603Z", "service": "provider", "level": "error", "event": "wallet_call",
 "scenario": "timeout", "endpoint": "bet", "playerId": "player-1001",
 "transactionId": "round-1796795625-26-bet", "outcome": "timeout"}
```

The provider sent a bet and waited 5 s without an answer. It does not know if the money was taken.

**2. Follow the same `transactionId` on the wallet side**

```logql
{service=~"wallet|provider"} |= "round-1796795625-26-bet"
```

```json
{"time": "2026-12-09T05:53:51.595Z", "service": "wallet", "level": "error", "event": "wallet_request",
 "endpoint": "bet", "playerId": "player-1001", "transactionId": "round-1796795625-26-bet", "amount": 0.5,
 "httpStatus": 200, "errorCode": 0, "description": "OK", "clientGone": true,
 "notes": ["processed, holding the response for 6 s",
           "client already closed the connection (timeout), but the operation WAS done"]}
```

The wallet line came **one second after** the provider gave up. `errorCode: 0` means the bet was taken;
`clientGone: true` means nobody received the answer. Both logs are needed to see this: each side alone looks
like a different story.

(Lines shortened: only the fields that matter here. `durationMs` is left out; for every timeout of this
kind it is about 6000 on the wallet side and about 5000 on the provider side.)

**3. Check what the provider did next**

The same query shows a `refund` for `round-1796795625-26-bet` right after the timeout: the provider cancelled
the bet it was unsure about, and the wallet returned the 0.5 EUR.

## Timeline (UTC)

The two log times are from the run; the send time is 5 s before the provider's timeout.

| Time | Side | What happened |
|---|---|---|
| 05:53:45.6 | provider → wallet | bet 0.5 EUR sent |
| 05:53:45.6 | wallet | bet taken, balance reduced; the answer is held (slow wallet) |
| 05:53:50.6 | provider | 5 s passed, no answer: **timeout**, refund sent |
| 05:53:51.6 | wallet | answer sent to a closed connection (`clientGone: true`) |
| right after | wallet | refund for the bet: money returned |

## Why it ended well, and when it would not

The provider followed the standard rule for a timed-out bet: **refund it** (or retry with the same
`transactionId`). The wallet makes both safe, because every `transactionId` is processed only once.

It would go wrong if:

- the provider did **nothing** after the timeout: the player loses the bet amount, the round never finishes;
- the provider sent a **new** bet with a new `transactionId`: the player is charged twice;
- the refund arrived **before** the bet was processed: the wallet would refund nothing. This wallet remembers
  such a refund and rejects the late bet (error 6), so the money still stays with the player.

## Actions

| Who | Action |
|---|---|
| Support | Check the player's balance and that the refund line exists; if it does, tell the player the bet was cancelled |
| Wallet team | Find why the answer took 6 s; the wallet should answer well under the provider's limit |
| Both teams | Agree the timeout (here 5 s) and the rule after it (refund or retry, same `transactionId`) in the integration docs |
| Monitoring | Alert when "Provider timeouts" is above 0 for 5 minutes, or when the slowest answer is over 3 s |

## The same search in AWS CloudWatch Logs Insights

```
fields @timestamp, service, endpoint, transactionId, outcome, durationMs, clientGone
| filter transactionId = "round-1796795625-26-bet"
| sort @timestamp asc
```

Same idea: filter by a field of the JSON line, not by text, and read both sides in time order.
