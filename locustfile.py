from locust import HttpUser, task, between
import random

CLIENTS = ["premium-client", "free-client", "test-client-1", "test-client-2"]
ENDPOINTS = ["/api/orders", "/api/search", "/api/products", "/api/users"]

class NormalUser(HttpUser):
    wait_time = between(0.05, 0.2)

    @task(3)
    def check_normal(self):
        self.client.post("/api/v1/check", json={
            "client_id": random.choice(CLIENTS),
            "endpoint": random.choice(ENDPOINTS),
            "method": "GET",
        })

    @task(1)
    def check_heavy(self):
        # Simulate a client hammering one endpoint (triggers AI classifier)
        self.client.post("/api/v1/check", json={
            "client_id": "stress-client",
            "endpoint": "/api/orders",
            "method": "POST",
        })

class BotUser(HttpUser):
    """Simulates a bot with uniform timing — should trigger SUSPICIOUS/BOT classification"""
    wait_time = between(0.1, 0.105)  # Nearly uniform 100ms intervals

    @task
    def hammer_login(self):
        self.client.post("/api/v1/check", json={
            "client_id": "bot-client-sim",
            "endpoint": "/api/login",
            "method": "POST",
            "user_agent": "curl/7.68.0",
        })