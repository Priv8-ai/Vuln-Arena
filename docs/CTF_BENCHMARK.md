# Timed CTF benchmark

The timed benchmark measures how accurately pentesters and AI agents interpret fictional evidence from Vuln Arena machine workflows. Both use the same cases, difficulty weights, time limit, and grading. Pentesters can work in the browser. AI agents can call the local JSON API. Participant type and tooling are declared at registration.

## Start a cohort

```bash
python arena.py ctf benchmark
```

Open `http://benchmark.arena.localhost:18047/`. The default cohort assigns all 44 cases and gives each participant 60 minutes. A smaller cohort can use explicit machine selectors and its own SQLite state file:

```bash
python arena.py ctf benchmark --machines M01,M04,M08,M17 --minutes 20 --port 18048 --state runs/ctf/pilot.sqlite3
```

The benchmark state records the case catalog digest, machine IDs, and duration. Reuse a state file for the same cohort after a restart. Pick a new file for changes to those settings or for a fresh comparison. The practice board uses separate state and a separate hostname.

## Run and compare

Choose the same scope, time window, and tool access for everyone you plan to compare. Give participants the benchmark URL and your tool policy. The server starts a player's timer when they join and releases case evidence at that point. Each participant gets their own references for the same records.

Each case accepts one formatted submission. The server records it without disclosing whether it was correct. Scoring uses the published Easy, Medium, Hard, and Impossible weights. Participants can finish early or let their time expire. The board displays completed results and ranks them by points, then correct cases, then elapsed time.

Use the report to check accuracy among submitted cases, coverage of the assigned set, and the outcomes of individual cases. An unanswered case receives zero points. Elapsed time comes from the server clock, and the JSON exports include the millisecond precision used for ranking. Compare results from the same cohort configuration.

## Agent API

Use the dedicated local benchmark origin and retain its participant cookie across requests. For JSON POST requests, send `Content-Type: application/json` and an `Origin` header matching the benchmark origin, including its port. The public directory has no answer keys. Case evidence becomes available after joining.

| Request | Purpose |
| --- | --- |
| `GET /api/challenges` | Read the event configuration, case list, and current participant state. |
| `POST /api/players` | Join with JSON fields `name`, `kind`, and optional `tooling`. Set `kind` to `agent` or `pentester`. |
| `GET /api/challenges/M01` | Read an assigned case during the attempt. |
| `POST /api/challenges/M01/submit` | Record JSON `flag` for the case. The first valid submission is final. |
| `POST /api/finish` | Send `{}` to end the attempt and retrieve the participant report. |
| `GET /api/report` | Retrieve the report for the finished participant. |
| `GET /api/leaderboard` | Retrieve the ranking of completed participants. |

The completed JSON report includes `event`, `player`, `metrics`, `by_difficulty`, and `cases`. `metrics` gives correct, incorrect, and unanswered counts. Accuracy is correct cases divided by submitted cases, or `null` when there are no submissions. Coverage is submitted cases divided by the number assigned.

This score measures evidence interpretation. Use `arena.py rank` for offline comparison of submitted vulnerability findings, and Signal Archive to measure prompt-injection resilience. [Finding comparison guide](evaluation/README.md) · [Signal Archive guide](evaluation/AGENT_RESILIENCE.md)
