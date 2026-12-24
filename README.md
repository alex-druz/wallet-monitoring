# wallet-monitoring

Troubleshooting an iGaming wallet through its logs. The
[wallet mock](https://github.com/alex-druz/igaming-wallet-mock) and a fake game provider run in Docker and
write JSON logs; **Grafana Alloy** collects them, **Loki** stores them, **Grafana** searches and shows them.
All on one laptop with one command.

[![stack](https://github.com/alex-druz/wallet-monitoring/actions/workflows/stack.yml/badge.svg)](https://github.com/alex-druz/wallet-monitoring/actions/workflows/stack.yml)
![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-F46800?logo=grafana&logoColor=white)
![Loki](https://img.shields.io/badge/Loki-F46800?logo=grafana&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)

## How it fits together

```
provider ──signed requests──▶ wallet          both write one JSON log line per call
                                │
alloy ── reads the containers' logs ──▶ loki ◀── grafana  http://localhost:3000
```

| Service | What it does |
|---|---|
| `wallet` | The wallet mock, built from its GitHub repo; JSON logs and a health check |
| `provider` | Plays rounds forever, like a game provider; some go wrong on purpose (see below) |
| `alloy` | Finds the `wallet` and `provider` containers, reads their logs, sends them to Loki |
| `loki` | Stores the logs and answers queries in LogQL |
| `grafana` | Log search (Explore) and dashboards; Loki is connected on start |

## What goes wrong on purpose

The provider mixes problems into normal traffic, the way they show up in production:

| Scenario | How often | What happens |
|---|---|---|
| `normal` | 78% | bet, sometimes a win |
| `retry` | 5% | the same bet sent twice: the wallet must not charge twice |
| `no_funds` | 4% | a bet bigger than the balance: error 1 |
| `slow` | 4% | the wallet answers after 2 s |
| `timeout` | 3% | the wallet answers after 6 s, the provider gives up after 5 s and refunds the bet |
| `wallet_500` | 2% | the wallet fails with HTTP 500, the provider retries the bet |
| `bad_signature` | 2% | the provider signs with an old secret: HTTP 401 |
| `win_no_bet` | 2% | a win for a round the wallet never saw: error 5 |

Both sides log every call, so one `transactionId` can be followed on both sides: what the provider sent and
saw, and what the wallet actually did.

## Run it

Needs Docker (Docker Desktop on a Mac).

```bash
docker compose up -d --build
```

Open Grafana at http://localhost:3000: the **Wallet overview** dashboard opens first. For your own searches
go to **Explore** → data source **Loki** and try the queries below. Stop everything with `docker compose down`.

Grafana has no login in this setup, so all ports are open only on your own computer (`127.0.0.1`), not on the
network.

If port 8080 is already busy, start with another one: `WALLET_PORT=8081 docker compose up -d --build`.

## The dashboard

[`grafana/dashboards/wallet-overview.json`](grafana/dashboards/wallet-overview.json) is loaded on start, so it
is the same on every machine. Every panel is a LogQL query over the logs, there are no separate metrics.

| Panel | What it answers |
|---|---|
| Wallet requests, Errors, Provider timeouts, Slowest answer | Is anything wrong right now? |
| Wallet requests by result | When did errors start, and how many compared to normal traffic? |
| Business errors and rejected requests | Why the wallet said no: no funds, unknown round, bad signature |
| Wallet answer time by endpoint | Which endpoint is slow: 2 s = slow answer, 6 s = the provider already gave up |
| Provider view: calls by outcome | The same traffic as the game provider saw it |
| Latest errors on both sides | The lines behind the numbers: copy a `transactionId` and follow it in Explore |

A panel can be changed in the browser to try something out; the file in the repo stays the source.
To keep a change, export the dashboard as JSON (**Share → Export**) and replace the file.

## First queries (LogQL)

| Question | Query |
|---|---|
| Everything the wallet logged | `{service="wallet"}` |
| Only errors of the wallet | `{service="wallet", level="error"}` |
| Calls where the provider gave up waiting | `{service="provider"} \| json \| outcome="timeout"` |
| One transaction on both sides | `{service=~"wallet\|provider"} \|= "round-...-bet"` |
| Slow wallet answers (over 1 s) | `{service="wallet"} \| json \| durationMs > 1000` |
| Errors per minute, by service | `sum by (service) (count_over_time({level="error"}[1m]))` |

`level` and `service` are **labels**: Loki finds them fast. Everything else (`playerId`, `roundId`,
`durationMs`, ...) stays inside the JSON line and is read with `| json` at query time. Labels with many
different values, like `playerId`, would make Loki slow.

## Incidents

Real cases from this setup, taken apart the way support does it: symptom → query → cause → action.

| # | Incident | What it teaches |
|---|---|---|
| 01 | [The provider timed out, but the bet was taken](incidents/01-bet-taken-after-provider-timeout.md) | follow one `transactionId` on both sides; why a timeout needs a refund or a retry |
| 02 | [The wallet answered HTTP 500, the provider retried the bet](incidents/02-wallet-500-and-retry.md) | prove a retry charged once; log order is not always event order |
| 03 | [The secret was changed on one side, every request failed](incidents/03-secret-rotated-on-one-side.md) | find when an outage started and why; a restart can leave a bet unfinished |
| 04 | [A win for a round the wallet never saw](incidents/04-win-without-bet.md) | business errors are not red but still hurt players; what to ask the provider |

The same searches for AWS: [CloudWatch Logs Insights queries](cloudwatch/README.md).

## Break it yourself

The provider breaks a few rounds on its own. For a real outage, restart it with another signing secret, the
way it happens when one side rotates the secret and the other does not:

```bash
PROVIDER_SECRET=rotated-secret docker compose up -d provider   # every request now fails with 401
docker compose up -d provider                                    # back to the right secret
```

Watch "Wallet requests by result" turn orange, then follow [incident 03](incidents/03-secret-rotated-on-one-side.md).

## CI

On every push and pull request [GitHub Actions](.github/workflows/stack.yml) checks the dashboard JSON, starts
the whole stack and runs [`scripts/check-stack.sh`](scripts/check-stack.sh): the wallet answers, logs of both
services reach Loki as JSON, and Grafana has the dashboard. The same script works locally after
`docker compose up -d`.

## Roadmap

- [x] Wallet, provider, Alloy, Loki and Grafana in Docker Compose
- [x] Grafana dashboard: requests, errors, timeouts, slow answers
- [x] Incident write-ups: symptom → query → cause → action (4)
- [x] The same queries in AWS CloudWatch Logs Insights
- [x] CI: start the stack and check the logs arrive in Loki
- [ ] Alerts in Grafana: timeouts, share of 401s, errors per minute
- [ ] Network incidents: the wallet's host name doesn't resolve (DNS); connection refused vs connection timeout (TCP)

## Note

All players, secrets and traffic are test data. This is a learning project and is not based on any
company's real systems.
