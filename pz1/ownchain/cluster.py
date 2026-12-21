"""Launch and stop three local HTTP processes with separate state and logs."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import httpx

from .node import http_client

PORTS = (8001, 8002, 8003)


@dataclass
class RunningNode:
    process: subprocess.Popen
    pid: int
    launch_id: str


def url(port: int, route: str = "") -> str:
    return f"http://127.0.0.1:{port}{route}"


def request(client, port: int, method: str, route: str, payload=None):
    response = client.request(method, url(port, route), json=payload)
    response.raise_for_status()
    return response.json()


def start_node(port: int, state: Path, log: Path) -> RunningNode:
    log.parent.mkdir(parents=True, exist_ok=True)
    launch_id = uuid4().hex
    with log.open("ab", buffering=0) as stream:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "ownchain.node", "--port", str(port),
             "--state", str(state.resolve()), "--launch-id", launch_id],
            stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    deadline = time.monotonic() + 15
    with http_client(timeout=0.5) as client:
        try:
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    status = request(client, port, "GET", "/status")
                    # The Windows venv launcher can wrap the actual Python process.
                    if status["launch_id"] == launch_id:
                        return RunningNode(process, status["pid"], launch_id)
                except (httpx.HTTPError, ValueError, KeyError):
                    pass
                time.sleep(0.1)
            raise RuntimeError(f"OwnChain node on port {port} did not start. See {log}")
        except BaseException:
            stop_process(RunningNode(process, process.pid, launch_id))
            raise


def stop_process(node: RunningNode) -> None:
    process = node.process
    if process.poll() is None:
        if node.pid == process.pid:
            process.terminate()
        else:
            os.kill(node.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def connect(client, left: int, right: int, connect_peers: bool = True) -> None:
    method = "POST" if connect_peers else "DELETE"
    request(client, left, method, "/peers", {"url": url(right)})
    request(client, right, method, "/peers", {"url": url(left)})


def start_cluster(directory: Path) -> None:
    manifest = directory / "processes.json"
    if manifest.exists():
        raise RuntimeError(f"Cluster manifest already exists at {manifest}. Run Stop-Nodes.ps1 first.")
    processes = {}
    identity = {}
    try:
        for port in PORTS:
            state = (directory / f"node-{port}.json").resolve()
            processes[port] = start_node(port, state, directory / f"node-{port}.log")
            identity[port] = {"pid": processes[port].pid, "state_file": str(state),
                              "launch_id": processes[port].launch_id}
        with http_client() as client:
            connect(client, 8001, 8002)
            connect(client, 8002, 8003)
            for port in (8002, 8001, 8003):
                request(client, port, "POST", "/sync")
        manifest.write_text(json.dumps(identity, indent=2), encoding="utf-8")
    except BaseException:
        for process in processes.values():
            stop_process(process)
        raise
    print(json.dumps(identity, indent=2))


def stop_cluster(directory: Path) -> None:
    manifest = directory / "processes.json"
    if not manifest.exists():
        print("No managed cluster is running.")
        return
    identity = json.loads(manifest.read_text(encoding="utf-8"))
    unresolved = {}
    with http_client(timeout=2) as client:
        for port_text, expected in identity.items():
            port = int(port_text)
            try:
                status = request(client, port, "GET", "/status")
            except httpx.ConnectError:
                print(f"{port}: listener is already stopped.")
                continue
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                print(f"{port}: could not verify listener identity ({exc}).")
                unresolved[port_text] = expected
                continue
            if any(status.get(key) != value for key, value in expected.items()):
                print(f"{port}: listener belongs to a different process.")
                continue
            os.kill(expected["pid"], signal.SIGTERM)
            print(f"{port}: stopped PID {expected['pid']}.")
    if unresolved:
        manifest.write_text(json.dumps(unresolved, indent=2), encoding="utf-8")
        raise RuntimeError("Some listeners could not be verified and stopped.")
    manifest.unlink()


def main():
    parser = argparse.ArgumentParser(description="Manage local OwnChain processes")
    parser.add_argument("action", choices=("start", "stop"))
    parser.add_argument("--directory", type=Path, default=Path("state/cluster"))
    args = parser.parse_args()
    action = start_cluster if args.action == "start" else stop_cluster
    action(args.directory.resolve())


if __name__ == "__main__":
    main()
