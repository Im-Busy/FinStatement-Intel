"""Check the self-contained HTML report and its source links."""

import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from project_paths import EVIDENCE_DIR, OUTPUT_DIR, PROJECT_ROOT


class ReportParser(HTMLParser):
    """Collect report structure and resource URLs without executing the page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []
        self.sources = set()
        self.resource_urls = []
        self.scripts = 0
        self.styles = []
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "img":
            self.images.append(attributes.get("src", ""))
        elif tag == "script":
            self.scripts += 1
            if attributes.get("src"):
                self.resource_urls.append(attributes["src"])
        elif tag == "link" and attributes.get("href"):
            if "stylesheet" in attributes.get("rel", "").split():
                self.resource_urls.append(attributes["href"])
        elif tag == "a" and attributes.get("href"):
            self.sources.add(attributes["href"])
        elif tag == "style":
            self._in_style = True

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.styles.append(data)


def verify_html(output_dir: Path, evidence_dir: Path | None = None) -> dict:
    html_path = output_dir / "financial_analysis_2023_2025.html"
    parser = ReportParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    sources = json.loads((PROJECT_ROOT / "sources.json").read_text(encoding="utf-8"))
    expected_sources = {source["url"] for source in sources}
    external_css = re.findall(
        r"(?:@import\s+url\(|url\()\s*[\"']?(https?:)?//",
        "\n".join(parser.styles),
        flags=re.IGNORECASE,
    )
    report = {
        "html": str(html_path),
        "embedded_png_charts": sum(image.startswith("data:image/png;base64,") for image in parser.images),
        "image_count": len(parser.images),
        "source_links": len(expected_sources & parser.sources),
        "missing_sources": sorted(expected_sources - parser.sources),
        "script_elements": parser.scripts,
        "external_resources": parser.resource_urls,
        "external_css_resources": external_css,
    }
    if report["image_count"] != 2 or report["embedded_png_charts"] != 2:
        raise ValueError("Expected exactly two embedded PNG charts.")
    if report["missing_sources"]:
        raise ValueError("The HTML report is missing one or more SEC filing links.")
    if report["script_elements"] or report["external_resources"] or external_css:
        raise ValueError("The HTML report must not execute scripts or request remote assets.")
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "html-verification.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8",
        )
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args(argv)
    print(json.dumps(verify_html(args.output_dir, args.evidence_dir), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
