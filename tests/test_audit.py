import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit import audit


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.matrix = {"year": 2025, "monthly": {}, "projects": [
            {"id": "P01", "monthly": {"02": {}}, "activeDays": 2},
            {"id": "P02", "monthly": {"03": {}}, "activeDays": 1}]}
        for i in range(1, 13):
            pid = ["P01"] if i == 2 else ["P02"] if i == 3 else []
            self.matrix["monthly"][f"{i:02}"] = dict(messages=len(pid)*10, topProjects=pid, unassigned=0)
        self.story = {"chapters": [{"evidence": [{"date": "2025-03-01"}]}]}
        self.case = dict(projects=["P02"], chapters=[1], goal="private", outcome="unknown",
                         why="private", limit="private")
        self.plan = {"cases": [self.case]}

    def test_attention_does_not_mean_mandatory_inclusion(self):
        review = audit(self.matrix, self.story, self.plan)
        self.assertIn("P01 是", review)
        self.assertIn("02 月", review)
        self.assertIn("仅一天", review)
        self.assertNotIn("private", review)
        self.plan["cases"].append(dict(self.case, projects=["P01"], chapters=[]))
        self.assertNotIn("P01 是", audit(self.matrix, self.story, self.plan))

    def test_mismatch_and_unaccounted_chapters(self):
        self.case["projects"] = ["P01"]
        self.assertIn("无重叠", audit(self.matrix, self.story, self.plan))
        for indexes in [[], [False], [2], [-1]]:
            with self.assertRaises(ValueError):
                audit(self.matrix, self.story, {"cases": [dict(self.case, chapters=indexes)]})

    def test_invalid_project_and_wrong_year(self):
        with self.assertRaises(ValueError):
            audit(self.matrix, self.story, {"cases": [dict(self.case, projects=["P98"])]})
        self.story["chapters"][0]["evidence"][0]["date"] = "2024-12-31"
        with self.assertRaises(ValueError):
            audit(self.matrix, self.story, self.plan)
