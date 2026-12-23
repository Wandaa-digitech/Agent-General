"""测试公用工具。所有文件都写在临时目录，只使用合成数据。"""

import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CSV = PROJECT_ROOT / "examples" / "sample.csv"
EXPECTED_REPORT = PROJECT_ROOT / "examples" / "expected_report.md"
INSTRUCTION = "汇总这份 CSV，按类别求金额合计，标出异常行"


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data_dir = self.root / "data"
        self.csv_path = self.root / "input.csv"
        self.csv_path.write_bytes(SAMPLE_CSV.read_bytes())

    def report_files(self):
        """报告目录中的全部文件，包括未清理的临时文件。"""
        return sorted(p.name for p in (self.data_dir / "reports").glob("*"))
