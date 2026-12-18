"""Run a reproducible loopback benchmark with multiple TaskMate clients.

Usage from the project root:
    python -m scripts.run_multi_client_benchmark --clients 10

The script uses a temporary SQLite database and does not modify data/taskmate.db.
It measures local development performance only; it is not a network SLA.
"""

from __future__ import annotations

import argparse
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from client.network_client import NetworkClient
from server.server import TaskMateServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark multiple TaskMate clients on loopback.")
    parser.add_argument("--clients", type=int, default=10, help="Number of simultaneous client connections (2–50).")
    args = parser.parse_args()
    if not 2 <= args.clients <= 50:
        parser.error("--clients must be between 2 and 50")

    with tempfile.TemporaryDirectory(prefix="taskmate-benchmark-") as temp_dir:
        db_path = Path(temp_dir) / "benchmark.db"
        server = TaskMateServer("127.0.0.1", 0, db_path=db_path)
        host, port = server.start()
        clients = [NetworkClient() for _ in range(args.clients)]
        try:
            for client in clients:
                client.connect(host, port)

            def register_and_login(index: int) -> float:
                username = f"bench_user_{index:02d}"
                started = time.perf_counter()
                registered = clients[index].register(username, "Benchmark-Pass-123")
                if registered.get("status") != "OK":
                    raise RuntimeError(f"Registration failed for {username}: {registered}")
                logged_in = clients[index].login(username, "Benchmark-Pass-123")
                if logged_in.get("status") != "OK":
                    raise RuntimeError(f"Login failed for {username}: {logged_in}")
                return time.perf_counter() - started

            with ThreadPoolExecutor(max_workers=args.clients) as executor:
                auth_latencies = list(executor.map(register_and_login, range(args.clients)))

            def create_task(index: int) -> float:
                started = time.perf_counter()
                response = clients[index].create_task(
                    f"Benchmark task {index + 1}", "Created by the multi-client benchmark", "MEDIUM"
                )
                if response.get("status") != "OK":
                    raise RuntimeError(f"Task creation failed for client {index}: {response}")
                return time.perf_counter() - started

            batch_started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=args.clients) as executor:
                task_latencies = list(executor.map(create_task, range(args.clients)))
            batch_duration = time.perf_counter() - batch_started

            visible_counts = []
            for client in clients:
                response = client.get_tasks()
                if response.get("status") != "OK":
                    raise RuntimeError(f"GET_TASKS failed: {response}")
                visible_counts.append(len(response.get("data", {}).get("tasks", [])))

            print(f"clients_connected={args.clients}")
            print(f"max_register_login_latency_seconds={max(auth_latencies):.4f}")
            print(f"create_task_latency_avg_seconds={statistics.mean(task_latencies):.4f}")
            print(f"create_task_latency_max_seconds={max(task_latencies):.4f}")
            print(f"concurrent_create_task_batch_seconds={batch_duration:.4f}")
            print(f"task_counts_seen_by_clients={sorted(set(visible_counts))}")
            if any(count != args.clients for count in visible_counts):
                raise RuntimeError("Not every client observed the full shared task list.")
            print("result=PASS")
        finally:
            for client in clients:
                try:
                    client.disconnect()
                except Exception:
                    pass
            server.stop()


if __name__ == "__main__":
    main()
