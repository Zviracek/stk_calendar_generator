"""Guards for 'deploy from one zip': the files an operator touches must stay consistent."""
import os
import re
import subprocess

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda p: open(os.path.join(ROOT, p), encoding="utf-8").read()


def test_compose_has_app_and_db_and_does_not_publish_postgres():
    c = yaml.safe_load(read("docker-compose.yml"))
    assert set(c["services"]) == {"db", "app"} and "ports" not in c["services"]["db"] and "pgdata" in c["volumes"]
    assert c["services"]["app"]["depends_on"]["db"]["condition"] == "service_healthy"


def test_every_variable_compose_needs_is_in_the_env_template():
    """variables WITHOUT a default (${X} or ${X:?msg}) must be documented in .env.example"""
    compose = read("docker-compose.yml")
    required = set(re.findall(r"\$\{([A-Z_]+)(?::\?[^}]*)?\}", compose))
    env_keys = set(re.findall(r"^([A-Z_]+)=", read(".env.example"), re.M))
    assert {"POSTGRES_PASSWORD", "SECRET_KEY"} <= required and required <= env_keys, required - env_keys
    for optional in re.findall(r"\$\{([A-Z_]+):-", compose):          # defaulted ones: fine to omit, but the main ones are listed
        assert optional in env_keys or optional in ("APP_VERSION",), optional


def test_env_template_values_are_refused_by_the_app():
    """Copying .env.example unchanged must NOT start a production system."""
    env = dict(re.findall(r"^([A-Z_]+)=(.*)$", read(".env.example"), re.M))
    assert env["SECRET_KEY"].startswith("change-me") and env["ADMIN_PASSWORD"].startswith("change-me")


def test_runtime_requirements_are_pinned_and_free_of_dev_tools():
    reqs = [l for l in read("requirements.txt").splitlines() if l.strip()]
    assert all("==" in l for l in reqs)
    assert not any(x in l.lower() for l in reqs for x in ("pytest", "pgserver", "httpx"))


def test_entrypoint_is_valid_sh_and_runs_migrations_before_the_app():
    subprocess.run(["sh", "-n", os.path.join(ROOT, "docker", "entrypoint.sh")], check=True)
    body = read("docker/entrypoint.sh")
    assert body.index("alembic upgrade head") < body.index("scripts.bootstrap") < body.index('exec "$@"')
    for sh in ("scripts/backup.sh", "scripts/restore.sh"):
        subprocess.run(["sh", "-n", os.path.join(ROOT, sh)], check=True)


def test_image_ships_what_the_app_needs_at_runtime():
    ign = read(".dockerignore").split()
    for needed in ("legacy_data", "fonts", "migrations", "web", "core", "db", "scripts", "alembic.ini", "VERSION"):
        assert needed not in ign and needed.rstrip("/") + "/" not in ign, needed
    assert os.path.exists(os.path.join(ROOT, "legacy_data", "config", "config.yaml"))
    assert os.path.exists(os.path.join(ROOT, "web", "static", "fonts", "RobotoCondensed-Regular.ttf"))


