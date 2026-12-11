import os
import unittest

from app import app


class TasksAPI(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_health_checks_database(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["db"], "ok")
        self.assertEqual(response.headers["X-Instance-Id"], os.getenv("INSTANCE_ID", "local"))

    def test_empty_task(self):
        self.assertEqual(self.client.post("/api/tasks", json={"text": " "}).status_code, 400)

    def test_task_lifecycle(self):
        created = self.client.post("/api/tasks", json={"text": " CI test "})
        self.assertEqual(created.status_code, 200)
        task = created.json["task"]
        self.assertEqual(task["text"], "CI test")
        path = f"/api/tasks/{task['id']}"
        self.addCleanup(self.client.delete, path)
        self.assertIn(task, self.client.get("/api/tasks").json["tasks"])
        self.assertEqual(self.client.delete(path).status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 404)
