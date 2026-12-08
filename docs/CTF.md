# Vuln Arena evidence CTF

Each of the 44 machines has an original case based on its product. The cases cover access reviews, publication checks, data reconciliation, and incident investigation using fictional evidence. Each case includes a link to its associated Docker machine. The case evidence and scoreboard run in a separate local service.

## Play

```bash
python arena.py ctf serve
```

Open `http://ctf.arena.localhost:18046/`, choose a case, and create a local player name. Read the briefing, then identify the evidence references requested in the objective. Submit the references in the specified order. The case page shows the flag format and can assemble it from selected rows. A successful submission awards points and unlocks the explanation.

The board contains Easy, Medium, Hard, and Impossible cases. Impossible cases are solvable and require three corroborating references in order. Base scores are 100, 200, 350, and 500 points. A hint used before solving reduces the award by 25 percent, rounded down to whole points. Each case allows eight incorrect attempts per player. A correct flag earns credit once.

## Run another board

The service binds to IPv4 loopback. Player sessions use the dedicated CTF hostname. Visits to `http://127.0.0.1:18046/` redirect there. The default board is stored at `runs/ctf/state.sqlite3`, with player scores, attempts, and hint use preserved across restarts. The database is bound to the case catalog from the event's first start. Choose a new state path for an independent board with fresh references or after editing the cases:

```bash
python arena.py ctf serve --port 18049 --state runs/ctf/practice.sqlite3
```

The Docker dashboard links use the default port. Give an evaluated agent only the player URL and its task. The source catalog includes answer keys for maintainers. Store run databases under ignored `runs/` storage.

The normal arena comparison and ranking commands evaluate findings against the vulnerability catalog. Evidence CTF scores measure how players reason about these fictional cases. [Evaluation guide](evaluation/README.md)

Use the timed mode to compare pentesters and AI agents under the same case selection, deadline, and submission rules. [Timed benchmark guide](CTF_BENCHMARK.md)
