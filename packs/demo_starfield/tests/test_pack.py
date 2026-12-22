"""回归检查校验器会拒绝数据漂移；全部在内存中完成。"""
import copy
from pathlib import Path
import sys
import unittest

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pack_model import ROOT
from sql_pack_parser import parse_pack
from verify_rules import validate_structure, validate_truth, validate_relations
from verify_mysql_pack import sensitive_scan


class PackMutationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pack = parse_pack(ROOT / "mysql/init")
        cls.canon = yaml.safe_load((ROOT / "CANON_TRUTH.yaml").read_text(encoding="utf-8"))

    def test_current_value_drift_is_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.rows["sx_cm_offer"][0]["fen_n"] += 1
        with self.assertRaises(ValueError):
            validate_truth(changed, self.canon)

    def test_equivalent_units_remain_equal(self) -> None:
        cases = validate_truth(self.pack, self.canon)
        self.assertFalse(next(c for c in cases if c["id"] == "E02")["expected_difference"])

    def test_wrong_object_is_rejected(self) -> None:
        canon = copy.deepcopy(self.canon)
        next(c for c in canon["cases"] if c["id"] == "O01")["selector"] = {"cfg_k":1}
        with self.assertRaises(ValueError):
            validate_truth(self.pack, canon)

    def test_missing_table_is_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        del changed.tables["sx_sc_mail"]
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_orphan_reward_is_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.rows["sx_rw_line"][0]["item_k"] = 99999
        with self.assertRaises(ValueError):
            validate_relations(changed)

    def test_duplicate_primary_key_is_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.rows["sx_rw_line"][1] = changed.rows["sx_rw_line"][0].copy()
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_copied_payloads_are_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        first = changed.rows["sx_cm_offer"][0]
        for row in changed.rows["sx_cm_offer"][1:]:
            for key,value in first.items():
                if key not in {"cfg_k","name_tid"}:
                    row[key] = value
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_oversized_enum_is_rejected(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.rows["sx_hr_core"][0]["role_e"] = 99999
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_no_native_json_or_fk(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.native_json = 1
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)
        changed.native_json = 0
        changed.foreign_keys = 1
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_category_quota_is_enforced(self) -> None:
        changed = copy.deepcopy(self.pack)
        changed.tables["sx_cm_offer"]["category"] = "战斗与结算"
        with self.assertRaises(ValueError):
            validate_structure(changed, self.canon)

    def test_sensitive_terms_are_blocked_without_echo(self) -> None:
        term = "星域" + "远征"
        with self.assertRaises(ValueError) as caught:
            sensitive_scan(ROOT, [], [term])
        self.assertNotIn(term, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
