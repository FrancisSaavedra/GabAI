# GabAI — High Availability Runbook (PostgreSQL 18, Windows)

**Rubric Criterion 7 — 15 points**

> ## ⚠️ STATUS: NOT IMPLEMENTED
> The current deployment is a **single PostgreSQL instance**. Verified live state:
> `pg_is_in_recovery() = false` and `SELECT count(*) FROM pg_stat_replication = 0`.
> This document is the implementation plan and the evidence checklist. **Do not claim
> HA is complete until the drills in Sections 4–7 are actually executed and captured.**

---

## 0. Safety first (read before touching anything)

- Take a verified backup of the primary before any change (`pg_basebackup` or a full
  filesystem copy of the data directory).
- Use a maintenance window: promotion causes a brief application outage.
- Replication copies the **whole cluster** — `gabai`, `gabai_app`, and `public` all come
  along. Never drop `public` as a shortcut.
- For a classroom demo, two instances on one machine (different ports + different data
  directories) are acceptable. Say out loud that this is a **local simulation**, not a
  real disaster-recovery site.

---

## 1. Configure the primary

On the primary (`localhost:5432`, data dir e.g. `C:\pgdata-primary`):

`postgresql.conf`:
```conf
wal_level = replica
max_wal_senders = 10
max_replication_slots = 10
wal_keep_size = 512MB
listen_addresses = '*'
```

`pg_hba.conf` (append):
```conf
# TYPE  DATABASE  USER        ADDRESS           METHOD
host    replication replicator  127.0.0.1/32      scram-sha-256
host    replication replicator  <standby-ip>/32   scram-sha-256
```

Create the replication login (run as postgres):
```sql
CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD 'CHANGE_ME';
SELECT pg_reload_conf();
```

---

## 2. Take a base backup onto the standby

Stop the standby instance and make sure its data directory is **empty**, then on the
standby machine run:

```powershell
pg_basebackup -h <primary-host> -p 5432 -U replicator `
  -D "C:\pgdata-standby" -Fp -Xs -P -R
```

- `-Fp` = plain file format, `-Xs` = stream WAL during the backup, `-R` = **write
  `standby.signal` and `primary_conninfo` automatically** into `postgresql.auto.conf`.
- Give the standby a different port, e.g. `port = 5433` in its `postgresql.conf`
  (or start it with `pg_ctl -D "C:\pgdata-standby" -o "-p 5433" ...`).

---

## 3. Start the standby and verify synchronization

```powershell
pg_ctl -D "C:\pgdata-standby" -o "-p 5433" -l C:\pgdata-standby\standby.log start
```

On the **standby** (port 5433):
```sql
SELECT pg_is_in_recovery();        -- must be true
SELECT status, receive_start_tli, received_tli
FROM pg_stat_wal_receiver;         -- status should be 'streaming'
SELECT pg_last_wal_replay_lsn();
```

On the **primary** (port 5432):
```sql
SELECT client_addr, state, sync_state, sent_lsn, write_lsn, flush_lsn, replay_lsn
FROM pg_stat_replication;          -- state should be 'streaming'

SELECT pg_wal_lsn_diff(sent_lsn, replay_lsn) AS replay_lag_bytes
FROM pg_stat_replication;          -- should be near zero
```

Also compare row counts on both nodes:
```sql
SELECT count(*) FROM gabai.audit_log;
SELECT count(*) FROM gabai.sessions;
```

📸 **Capture these screenshots now** — they are the "data synchronization / replication
monitoring" evidence for the rubric.

---

## 4. Application reconnection preparation

The app reads its connection string from `DATABASE_URL` in `.env` (see
`app/db.py`). Keep the standby's address ready:

```env
DATABASE_URL=postgresql+psycopg://postgres:<password>@<new-primary-host>:5432/GabAI
```

Change this **one line** and restart the app to point it at a different node:
```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

---

## 5. Simulate primary failure

```powershell
pg_ctl -D "C:\pgdata-primary" -m fast stop
```

- Confirm the app can no longer reach the primary (brief, expected outage).
- On the standby, watch `SELECT pg_last_wal_replay_lsn();` until it stops advancing —
  that means all available WAL has been replayed.

📸 Capture the stopped-primary state and the standby's last replay LSN.

---

## 6. Promote the standby to primary

```powershell
pg_ctl -D "C:\pgdata-standby" -o "-p 5432" promote
```
Alternative, from inside the standby session:
```sql
SELECT pg_promote();
```

Verify promotion:
```sql
SELECT pg_is_in_recovery();        -- now false: this node is the new primary
SELECT count(*) FROM gabai.audit_log;
SELECT count(*) FROM gabai.sessions;
```

📸 Capture `pg_is_in_recovery() = false` **after** promotion and the matching row counts.

---

## 7. Reconnect the application and prove it works

- Point `DATABASE_URL` to the promoted node (Section 4) and restart the app.
- In the browser verify:
  - Resident kiosk `/` still creates a request.
  - Staff login `/login` → `/staff` works.
  - Admin `/admin` → **Reports & Cleanup** shows the **Monthly Activity** table coming
    from `gabai.fn_monthly_activity()`.
- Perform one small write (e.g. submit feedback) and confirm the new primary accepted it.

📸 Capture the admin reports screen with real data — this is the "restoration of
application connectivity" evidence.

---

## 8. Failback / restoration (choose one)

### Option A — rebuild the old primary as a standby (simplest, safest)
1. Stop the old primary; **empty its data directory** (backup first!).
2. From the new primary, run `pg_basebackup ... -R` targeting the old primary's dir.
3. Start it on port 5432 as a standby; verify `pg_is_in_recovery() = true` and
   `pg_stat_replication` on the new primary shows it streaming.

### Option B — `pg_rewind` (faster, keeps data)
Requires `wal_log_hints = on` or data checksums on both nodes.
```powershell
pg_rewind --target-pgdata="C:\pgdata-primary" `
  --source-server="host=<new-primary> port=5432 user=replicator dbname=postgres"
```
Then create `standby.signal` in the target data dir, set `primary_conninfo` in
`postgresql.auto.conf`, and start it as a standby.

Explain to the instructor: **failover** = promote standby so service continues;
**failback** = return the original primary to standby role so the topology is restored.

---

## 9. Evidence checklist for the instructor

- [ ] `pg_stat_replication` with `state = streaming` on the primary
- [ ] `pg_is_in_recovery() = true` on standby before promotion
- [ ] Matching `gabai.audit_log` / `gabai.sessions` row counts on both nodes
- [ ] Primary stopped (failure simulation)
- [ ] `pg_is_in_recovery() = false` on the promoted standby
- [ ] App reconnected — admin reports showing the DB-function table
- [ ] Written explanation of the recovery / failover / failback mechanism

---

## 10. Honest presentation line

> "High availability is **not yet implemented** — this is the runbook I prepared. The
> live cluster currently has one primary and zero standby clients. The rubric requires
> streaming replication, a simulated failure, standby promotion, and app reconnection;
> I have documented each step and will execute the drill once a second instance is
> available."
