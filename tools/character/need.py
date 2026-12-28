"""檢查套件有沒有裝；缺的話說清楚要裝什麼，不印程式堆疊。"""
import sys
from importlib.util import find_spec


def need(*modules):
    lost = [m for m in modules if not find_spec(m)]
    if lost:
        sys.exit(f"缺少 Python 套件：{'、'.join(lost)}。請在 repo 根目錄先執行 pip install -r tools/character/requirements.txt")
