# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Report generation regressions: empty impact templates and PPTX output dirs."""
from pathlib import Path

from core.issues import count_actionable_issues
from modules.report_generator import SEOReportGenerator
from modules.report_translations import get_impact_template, get_translation


def make_results(issues):
    return {
        'scan': {'id': 1, 'url': 'https://example.com',
                 'timestamp': '2026-08-23 12:00:00', 'total_pages': 3,
                 'total_issues': count_actionable_issues(issues)},
        'issues': issues,
        'seo_grade': {'grade': 'B', 'score': 85, 'issues_per_page': 1.5},
        'resource_analysis': {'html_pages': 3, 'css_files': 1, 'js_files': 2,
                              'images': 4, 'other_resources': 0,
                              'total_resources': 10},
    }


def test_impact_fallback_never_repeats_the_label():
    for lang in ('en', 'es'):
        label = get_translation(lang, 'impact_on_google')
        for issue_type in ('meta_robots_noindex', 'spa_detected',
                           'broken_resource', 'canonical_invalid_href',
                           'empty_h1', 'brand_new_type'):
            assert get_impact_template(lang, issue_type)['impact'] != label


def test_pptx_creates_nested_output_directories(tmp_path):
    output = tmp_path / 'reports' / 'q1' / 'report.pptx'
    path = SEOReportGenerator().generate_report(make_results([]), str(output), 'en')
    assert Path(path).is_file()
