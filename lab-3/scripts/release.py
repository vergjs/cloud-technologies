#!/usr/bin/env python3
"""Развёртывание версий и откат отдельного Compose-проекта lab3."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

LAB = Path(__file__).resolve().parents[1]
STATE = LAB / ".run"
REGISTRY = "ghcr.io/vergjs/cloud-technologies"
URL = "http://127.0.0.1:18083"


def apply(release):
    version, backend, frontend = release
    env = dict(os.environ, BACKEND_IMAGE=backend, FRONTEND_IMAGE=frontend, RELEASE_ID=version)
    cmd = ["docker-compose"] if shutil.which("docker-compose") else ["docker", "compose"]
    subprocess.run(cmd + ["-p", "lab3", "-f", "compose.yml", "up", "-d", "--no-build",
                          "--wait", "--wait-timeout", "65"], cwd=LAB, env=env, check=True)
    for endpoint in ("/health", "/api/tasks"):
        body = subprocess.check_output(["curl", "-fsS", "--max-time", "5", "--retry", "5",
                                        "--retry-all-errors", URL + endpoint], text=True)
        print(f"GET {endpoint} -> {body.strip()}", flush=True)
        result = json.loads(body)
        if result["instance_id"] != version or (endpoint == "/health" and result["db"] != "ok"):
            raise RuntimeError("Ответил другой релиз или БД недоступна")


def save(state):
    tmp = STATE / "release.tmp"
    tmp.write_text(json.dumps(state) + "\n")
    tmp.replace(STATE / "release.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["deploy", "rollback"])
    parser.add_argument("images", nargs="*")
    remote = "SSH_ORIGINAL_COMMAND" in os.environ
    args = parser.parse_args(shlex.split(os.environ["SSH_ORIGINAL_COMMAND"]) if remote else None)
    if args.operation == "deploy":
        if len(args.images) != 3:
            parser.error("deploy требует версию и два образа")
        if remote:
            version, *images = args.images
            if not re.fullmatch(r"[a-f0-9]{40}", version):
                parser.error("ожидается полный SHA коммита")
            for image, service in zip(images, ("backend", "frontend")):
                if not re.fullmatch(re.escape(f"{REGISTRY}-{service}@sha256:") + "[0-9a-f]{64}", image):
                    parser.error("ожидается digest образа из реестра команды")
    elif args.images:
        parser.error("rollback не принимает аргументы")
    STATE.mkdir(exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STATE / "release.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        current = state.get("current")
        if args.operation == "rollback":
            target = current if state.get("pending") else state.get("previous")
            if not target:
                parser.error("нет проверенной версии для отката")
        else:
            target = args.images
        start = time.monotonic()
        # При сбое rollback повторит ту же цель, даже после прерывания процесса.
        if args.operation == "deploy":
            save(dict(state, pending=target))
        apply(target)
        save({"current": target, "previous": current if current != target else state.get("previous")})
        print(f"{args.operation}: {target[0]}, {time.monotonic() - start:.2f} с")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
