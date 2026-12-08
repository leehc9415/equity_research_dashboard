import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.prices.kiwoom_flows import num


def test_kiwoom_signed_numbers():
    assert num("+2910") == 2910
    assert num("-1523") == -1523
    assert num("--52210") == -52210   # ka90007 은 음수에 '-' 가 두 번 붙어 온다
    assert num("0") == 0
    assert num("") is None and num(None) is None
