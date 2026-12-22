"""xref.py·sec.py 시험. 실행: python3 -m unittest discover -s tools/xref

실제 사용법(python3 -I 스크립트 company-docs)대로 하위 프로세스로 돌리고 출력을 본다.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

BASE = {
    "00_PROJECT_INSTRUCTIONS.md": "## 1. 목적\n## 2. 원칙\n## 3. 범위\n",
    "01_README.md": "## 1. 시작\n## 2. 파일\n",
    "02_ROADMAP_GATES.md": "## 1. 단계\n| G0-1 | 조건 |\n| G1-7 | 조건 |\n",
    "03_ADVISOR_STARTUP.md": "## 1. 역할\n## 2. 일\n",
    "04_QUESTION_BANK.md": "| Q0-1 | 질문 |\n| Q1-9 | 질문 |\n",
    "05_ADVISOR_ORG.md": "## 1. 조직\n## 3. 기능\n### 3.1 마케팅\n### 3.2 고객\n### 3.3 자문\n### 3.7 경계\n",
    "08_LEGAL_CHECKLIST.md": "## 1. 법\n| L-01 | 확인 |\n",
    "10_COMPANY_STATE_v8.md": "".join(f"## {i}. 절\n" for i in range(1, 16)),
    "11_DECISION_LOG_v8.md": "| D-001 | 결정 |\n",
}


def run(script, extra):
    """extra = {파일명: 덧붙일 본문}. 표준출력을 돌려준다."""
    with tempfile.TemporaryDirectory() as d:
        for name, text in BASE.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text + extra.get(name, ""))
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, script), d],
                           capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout


class TestXref(unittest.TestCase):
    def issues(self, line, name="01_README.md"):
        out = run("xref.py", {name: line + "\n"})
        n = int(re.search(r"^문제 (\d+)$", out, re.M).group(1))
        return n, out

    def test_clean_base(self):
        self.assertEqual(self.issues("")[0], 0)

    def test_report_filename_is_not_a_doc_reference(self):
        for line in ("근거 reports/20261127_G0_게이트점검_v1.md",
                     "`20261127_G0_수익성추정_v3.md`",
                     "reports/20261126_Q1-9_공개자료조사_v1.md"):
            with self.subTest(line):
                n, out = self.issues(line)
                self.assertEqual(n, 0, out)

    def test_broken_references_are_still_caught(self):
        for line, kind in (("`27_GOVERNANCE.md` 참조", "파일 없음"),
                           ("근거(27_G)", "파일 없음"),
                           ("문서27_GOVERNANCE.md", "파일 없음"),
                           ("`05_ADVISOR_OGR.md`", "파일명 불일치"),
                           ("`05_ADVISOR_ORG.md` 9절", "절 없음"),
                           ("정본 16절", "절 없음"),
                           ("Q9-9", "Q 번호 없음"),
                           ("G1-99", "G 번호 없음"),
                           ("L-99", "L 번호 없음"),
                           ("D-999", "D 번호 없음"),
                           ("G7 통과", "게이트 없음")):
            with self.subTest(line):
                n, out = self.issues(line)
                self.assertEqual(n, 1, out)
                self.assertIn(kind, out)

    def test_broken_reference_beside_report_filename(self):
        n, out = self.issues("reports/20261127_G0_x_v1.md, `27_GOVERNANCE.md`")
        self.assertEqual(n, 1, out)


class TestSec(unittest.TestCase):
    def check(self, text, name="03_ADVISOR_STARTUP.md"):
        out = run("sec.py", {name: text + "\n"})
        m = re.search(r"^절 참조 (\d+) 없음 (\d+)(?: 추정 (\d+) 외부 \d+)?$", out, re.M)
        return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), out

    def assertResult(self, text, total, bad, guess=0, name="03_ADVISOR_STARTUP.md"):
        *got, out = self.check(text, name)
        self.assertEqual(got, [total, bad, guess], out)

    def test_clean_base(self):
        self.assertResult("", 0, 0)

    # 다른 파일의 절을 가리키는 참조
    def test_table_header_names_the_target(self):
        t = "| 산출물 | 정본 위치 |\n|---|---|\n| 과제 | {} |"
        self.assertResult(t.format("15절"), 1, 0)
        self.assertResult(t.format("16절"), 1, 1)
        self.assertResult(t.format("`05_ADVISOR_ORG.md` 15절"), 1, 1)

    def test_table_header_applies_to_its_own_column_and_table_only(self):
        self.assertResult("| 정본 위치 | 메모 |\n|---|---|\n| 1절 | 15절 |", 2, 1)
        self.assertResult("| 메모 | 정본 위치 |\n|---|---|\n| 가 | 1절 |\n\n| 가 | 나 |\n|---|---|\n| 다 | 15절 |", 2, 1)

    def test_table_header_without_location_word_is_ignored(self):
        self.assertResult("| 정본 요약 |\n|---|\n| 15절 |", 1, 1)

    def test_implicit_subsection_with_single_owner(self):
        self.assertResult("3.7의 경계 확인", 1, 0, 1, name="04_QUESTION_BANK.md")
        self.assertResult("3.9의 경계 확인", 1, 1, 0, name="04_QUESTION_BANK.md")

    def test_implicit_subsection_is_not_guessed_when_ambiguous(self):
        out = run("sec.py", {"04_QUESTION_BANK.md": "3.7의 경계\n", "08_LEGAL_CHECKLIST.md": "### 3.7 요건\n"})
        self.assertIn("없음 1 추정 0", out)

    def test_implicit_subsection_is_not_guessed_when_own_file_has_subsections(self):
        out = run("sec.py", {"05_ADVISOR_ORG.md": "4.3의 내용\n", "08_LEGAL_CHECKLIST.md": "### 4.3 요건\n"})
        self.assertIn("없음 1 추정 0", out)

    def test_section_mentioned_again_after_another_file(self):
        self.assertResult("정본 14절의 번호와 `01_README.md` 1절 안내를 14절에 맞게 고친다", 3, 0, 1)
        self.assertResult("정본 14절의 번호와 `01_README.md` 1절 안내를 13절에 맞게 고친다", 3, 1)
        self.assertResult("정본 14절의 번호와 `01_README.md` 14절", 2, 1)

    def test_report_section_is_outside_the_doc_set(self):
        self.assertResult("reports/20261127_G0_게이트점검_v1.md 7절", 0, 0)
        self.assertResult("근거 `20261127_G0_게이트점검_v1.md`, 7절", 1, 1)

    def test_named_outside_document(self):
        for line in ("설계안 v5 6절", "설계안 v5 4.4·12절", "(검토서 2절)", "G0 재점검 4절", "설계안 v5 5.5, 확인"):
            with self.subTest(line):
                self.assertResult(line, 0, 0)
        self.assertIn("외부 2", self.check("설계안 v5 4.4·12절")[-1])
        self.assertResult("설계안 v5와 `05_ADVISOR_ORG.md` 9절", 1, 1)
        self.assertResult("정본 16절, 설계안 v5 6절", 1, 1)

    # 접미어 없는 절 번호
    def test_suffixless_missing_section(self):
        for line in ("`05` 3.9, 참조", "`05_ADVISOR_ORG.md` 3.9", "(`05_ADVISOR_ORG.md` 3.9)",
                     "`05` 3.9와 비교", "`05` 3.9 참조", "정본 16, 확인", "정본 16 참조",
                     "`05_ADVISOR_ORG.md` 9)", "| `05` 3.9 | 비고 |", "지침 4.", "`05` 3.9 마케팅"):
            with self.subTest(line):
                self.assertResult(line, 1, 1)

    def test_suffixless_existing_section(self):
        self.assertResult("`05` 3.7, 정본 15.", 2, 0)
        self.assertResult("`05_ADVISOR_ORG.md` 3.1~3.3)과 대조", 3, 0)
        self.assertResult("`05` 3.1, 3.9)", 2, 1)

    def test_suffixless_numbers_in_a_section_column(self):
        t = "| 단계 | 정본에서 채우는 절 |\n|---|---|\n| 3 준비 | {} |"
        self.assertResult(t.format("2 사명·비전, 15 가설 장부"), 2, 0)
        self.assertResult(t.format("2 사명·비전, 16 가설 장부"), 2, 1)
        self.assertResult(t.format("지표 20 개, 30 개"), 0, 0)

    def test_suffixless_in_own_file(self):
        self.assertResult("3.9, 확인", 1, 1, name="05_ADVISOR_ORG.md")

    def test_plain_numbers_are_not_sections(self):
        for line in ("연 0.2%, 확인", "자기자본 2.5억원", "정본 3개", "정본 2안, 미확정", "단가 $1.95,",
                     "단위(5-1-1)는", "정본 2026-11-26", "정본 2026, 갱신", "평점 4.5, 보통",
                     "지침 3건", "판 v4.9, 확인", "정본 16 개", "`05` 3.9%", "`05` 3.9 억원", "`99` 7, 확인"):
            with self.subTest(line):
                self.assertResult(line, 0, 0)

    def test_suffixed_missing_section_is_still_caught(self):
        for line in ("9절", "정본 16절", "`05` 3.9절", "`05` 3.9에 있다", "`99_NONE.md` 1절"):
            with self.subTest(line):
                self.assertResult(line, 1, 1)


class TestVersionOrder(unittest.TestCase):
    """판이 두 자리가 되어도 번호가 가장 큰 판을 기준으로 삼는다."""
    V9 = {"10_COMPANY_STATE_v9.md": "## 1. 절\n", "11_DECISION_LOG_v9.md": "| D-001 | 결정 |\n"}
    V10 = {"10_COMPANY_STATE_v10.md": "## 1. 절\n## 16. 새 절\n",
           "11_DECISION_LOG_v10.md": "| D-001 | 결정 |\n| D-002 | 결정 |\n"}

    def run_with(self, script, line):
        old = dict(BASE)
        BASE.update({**self.V9, **self.V10})
        try:
            return run(script, {"01_README.md": line + "\n"})
        finally:
            BASE.clear()
            BASE.update(old)

    def test_xref_uses_v10(self):
        self.assertRegex(self.run_with("xref.py", "D-002, 정본 16절"), r"(?m)^문제 0$")

    def test_sec_uses_v10(self):
        self.assertRegex(self.run_with("sec.py", "정본 16절"), r"절 참조 1 없음 0 ")


if __name__ == "__main__":
    unittest.main()
