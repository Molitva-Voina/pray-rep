import unittest

from worker.logging_utils import safe_error


class SafeErrorTests(unittest.TestCase):
    def test_redacts_amqp_password(self):
        error = RuntimeError(
            "cannot connect to amqps://worker:super-secret@rabbitmq:5671/vhost"
        )

        rendered = safe_error(error)

        self.assertNotIn("super-secret", rendered)
        self.assertIn(
            "amqps://worker:[REDACTED]@rabbitmq:5671/vhost",
            rendered,
        )


if __name__ == "__main__":
    unittest.main()
