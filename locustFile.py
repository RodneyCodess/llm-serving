from locust import HttpUser, task, between

PROMPT = "Make a 1 page essay how to build a better world"

class LLMUser(HttpUser):

    @task
    def generate(self):
        self.client.post("/v1/chat/completions", json={"model": "Qwen/Qwen2.5-7B-Instruct", "messages": [{"role": "user", "content": PROMPT}], "max_tokens": 100})
