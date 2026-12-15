import os
from locust import HttpUser, between, task


class Reader(HttpUser):
    wait_time = between(0.1, 0.25)

    @task
    def documents(self):
        self.client.get(
            "/documents",
            headers={"Authorization": "Bearer " + os.environ["MEMBER_TOKEN"]},
        )
