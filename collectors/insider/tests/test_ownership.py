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

    def test_history_cluster_and_transfer(self):
        fs = [
            rep("1", "2024-01-02", "홍길동", 32, [self.A, self.B], 10),
            rep("2", "2024-02-01", "홍길동", 32, [self.A, self.B], 10),        # 계약 연장만: 이력에 안 남음
            rep("3", "2024-03-01", "홍길동", 32, [self.A, self.B], 12),        # 담보 증가: 추이에 남음
            rep("4", "2024-04-01", "외부투자", 40, [["외부투자", "999", "본인", 40]]),
            rep("5", "2024-05-01", "외부투자", 5, [["외부투자", "999", "본인", 5]]),
            # 증여로 대표 보고자 교체: 0% 보고가 매도로 보이면 안 된다
            rep("6", "2024-06-01", "홍아들", 32, [["홍아들", "800101", "본인", 32]], 12),
            rep("7", "2024-06-01", "홍길동", 0, [["홍길동", "500101", "본인", 0]], 0),
        ]
        o = ownership(fs, [])
        self.assertEqual([h[:3] for h in o["hist"]], [["2024-01-02", 32, 10], ["2024-03-01", 32, 12], ["2024-06-01", 32, 12]])
        self.assertEqual(o["hist"][-1][5], [["홍길동", 30, 0], ["홍아들", 2, 32]])
        self.assertEqual((o["cur"]["pct"], o["cur"]["contract"], o["cur"]["holders"]), (32, 12, [["홍아들", "본인", 32]]))
        self.assertEqual(o["others"], [["외부투자", "2024-05-01", 5, "5"]])

    def test_major_report_keeps_known_contract(self):
        fs = [rep("1", "2024-01-02", "홍길동", 32, [self.A, self.B], 10),
              rep("2", "2024-02-01", "회사", 31.5, [["홍길동", "500101", "본인", 29.5], self.B], form="MAJOR")]
        o = ownership(fs, [dict(form="MAJOR", rcept_no="2", reason="장내매도(-)")])
        self.assertEqual((o["cur"]["contract"], o["cur"]["cdt"], o["hist"][-1][4]), (10, "2024-01-02", "장내매도(-)"))
        self.assertIsNone(ownership([], []))

    def test_partial_report_by_group_member_does_not_replace_total(self):
        fs = [rep("1", "2024-01-02", "홍길동", 32, [self.A, self.B]),
              rep("2", "2024-02-01", "홍아들", 2, [["홍아들", "800101", "본인", 2]]),
              rep("3", "2024-03-01", "홍길동", 33, [["홍길동", "500101", "본인", 31], self.B])]
        self.assertEqual([h[1] for h in ownership(fs, [])["hist"]], [32, 33])
        self.assertEqual(ownership(fs[:2], [])["cur"]["pct"], 32)

    def test_owner_change_report_with_mixed_table_is_ignored(self):
        new = ["새주주", "900", "본인", 50]
        fs = [rep("1", "2024-01-02", "회사", 32, [self.A, self.B, new], form="MAJOR"),
              rep("2", "2024-01-03", "새주주", 50, [new])]
        self.assertEqual(ownership(fs, [])["cur"]["holders"], [["새주주", "본인", 50]])


if __name__ == "__main__":
    unittest.main()
