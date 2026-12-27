import unittest

from fastapi.testclient import TestClient

from apps.evaluation.tests.local_gateway import ROLES, gateway

API = "/api/evaluation"


class LocalGateway(unittest.TestCase):
    def test_formal_login_resolves_four_project_roles(self):
        for role in ROLES:
            with self.subTest(role=role), gateway(role) as app, TestClient(app) as client:
                self.assertEqual(client.get("/evaluation/").status_code, 200)
                self.assertEqual(client.get(API + "/ready").status_code, 200)
                mode = client.get(API + "/mode").json()["data"]
                self.assertFalse(mode["demo"])
                self.assertEqual(mode["choices"], [])
                session = client.get(API + "/session", headers={"Authorization": "Bearer caller"})
                self.assertEqual(session.status_code, 200)
                self.assertEqual(session.json()["data"]["roles"], [role])
                self.assertEqual(client.post(API + "/demo/mentor", json={}).status_code, 404)
                self.assertEqual(client.post(API + "/signals/demo-dispatch", json={}).status_code, 404)

    def test_anonymous_and_unassigned_identities(self):
        with gateway("anonymous") as app, TestClient(app) as client:
            response = client.get(API + "/session", headers={"Authorization": "Bearer caller"})
            self.assertEqual(response.status_code, 401)
        with gateway("unassigned") as app, TestClient(app) as client:
            response = client.get(API + "/session")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"]["roles"], [])
