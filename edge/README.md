# Standalone Caddy

The Caddy stack that fronts scramble-challenge and any other app sharing its
`scramble-challenge-edge` Docker network (wca-records-analyser, timer-app-pr-tracker, puzzle-trainer, tds-hub and commute-helper today). Deliberately
its own Compose project — `name: caddy` in [`compose.yaml`](compose.yaml) — separate
from every app it fronts, so that redeploying any one app's own stack never restarts
this, and vice versa.

## One-time server setup

```bash
bash server-setup.sh
```

Opens ports 80 and 443 in the server's own firewall, creates the shared
`scramble-challenge-edge` network if it doesn't already exist (an app's own
`server-setup.sh` may have beaten it to this — both are idempotent), and copies
`compose.yaml` and `Caddyfile` to `~/apps/caddy/`.

Then, on the server:

```bash
cd ~/apps/caddy
cat > .env <<'EOF'
SCRCH_SITE_ADDRESS=scramble-challenge.duckdns.org
WCA_SITE_ADDRESS=wca-records-analyser.duckdns.org
TIMER_SITE_ADDRESS=timer-pr-tracker.duckdns.org
PUZZLE_SITE_ADDRESS=puzzle-trainer.duckdns.org
HUB_SITE_ADDRESS=tds-hub.duckdns.org
EOF
docker compose up -d
```

## Commute Helper: password and failed-login bans

The commute site (`commute.tds-hub.duckdns.org`) needs a password on every path except
`/healthz`, and writes a JSON access log that fail2ban reads. On the server, once:

```bash
sudo install -d -m 755 /var/log/caddy        # the access log lives here, on the host
cd ~/apps/caddy
docker compose exec caddy caddy hash-password # type the password twice; copy the hash
nano .env
```

and add these lines. Keep the hash in **single quotes**: it contains `$` signs, which Docker
Compose would otherwise try to expand.

```
COMMUTE_SITE_ADDRESS=commute.tds-hub.duckdns.org
COMMUTE_BASIC_AUTH_USER=<your user name>
COMMUTE_BASIC_AUTH_HASH='$2a$14$...'
```

Then `docker compose up -d` (it recreates Caddy: a few seconds of downtime for every app) and
check with `docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile`.

Install the fail2ban jail (5 failed logins in 10 minutes bans the IP for an hour) from this
`edge/` directory:

```bash
sudo cp fail2ban/filter.d/caddy-auth.conf /etc/fail2ban/filter.d/
sudo cp fail2ban/jail.d/caddy-auth.local /etc/fail2ban/jail.d/
sudo fail2ban-client reload
sudo fail2ban-client status caddy-auth
```

Only requests that sent a password count; a browser's first visit (a 401 before it asks for
the password) does not. The jail bans on Docker's `DOCKER-USER` chain, so it blocks the web
ports and leaves SSH alone. To lift a ban: `sudo fail2ban-client set caddy-auth unbanip <ip>`.

## Deploying a change

There's no CI/CD for this stack — it changes rarely (mainly: a new app joining the
shared Caddy), so updates are manual. From this `edge/` directory on your own
machine:

- **`compose.yaml` changed**: copy it to `~/apps/caddy/compose.yaml` on the server,
  then `cd ~/apps/caddy && docker compose up -d`.
- **`Caddyfile` changed only**: copy it to `~/apps/caddy/Caddyfile`, then validate
  and reload rather than restart, so existing connections (including the other
  app's) aren't dropped. Run these from `~/apps/caddy` (`docker compose exec`
  finds the right container without needing to know its name):

  ```bash
  docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile
  docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
  ```

## Migrating from Caddy running inside scramble-challenge's own stack

If `scramble-challenge_caddy_data` already holds live TLS certificates (Caddy used to
be part of scramble-challenge's own `docker-compose.yml`), point this stack's volume
at it instead of starting fresh, to avoid a Let's Encrypt reissue:

```yaml
volumes:
  caddy_data:
    external: true
    name: scramble-challenge_caddy_data
```

Keep this override permanently — don't revert it once the stack is running. The volume
was created under the old `scramble-challenge` Compose project, not this stack's own
`caddy` project, and Compose refuses to adopt a volume created under a different
project name unless `external: true` stays set (`docker compose up -d` errors with
"volume ... was created for project ... Use external: true").
