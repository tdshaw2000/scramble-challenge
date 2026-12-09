"""The standalone Caddy stack (edge/) that fronts scramble-challenge and any other app
sharing its "scramble-challenge-edge" Docker network. Its own Compose project, so that
redeploying scramble-challenge's own stack never restarts it, and vice versa. Deployment
files can't be unit tested for real -- CI's smoke test is the proof; these tests pin down
what the files must do."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1] / "edge"
EDGE_NETWORK = "scramble-challenge-edge"


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "compose.yaml").read_text())


def text(path):
    return (ROOT / path).read_text()


def test_caddy_serves_http_and_https_and_keeps_its_certificates(compose):
    caddy = compose["services"]["caddy"]

    assert caddy["image"].startswith("caddy:2")
    assert {"80:80", "443:443"} <= set(caddy["ports"])
    assert "./Caddyfile:/etc/caddy/Caddyfile:ro" in caddy["volumes"]
    assert "caddy_data:/data" in caddy["volumes"]
    assert "caddy_data" in compose["volumes"]


def test_caddy_is_its_own_compose_project(compose):
    # So that neither scramble-challenge's nor wca-records-analyser's own deploy ever
    # restarts this stack as a side effect of restarting theirs.
    assert compose["name"] == "caddy"


def test_caddy_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["SCRCH_SITE_ADDRESS"] == "${SCRCH_SITE_ADDRESS:-:80}"


def test_caddy_proxies_the_site_address_to_scramble_challenges_web():
    caddyfile = text("Caddyfile")

    assert "{$SCRCH_SITE_ADDRESS}" in caddyfile
    assert "reverse_proxy scramble-web:5000" in caddyfile


def test_wca_records_analyser_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    # Same trick as SCRCH_SITE_ADDRESS: a bare port, not a real domain, so CI and local
    # `docker compose up` never trigger a live Let's Encrypt ACME challenge for a
    # production hostname the runner doesn't own.
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["WCA_SITE_ADDRESS"] == "${WCA_SITE_ADDRESS:-:8080}"


def test_caddy_proxies_wca_site_address_to_the_other_app():
    caddyfile = text("Caddyfile")

    assert "{$WCA_SITE_ADDRESS}" in caddyfile
    assert "reverse_proxy wca-records-analyser:8000" in caddyfile


def test_timer_app_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    # Same trick as the other two apps: a bare port, never a real domain, so CI and local
    # runs don't try a live Let's Encrypt challenge for a hostname they don't own.
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["TIMER_SITE_ADDRESS"] == "${TIMER_SITE_ADDRESS:-:8081}"


def test_caddy_proxies_the_timer_site_address_to_timer_app_pr_tracker():
    caddyfile = text("Caddyfile")

    assert "{$TIMER_SITE_ADDRESS}" in caddyfile
    assert "reverse_proxy timer-app-pr-tracker:8000" in caddyfile


def test_the_edge_readme_tells_the_server_to_set_the_timer_site_address():
    readme = text("README.md")

    assert "TIMER_SITE_ADDRESS=timer-pr-tracker.duckdns.org" in readme


def test_puzzle_trainer_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    # Same trick as the other apps: a bare port, never a real domain, so CI and local
    # runs don't try a live Let's Encrypt challenge for a hostname they don't own.
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["PUZZLE_SITE_ADDRESS"] == "${PUZZLE_SITE_ADDRESS:-:8082}"


def test_caddy_proxies_the_puzzle_site_address_to_puzzle_trainer():
    caddyfile = text("Caddyfile")

    assert "{$PUZZLE_SITE_ADDRESS}" in caddyfile
    assert "reverse_proxy puzzle-trainer:8000" in caddyfile


def test_the_edge_readme_tells_the_server_to_set_the_puzzle_site_address():
    readme = text("README.md")

    assert "PUZZLE_SITE_ADDRESS=puzzle-trainer.duckdns.org" in readme


def test_tds_hub_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    # Same trick as the other apps: a bare port, never a real domain, so CI and local
    # runs don't try a live Let's Encrypt challenge for a hostname they don't own.
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["HUB_SITE_ADDRESS"] == "${HUB_SITE_ADDRESS:-:8083}"


def test_caddy_proxies_the_hub_site_address_to_tds_hub():
    caddyfile = text("Caddyfile")

    assert "{$HUB_SITE_ADDRESS}" in caddyfile
    assert "reverse_proxy tds-hub:8000" in caddyfile


def test_the_edge_readme_tells_the_server_to_set_the_hub_site_address():
    readme = text("README.md")

    assert "HUB_SITE_ADDRESS=tds-hub.duckdns.org" in readme


def test_caddy_joins_the_shared_external_network_so_it_can_reach_either_app(compose):
    caddy = compose["services"]["caddy"]

    assert caddy["networks"] == ["edge"]
    edge = compose["networks"]["edge"]
    assert edge["external"] is True
    assert edge["name"] == EDGE_NETWORK


def test_server_setup_script_is_valid_and_executable():
    script = ROOT / "server-setup.sh"

    assert os.access(script, os.X_OK)
    subprocess.run(["bash", "-n", str(script)], check=True)


def test_server_setup_opens_web_ports_before_docker_touches_the_firewall():
    script = text("server-setup.sh")

    opens_ports = script.index("--dports 80,443")
    saves_rules = script.index("netfilter-persistent save")
    assert opens_ports < saves_rules


def test_server_setup_refuses_to_run_anywhere_but_an_arm_server():
    script = text("server-setup.sh")

    checks_arch = script.index('"$(uname -m)" != "aarch64"')
    first_change = script.index("sudo ")
    assert checks_arch < first_change


def test_server_setup_creates_the_shared_edge_network_once():
    script = text("server-setup.sh")

    assert f"docker network create {EDGE_NETWORK}" in script
    # Idempotent: re-running server-setup.sh (or a second server) must not fail because
    # the network already exists.
    creates = script.index(f"docker network create {EDGE_NETWORK}")
    guard = script.rfind("docker network inspect", 0, creates)
    assert guard != -1, "network create isn't guarded by an existence check"


def test_server_setup_installs_this_stacks_files_under_its_own_apps_dir():
    # Mirrors scramble-challenge's own ~/apps/<name>/ convention (server-layout-cleanup).
    script = text("server-setup.sh")

    assert "$HOME/apps/caddy" in script
    assert "compose.yaml" in script
    assert "Caddyfile" in script


# --- commute-helper (tdshaw2000/commute-helper, deploy/caddy/commute-helper.caddy) -----------

FAIL2BAN = ROOT / "fail2ban"


def _commute_block():
    caddyfile = text("Caddyfile")
    start = caddyfile.index("{$COMMUTE_SITE_ADDRESS} {")
    depth, i = 0, caddyfile.index("{", start + len("{$COMMUTE_SITE_ADDRESS}"))
    for j in range(i, len(caddyfile)):
        depth += {"{": 1, "}": -1}.get(caddyfile[j], 0)
        if depth == 0:
            return caddyfile[start : j + 1]
    raise AssertionError("unbalanced commute site block")


def test_commute_site_defaults_to_plain_http_so_ci_needs_no_domain(compose):
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["COMMUTE_SITE_ADDRESS"] == "${COMMUTE_SITE_ADDRESS:-:8084}"


def test_commute_basic_auth_has_harmless_defaults_so_the_stack_starts_in_ci(compose):
    caddy_env = compose["services"]["caddy"]["environment"]
    assert caddy_env["COMMUTE_BASIC_AUTH_USER"].startswith("${COMMUTE_BASIC_AUTH_USER:-")
    hash_default = caddy_env["COMMUTE_BASIC_AUTH_HASH"]
    assert hash_default.startswith("${COMMUTE_BASIC_AUTH_HASH:-$$2a$$")  # $$: compose escape


def test_commute_site_is_password_protected_except_healthz():
    block = _commute_block()
    assert "basic_auth" in block
    assert "{$COMMUTE_BASIC_AUTH_USER} {$COMMUTE_BASIC_AUTH_HASH}" in block
    health = block.index("handle @health")
    auth = block.index("basic_auth")
    assert "@health path /healthz" in block
    assert health < auth
    assert block.count("reverse_proxy commute-helper:8000") == 2


def test_commute_site_writes_a_json_access_log_for_fail2ban(compose):
    block = _commute_block()
    assert "output file /var/log/caddy/access.log" in block
    assert "format json" in block
    assert "/var/log/caddy:/var/log/caddy" in compose["services"]["caddy"]["volumes"]


def test_only_the_commute_site_logs_so_other_apps_are_unaffected():
    caddyfile = text("Caddyfile")
    assert caddyfile.count("/var/log/caddy/access.log") == 1


def test_the_edge_readme_tells_the_server_to_set_the_commute_settings():
    readme = text("README.md")
    assert "COMMUTE_SITE_ADDRESS=commute.tds-hub.duckdns.org" in readme
    assert "COMMUTE_BASIC_AUTH_USER=" in readme
    assert "COMMUTE_BASIC_AUTH_HASH='" in readme  # single quotes: the hash contains $
    assert "fail2ban" in readme


def test_caddy_auth_jail_bans_on_the_docker_user_chain():
    jail = (FAIL2BAN / "jail.d" / "caddy-auth.local").read_text()
    settings = dict(
        (key.strip(), value.strip())
        for key, _, value in (line.partition("=") for line in jail.splitlines())
        if _ and not key.strip().startswith(("#", ";"))
    )
    assert "[caddy-auth]" in jail
    assert settings["enabled"] == "true"
    assert settings["filter"] == "caddy-auth"
    assert settings["logpath"] == "/var/log/caddy/access.log"
    assert settings["maxretry"] == "5"
    assert settings["findtime"] == "10m"
    assert settings["bantime"] == "1h"
    # Traffic to Docker's published ports never passes INPUT, so a ban there does nothing.
    assert settings["chain"] == "DOCKER-USER"


LOG_401_WITH_CREDENTIALS = (
    '{"level":"info","ts":1796811101.3999228,"logger":"http.log.access.log0","msg":"handled '
    'request","request":{"remote_ip":"203.0.113.7","remote_port":"44110","client_ip":"203.0.113.7",'
    '"proto":"HTTP/1.1","method":"GET","host":"commute.tds-hub.duckdns.org","uri":"/","headers":'
    '{"Authorization":["REDACTED"],"User-Agent":["curl/8.5.0"],"Accept":["*/*"]}},"bytes_read":0,'
    '"user_id":"","duration":1.166164221,"size":0,"status":401,"resp_headers":{"Server":["Caddy"],'
    '"Www-Authenticate":["Basic realm=\\"restricted\\""]}}'
)
LOG_401_WITHOUT_CREDENTIALS = (
    '{"level":"info","ts":1796811100.2263765,"logger":"http.log.access.log0","msg":"handled '
    'request","request":{"remote_ip":"203.0.113.8","remote_port":"44102","client_ip":"203.0.113.8",'
    '"proto":"HTTP/1.1","method":"GET","host":"commute.tds-hub.duckdns.org","uri":"/","headers":'
    '{"User-Agent":["curl/8.5.0"],"Accept":["*/*"]}},"bytes_read":0,"user_id":"","duration":'
    '0.0005,"size":0,"status":401,"resp_headers":{"Server":["Caddy"]}}'
)
LOG_200 = (
    '{"level":"info","ts":1796811102.5499275,"logger":"http.log.access.log0","msg":"handled '
    'request","request":{"remote_ip":"203.0.113.9","remote_port":"44122","client_ip":"203.0.113.9",'
    '"proto":"HTTP/1.1","method":"GET","host":"commute.tds-hub.duckdns.org","uri":"/","headers":'
    '{"Authorization":["REDACTED"],"Accept":["*/*"]}},"bytes_read":0,"user_id":"me","duration":'
    '1.14,"size":1200,"status":200,"resp_headers":{"Server":["Caddy"]}}'
)
LOG_FORGED = (
    '{"level":"info","ts":1796811103.1,"logger":"http.log.access.log0","msg":"handled '
    'request","request":{"remote_ip":"203.0.113.10","remote_port":"1","client_ip":"203.0.113.10",'
    '"proto":"HTTP/1.1","method":"GET","host":"commute.tds-hub.duckdns.org","uri":"/healthz",'
    '"headers":{"X-Evil":["\\"Authorization\\":[\\"REDACTED\\"] \\"status\\":401,"]}},'
    '"bytes_read":0,"user_id":"","duration":0.001,"size":50,"status":200,"resp_headers":{}}'
)


def _fail2ban_regex(tmp_path, line):
    log = tmp_path / "access.log"
    log.write_text(line + "\n")
    filter_path = FAIL2BAN / "filter.d" / "caddy-auth.conf"
    result = subprocess.run(
        ["fail2ban-regex", "--print-all-matched", str(log), str(filter_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


# CI installs fail2ban, so there these tests always run; locally they skip without it.
fail2ban_regex = pytest.mark.skipif(
    not os.environ.get("CI")
    and subprocess.run(["which", "fail2ban-regex"], capture_output=True).returncode != 0,
    reason="fail2ban-regex not installed (CI installs it)",
)


@fail2ban_regex
def test_filter_matches_a_failed_login_and_captures_the_ip(tmp_path):
    out = _fail2ban_regex(tmp_path, LOG_401_WITH_CREDENTIALS)
    assert "1 matched" in out
    assert "203.0.113.7" in out


@fail2ban_regex
@pytest.mark.parametrize("line", [LOG_401_WITHOUT_CREDENTIALS, LOG_200, LOG_FORGED])
def test_filter_ignores_everything_else(tmp_path, line):
    # A browser's first request always gets a 401 without credentials: not a failed login.
    assert "0 matched" in _fail2ban_regex(tmp_path, line)
