import unittest
from unittest.mock import patch

from reef.writes import apply


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.schema = {}
        self.rows = {}

    def write(self, body):
        upserts, deletes, response, self.schema, _ = apply(
            self.rows, body, self.schema, "cosine_distance"
        )
        for row_id in deletes:
            del self.rows[row_id]
        self.rows.update((row["id"], row) for row in upserts)
        return response

    def test_column_upsert_and_patch(self):
        result = self.write(
            {"upsert_columns": {"id": [1, 2], "name": ["one", "two"], "version": [1, 1]}}
        )
        self.assertEqual(result["rows_upserted"], 2)
        result = self.write(
            {"patch_columns": {"id": [1, 3], "version": [2, 2]}, "return_affected_ids": True}
        )
        self.assertEqual(result["patched_ids"], [1])
        self.assertEqual(
            self.rows,
            {
                1: {"id": 1, "name": "one", "version": 2},
                2: {"id": 2, "name": "two", "version": 1},
            },
        )
        self.write({"upsert_rows": [{"id": 1, "version": 3}]})
        self.assertIsNone(self.rows[1].get("name"))

    def test_conditional_writes(self):
        self.write({"upsert_rows": [{"id": 1, "version": 2}, {"id": 2, "version": 2}]})
        result = self.write(
            {
                "upsert_rows": [
                    {"id": 1, "version": 1},
                    {"id": 2, "version": 3},
                    {"id": 3, "version": 1},
                ],
                "upsert_condition": ["version", "Lt", {"$ref_new": "version"}],
                "return_affected_ids": True,
            }
        )
        self.assertEqual(result["upserted_ids"], [2, 3])
        result = self.write(
            {
                "deletes": [1, 2, 3, 4],
                "delete_condition": ["version", "Gte", 2],
                "return_affected_ids": True,
            }
        )
        self.assertEqual(result["deleted_ids"], [1, 2])
        self.assertEqual(list(self.rows), [3])

    def test_filter_write_order(self):
        self.write({"upsert_rows": [{"id": 1, "state": "old"}, {"id": 2, "state": "current"}]})
        result = self.write(
            {
                "delete_by_filter": ["state", "Eq", "old"],
                "patch_by_filter": {"filters": ["state", "Eq", "current"], "patch": {"state": "new"}},
                "upsert_rows": [{"id": 1, "state": "current"}],
                "return_affected_ids": True,
            }
        )
        self.assertEqual(result["rows_affected"], 3)
        self.assertEqual(result["deleted_ids"], [1])
        self.assertEqual(result["patched_ids"], [2])
        self.assertEqual(self.rows[1]["state"], "current")
        self.assertEqual(self.rows[2]["state"], "new")

    def test_partial_filter_writes(self):
        self.write({"upsert_rows": [{"id": 1, "state": "old"}, {"id": 2, "state": "old"}]})
        operation = {"delete_by_filter": ["state", "Eq", "old"]}
        with patch.dict("reef.writes.FILTER_LIMITS", {"delete_by_filter": 1}):
            with self.assertRaises(ValueError):
                self.write(operation)
            self.assertEqual(len(self.rows), 2)
            result = self.write({**operation, "delete_by_filter_allow_partial": True})
            self.assertTrue(result["rows_remaining"])
            self.assertEqual(result["rows_deleted"], 1)
            final = self.write(operation)
            self.assertNotIn("rows_remaining", final)
            self.assertEqual(self.rows, {})

    def test_write_failure_does_not_change_input(self):
        self.write({"upsert_rows": [{"id": 1, "state": "old"}]})
        original_schema = self.schema.copy()
        with self.assertRaises(ValueError):
            self.write(
                {
                    "upsert_rows": [{"id": 2, "extra": "value"}],
                    "patch_rows": [{"id": 1, "vector": [1, 0]}],
                }
            )
        self.assertEqual(list(self.rows), [1])
        self.assertEqual(self.schema, original_schema)

    def test_invalid_columns(self):
        with self.assertRaises(ValueError):
            self.write({"upsert_columns": {"id": [1, 2], "state": ["old"]}})


if __name__ == "__main__":
    unittest.main()
