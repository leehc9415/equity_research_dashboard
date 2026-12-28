import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from insider.ownership import ownership  # noqa: E402


def rep(no, day, filer, pct, holders, contract=None, form="BULK_G"):
    return dict(rcept_no=no, rcept_dt=day, form=form, reporter=dict(name=filer), group_pct_after=pct,
                contract_pct=contract, holders=holders, external=False, change_method=None, reason_text=None)


class OwnershipTest(unittest.TestCase):
    A, B = ["홍 길 동", "500101", "본인", 30], ["홍아들", "800101", "친인척", 2]

    def test_new_lead_reporter_replaces_old_and_outsider_is_separate(self):
        fs = [rep("1", "2024-01-02", "홍길동", 32, [self.A, self.B]),
              rep("5", "2024-05-01", "외부투자", 5, [["외부투자", "999", "본인", 5]]),
              rep("6", "2024-06-01", "홍아들", 32, [["홍아들", "800101", "본인", 32]]),
              rep("7", "2024-06-01", "홍길동", 0, [["홍길동", "500101", "본인", 0]])]   # 증여로 대표 보고자 교체
        self.assertEqual(ownership(fs), dict(cur=dict(rdt="2024-06-01", rno="6", pct=32, holders=[["홍아들", "본인", 32]])))
        self.assertEqual(ownership(fs[:2])["cur"]["holders"], [["홍길동", "본인", 30], ["홍아들", "친인척", 2]])
        self.assertIsNone(ownership([]))

    def test_partial_report_by_group_member_does_not_replace_total(self):
        fs = [rep("1", "2024-01-02", "홍길동", 32, [self.A, self.B]),
              rep("2", "2024-02-01", "홍아들", 2, [["홍아들", "800101", "본인", 2]])]
        self.assertEqual(ownership(fs)["cur"]["pct"], 32)

    def test_owner_change_report_with_mixed_table_is_ignored(self):
        new = ["새주주", "900", "본인", 50]
        fs = [rep("1", "2024-01-02", "회사", 32, [self.A, self.B, new], form="MAJOR"),
              rep("2", "2024-01-03", "새주주", 50, [new])]
        self.assertEqual(ownership(fs)["cur"]["holders"], [["새주주", "본인", 50]])


if __name__ == "__main__":
    unittest.main()
