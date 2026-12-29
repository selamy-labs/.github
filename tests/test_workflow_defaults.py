"""Regression checks for shared workflow resource defaults."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SECRET_SCAN = ROOT / ".github" / "workflows" / "secret-scan.yml"
README = ROOT / "README.md"


def input_block(text: str, name: str) -> list[str]:
    lines = text.splitlines()
    start = lines.index(f"      {name}:")
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("      ") and not line.startswith("        "):
            break
        block.append(line)
    return block


def test_secret_scan_defaults_to_speedforge_lite() -> None:
    block = input_block(SECRET_SCAN.read_text(encoding="utf-8"), "runner")

    assert "        default: speedforge-lite" in block
    assert "        default: speedforge" not in block


def test_readme_makes_the_lite_routing_explicit() -> None:
    readme = README.read_text(encoding="utf-8")

    assert "uses: selamy-labs/.github/.github/workflows/secret-scan.yml@main" in readme
    assert "runner: speedforge-lite" in readme


if __name__ == "__main__":
    import unittest

    import test_ci_resource_monitor

    test_secret_scan_defaults_to_speedforge_lite()
    test_readme_makes_the_lite_routing_explicit()
    print("workflow default policy tests passed")
    unittest.main(module=test_ci_resource_monitor)
