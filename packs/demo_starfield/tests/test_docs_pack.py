"""Wave 1A负向回归；不改动产物，只对内存文本/记录注入故障。"""
from pathlib import Path
import sys
import copy
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from docs_context import KNOWLEDGE, load_context
from docs_validation import read_document, validate_front, validate_carrier_text, validate_fields
from docs_validation import validate_text_boxes


class DocsPackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.context=load_context()

    def test_missing_simulated_is_rejected(self) -> None:
        front,_=read_document(KNOWLEDGE/"a/SF_A01.md")
        del front["simulated"]
        with self.assertRaises(ValueError):
            validate_front(front,self.context)

    def test_unknown_field_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_fields("sx_cm_offer.undefined_field",self.context)

    def test_wrong_object_selector_is_rejected(self) -> None:
        _,body=read_document(KNOWLEDGE/"a/SF_A07.md")
        selector=self.context.case("O01")["selector"]
        original=next(f"{k}={v}" for k,v in selector.items())
        body=body.replace(original,"wrong_object")
        with self.assertRaises(ValueError):
            validate_carrier_text(body,self.context,"O01")

    def test_example_scope_is_required(self) -> None:
        _,body=read_document(KNOWLEDGE/"a/SF_A03.md")
        with self.assertRaises(ValueError):
            validate_carrier_text(body.replace("示例口径：","现行口径："),self.context,"D01")

    def test_equivalent_units_are_not_conflicts(self) -> None:
        _,body=read_document(KNOWLEDGE/"c/SF_C03.md")
        validate_carrier_text(body,self.context,"E02")

    def test_overlap_is_rejected(self) -> None:
        record={"text_boxes":[[0,0,30,20],[10,10,40,30]],"text_box_count":2,"width":100,"height":100}
        with self.assertRaises(ValueError):
            validate_text_boxes(record)


if __name__=="__main__":
    unittest.main()
