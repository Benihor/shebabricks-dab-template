import csv
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

CSV_PATH = Path(__file__).parents[1] / "src" / "data" / "sample_visits.csv"


class SampleVisitsProfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with CSV_PATH.open(newline="", encoding="utf-8") as stream:
            cls.rows = list(csv.DictReader(stream))

    def test_required_shape(self) -> None:
        self.assertEqual(len(self.rows), 60)
        self.assertEqual(
            list(self.rows[0]),
            [
                "visit_id",
                "patient_id",
                "department",
                "visit_date",
                "status",
                "domain",
                "cost_center",
            ],
        )
        self.assertEqual(sum(not row["patient_id"] for row in self.rows), 2)

    def test_one_invalid_date(self) -> None:
        invalid = []
        for row in self.rows:
            try:
                date.fromisoformat(row["visit_date"])
            except ValueError:
                invalid.append(row["visit_date"])
        self.assertEqual(invalid, ["2025-02-30"])

    def test_observed_duplicate_profile(self) -> None:
        signature_fields = [field for field in self.rows[0] if field != "visit_id"]
        signatures = Counter(tuple(row[field] for field in signature_fields) for row in self.rows)
        self.assertEqual(sum(count - 1 for count in signatures.values()), 2)
        exact_rows = Counter(tuple(row.items()) for row in self.rows)
        self.assertEqual(sum(count - 1 for count in exact_rows.values()), 0)


if __name__ == "__main__":
    unittest.main()
