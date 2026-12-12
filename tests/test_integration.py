"""Real HTTP integration tests against two app containers and PostgreSQL 16."""

import json
import os
import secrets
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_SHA = "0123456789abcdef0123456789abcdef01234567"


def docker(*args, check=True):
    return subprocess.run(
        ["docker", *args], check=check, capture_output=True, text=True,
        encoding="utf-8", errors="replace", cwd=ROOT
    ).stdout.strip()


def request(url, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        raw = response.read()
        return response.status, json.loads(raw) if raw else None


def wait_status(url, expected):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            status, _ = request(url)
            if status == expected:
                return
        except (OSError, TimeoutError):
            pass
        time.sleep(0.5)
    raise AssertionError(f"{url} did not return {expected} within 60 seconds")


class ProductIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prefix = "tv2-crud-" + secrets.token_hex(4)
        cls.image = cls.prefix + ":test"
        cls.db = cls.prefix + "-db"
        cls.apps = [cls.prefix + "-app1", cls.prefix + "-app2"]
        cls.network = cls.prefix + "-network"
        cls.addClassCleanup(cls.cleanup)
        docker("build", "-t", cls.image, ".")
        docker("network", "create", cls.network)
        # The generated password only exists in the process and test containers.
        cls.password = secrets.token_urlsafe(24)
        cls.urls = []
        for name in cls.apps:
            env = {
                "DB_HOST": cls.db, "DB_PORT": "5432", "DB_USER": "product_test",
                "DB_PASSWORD": cls.password, "DB_NAME": "product_test",
                "APP_VERSION": TEST_SHA,
            }
            args = ["run", "-d", "--name", name, "--network", cls.network,
                    "-p", "127.0.0.1::8000"]
            for key, value in env.items():
                args.extend(["-e", f"{key}={value}"])
            docker(*args, cls.image)
            port = docker("port", name, "8000/tcp").split(":")[-1]
            cls.urls.append(f"http://127.0.0.1:{port}")

    @classmethod
    def cleanup(cls):
        for name in [*cls.apps, cls.db]:
            docker("rm", "-f", "-v", name, check=False)
        docker("network", "rm", cls.network, check=False)
        docker("image", "rm", cls.image, check=False)

    def test_01_delayed_database_and_concurrent_initialization(self):
        for url in self.urls:
            wait_status(url + "/health/live", 200)
            self.assertEqual(request(url + "/health/ready")[0], 503)
            self.assertEqual(request(url + "/version"), (200, {"sha": TEST_SHA}))
        # Both apps are already retrying when the empty database starts.
        docker("run", "-d", "--name", self.db, "--network", self.network,
               "-e", "POSTGRES_USER=product_test", "-e", "POSTGRES_DB=product_test",
               "-e", f"POSTGRES_PASSWORD={self.password}", "postgres:16-alpine")
        for url in self.urls:
            wait_status(url + "/health/ready", 200)
            self.assertEqual(request(url + "/products"), (200, []))
        self.assertEqual(
            docker("exec", self.apps[0], "id", "-u"), "10001"
        )

    def test_02_crud_validation_and_shared_data(self):
        first, second = self.urls
        status, product = request(first + "/products", "POST", {"name": "  Coffee  ", "price": "12.30"})
        self.assertEqual(status, 201)
        self.assertEqual(product["name"], "Coffee")
        self.assertEqual(product["price"], "12.30")
        path = f"/products/{product['id']}"
        self.assertEqual(request(second + path), (200, product))
        self.assertEqual(request(second + "/products"), (200, [product]))
        status, changed = request(second + path, "PUT", {"name": "Tea", "price": "0.00"})
        self.assertEqual(status, 200)
        self.assertEqual(changed["price"], "0.00")
        self.assertEqual(request(first + path), (200, changed))
        for payload in [
            {}, {"name": "", "price": 1}, {"name": "   ", "price": 1},
            {"name": "x" * 256, "price": 1}, {"name": 123, "price": 1},
            {"name": "x", "price": -1}, {"name": "x", "price": "NaN"},
            {"name": "x", "price": "Infinity"}, {"name": "x", "price": "1.001"},
            {"name": "x", "price": "10000000000"}, {"name": "x", "price": None},
            {"name": "x", "price": 1, "id": 99},
        ]:
            with self.subTest(payload=payload):
                self.assertEqual(request(first + "/products", "POST", payload)[0], 422)
                self.assertEqual(request(first + path, "PUT", payload)[0], 422)
        for identifier in ["0", "-1", "abc", "9223372036854775808"]:
            self.assertEqual(request(first + "/products/" + identifier)[0], 422)
        self.assertEqual(request(first + path, "DELETE"), (204, None))
        self.assertEqual(request(first + path)[0], 404)
        self.assertEqual(request(first + path, "PUT", {"name": "Gone", "price": 1})[0], 404)
        self.assertEqual(request(first + path, "DELETE")[0], 404)

    def test_03_concurrent_writes(self):
        def create(index):
            return request(self.urls[index % 2] + "/products", "POST",
                           {"name": f"Product {index}", "price": "1.25"})
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(create, range(16)))
        self.assertTrue(all(status == 201 for status, _ in results))
        self.assertEqual(len({body["id"] for _, body in results}), 16)
        self.assertEqual(len(request(self.urls[0] + "/products")[1]), 16)

    def test_04_database_outage_recovery_and_app_restart(self):
        docker("stop", self.db)
        for url in self.urls:
            self.assertEqual(request(url + "/health/live")[0], 200)
            self.assertEqual(request(url + "/version"), (200, {"sha": TEST_SHA}))
            self.assertEqual(request(url + "/health/ready")[0], 503)
            self.assertEqual(request(url + "/products")[0], 503)
        docker("start", self.db)
        for url in self.urls:
            wait_status(url + "/health/ready", 200)
        docker("restart", *self.apps)
        # Docker may allocate a different host port after restarting a container.
        for name in self.apps:
            port = docker("port", name, "8000/tcp").split(":")[-1]
            url = f"http://127.0.0.1:{port}"
            wait_status(url + "/health/ready", 200)
            self.assertEqual(len(request(url + "/products")[1]), 16)


if __name__ == "__main__":
    os.chdir(ROOT)
    unittest.main(verbosity=2)
