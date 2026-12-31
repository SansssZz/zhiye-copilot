"""Read-only HTTP checks for a dedicated, seeded local test instance."""

import os
from uuid import uuid4

from locust import HttpUser, between, task


class Reader(HttpUser):
    wait_time = between(0.1, 0.25)

    def on_start(self):
        self.client.headers.update(
            {"Authorization": "Bearer " + os.environ["MEMBER_TOKEN"]}
        )
        self.device = uuid4().hex
        self.session = uuid4().hex
        self.use_qwen = os.getenv("ZHIYE_LOCUST_QWEN") == "1"

    @task
    def documents(self):
        self.client.get("/documents", allow_redirects=False)

    @task(4)
    def chat(self):
        # Only fixed read-only prompts. Each simulated user has their own conversation.
        q, expected = (
            ("讲个笑话", "talk")
            if self.use_qwen
            else ("我想看上个月的工资单", "unsupported")
        )
        with self.client.post(
            "/chat",
            json={
                "q": q,
                "device": self.device,
                "session": self.session,
                "library": "office",
                "provider": "local",
                "mode": "smart",
                "save_history": False,
            },
            name=f"/chat [{expected}]",
            allow_redirects=False,
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
                return
            try:
                result = response.json()
                if (
                    result.get("kind") != expected
                    or not result.get("answer", "").strip()
                    or (self.use_qwen and not result.get("budget", {}).get("calls"))
                ):
                    response.failure("Incorrect /chat response")
            except (ValueError, AttributeError):
                response.failure("Invalid JSON response")
