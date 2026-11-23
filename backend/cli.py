# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import asyncio
import json
import click
from core.issues import count_actionable_issues
from core.net_guard import NetworkGuard
from core.pipeline import run_scan_pipeline
from core.url_utils import is_local, validate_url
from core.user_agents import resolve_user_agent
from database import Database
from modules.report_generator import SEOReportGenerator
from modules.pdf_report_generator import SEOReportPDFGenerator


@click.command()
@click.option('--url', required=True, help='Target URL to scan')
@click.option('--max-pages', default=None, type=click.IntRange(min=1),
              help='Maximum number of pages to crawl (default: no limit — the whole site is crawled; no hard cap on larger values)')
@click.option('--user-agent', 'user_agent', default=None,
              help='User-Agent the crawl identifies as: a profile (seo-prism [default], googlebot, chrome) or a custom UA string')
@click.option('--ignore-robots', 'ignore_robots_flag', is_flag=True,
              help='Ignore robots.txt even for remote URLs (local URLs are always scanned without robots.txt)')
@click.option('--json', 'as_json', is_flag=True, help='Print complete scan results as JSON to stdout (progress messages go to stderr)')
@click.option('--generate-report', is_flag=True, help='Generate professional SEO report (PDF by default, PowerPoint optional)')
@click.option('--report-format', 'report_format', default='pdf', type=click.Choice(['pdf', 'pptx']), help='Report format: pdf (default, complete and print-ready) or pptx (editable)')
@click.option('--lang', default='en', type=click.Choice(['en', 'es']), help='Report language (en or es)')
@click.option('--output', default=None, help='Output file path for the report (default: seo_report.pdf or seo_report.pptx per format)')
@click.option('--brand-name', default='SEO Prism', show_default=True,
              help='Brand name shown on the report cover, headers and footers (white-label, free for everyone)')
@click.option('--brand-color', default=None,
              help="Brand accent color as hex (e.g. '#9333EA'); malformed values fall back to the default palette")
@click.option('--brand-logo', default=None,
              help='Path to a logo image embedded on the report cover (ignored when the file does not exist)')
def scan(url: str, max_pages: "int | None", user_agent: "str | None",
         ignore_robots_flag: bool, as_json: bool,
         generate_report: bool, report_format: str, lang: str, output: str,
         brand_name: str, brand_color: str, brand_logo: str):
    """
    Scan a website for SEO issues.

    Example:
        poetry run scan --url http://localhost:3000
        poetry run scan --url https://example.com --max-pages 50
        poetry run scan --url https://example.com --ignore-robots
        poetry run scan --url https://example.com --json > results.json
        poetry run scan --url https://example.com --generate-report --brand-name "Acme" --brand-color "#9333EA" --brand-logo acme.png
    """
    # In --json mode every human-readable message goes to stderr so that
    # stdout carries ONLY the machine-readable JSON payload.
    if as_json:
        def echo(message=None, err=False):
            click.echo(message, err=True)
    else:
        def echo(message=None, err=False):
            click.echo(message, err=err)

    def fail(message: str) -> None:
        # --json mode keeps stdout machine-readable: exactly one error object.
        if as_json:
            click.echo(json.dumps({'error': message}))
        echo(f"❌ {message}", err=True)
        raise click.exceptions.Exit(1)

    def emit_report(results: dict) -> str:
        """Generate the requested report or fail(); returns its path."""
        report_output = output or (
            'seo_report.pdf' if report_format == 'pdf' else 'seo_report.pptx')

        echo()
        echo(f"📊 Generating {lang.upper()} professional report ({report_format.upper()})...")

        try:
            # One single-typed generator variable per branch so the
            # static call graph keeps the scan -> generate_report edge.
            if report_format == 'pdf':
                pdf_generator = SEOReportPDFGenerator(
                    brand_name=brand_name, brand_color=brand_color,
                    brand_logo_path=brand_logo)
                report_path = pdf_generator.generate_report(results, report_output, lang)
            else:
                pptx_generator = SEOReportGenerator(
                    brand_name=brand_name, brand_color=brand_color,
                    brand_logo_path=brand_logo)
                report_path = pptx_generator.generate_report(results, report_output, lang)
            echo(f"✅ Report generated: {report_path}")
            if report_format == 'pptx':
                echo(f"💡 You can now edit the report in PowerPoint and export to PDF when ready.")
            return report_path
        except Exception as e:
            # The user asked for a report and did not get one: that is
            # a command failure, not a warning — exit non-zero.
            fail(f"Error generating report: {e}")

    if not validate_url(url):
        fail(f"Invalid URL: {url}")

    try:
        resolve_user_agent(user_agent)
    except ValueError as e:
        fail(f"Invalid --user-agent: {e}")

    is_local_url = is_local(url)
    ignore_robots = is_local_url or ignore_robots_flag

    if ignore_robots_flag:
        echo("🚧 Ignoring robots.txt (--ignore-robots)")
    elif is_local_url:
        echo("✅ Scanning local URL (robots.txt ignored by default)")
    else:
        echo("⚠️  Scanning remote URL (respecting robots.txt)")

    echo(f"🔍 Starting scan of: {url}")

    try:
        results = asyncio.run(run_scan(url, max_pages, ignore_robots,
                                       user_agent))

        robots_skipped = results.get('robots_skipped', 0)
        if robots_skipped:
            echo(f"🤖 robots.txt: skipped {robots_skipped} URL(s) it disallows")

        crawl_status = (results.get('scan') or {}).get('crawl_status') or {}
        if crawl_status.get('complete') is False:
            hosts = ', '.join(crawl_status.get('rate_limited_hosts') or [])
            echo(f"⚠️  Crawl incomplete: {hosts or 'a host'} kept rate-"
                 f"limiting the crawler (HTTP 429) and was cut off; "
                 f"{crawl_status.get('unvisited_urls', 0)} URL(s) were "
                 f"left unvisited. Try again later or pass a different "
                 f"--user-agent.", err=True)

        if as_json:
            # stdout must carry exactly one JSON document: when a report
            # was requested it is generated BEFORE the success payload is
            # printed, so a generation failure leaves fail()'s error
            # object as the only document instead of a success payload
            # followed by an error one.
            report_path = emit_report(results) if generate_report else None
            payload = {
                'scan': results.get('scan', {}),
                'issues': results.get('issues', []),
                'seo_grade': results.get('seo_grade', {}),
                'resource_analysis': results.get('resource_analysis', {}),
            }
            if report_path:
                payload['report_path'] = report_path
            click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            display_results(results)
            if generate_report:
                emit_report(results)

    except click.exceptions.Exit:
        # fail() signals fatal errors via click Exit, which subclasses
        # Exception. Re-raise it untouched so the outer handler does not
        # recapture it and emit a second error line/object.
        raise
    except Exception as e:
        fail(f"Error during scan: {e}")


async def run_scan(url: str, max_pages: "int | None", ignore_robots: bool,
                   user_agent: "str | None" = None) -> dict:
    """
    Execute the scan asynchronously.

    Args:
        url: Target URL
        max_pages: Maximum pages to crawl, or None for no limit
        ignore_robots: Whether to ignore robots.txt
        user_agent: --user-agent option value (profile or custom string)

    Returns:
        Scan results dictionary
    """
    guard = NetworkGuard.from_env()
    await guard.check_url(url)

    db = Database()
    try:
        pipeline_results = await run_scan_pipeline(
            db, url, max_pages, ignore_robots, guard=guard,
            user_agent=user_agent)

        results = db.get_scan_results(pipeline_results['scan_id'])
        results['seo_grade'] = pipeline_results['seo_grade']
        results['resource_analysis'] = pipeline_results['resource_analysis']
        results['robots_skipped'] = pipeline_results.get('robots_skipped', 0)
        return results
    finally:
        db.close()


# Ordered display categories: (section title, exact issue types, issue type prefixes).
# Every issue_type that does not match any category is shown under "Other Issues",
# so no failure is ever hidden.
_ISSUE_CATEGORIES = [
    ('🔗 Broken Links & Resources:',
     ('broken_link', 'broken_image', 'broken_script', 'broken_stylesheet'),
     ()),
    ('🚦 Crawl & Response Codes:',
     ('crawl_rate_limited', 'internal_redirect', 'blocked_by_robots',
      'insecure_http_link'),
     ()),
    ('📝 Missing Titles:',
     ('missing_title',),
     ()),
    ('📄 Missing Descriptions:',
     ('missing_description',),
     ()),
    ('📏 Meta Length Issues:',
     ('title_too_long', 'title_too_short', 'meta_description_too_long', 'meta_description_too_short'),
     ()),
    ('📋 Duplicate Content:',
     ('duplicate_title', 'duplicate_description'),
     ()),
    ('🖼️  Images Without Alt Text:',
     ('missing_alt_tag', 'missing_alt_text', 'short_alt_text'),
     ()),
    ('🏷️  H1 Header Issues:',
     ('missing_h1', 'multiple_h1_same_page', 'duplicate_h1'),
     ()),
    ('📐 Invalid Header Hierarchy:',
     ('invalid_header_hierarchy',),
     ()),
    ('🤖 Meta Robots Issues:',
     ('meta_robots_noindex', 'meta_robots_nofollow', 'meta_robots_noarchive',
      'meta_robots_nosnippet', 'meta_robots_noimageindex', 'meta_robots_notranslate',
      'meta_robots_unavailable_after'),
     ('meta_robots_',)),
    ('🌍 Hreflang Issues:',
     ('hreflang_invalid_code', 'hreflang_duplicate_code', 'hreflang_missing_x_default',
      'hreflang_missing_self_reference', 'hreflang_missing_return_link',
      'hreflang_missing_canonical'),
     ('hreflang_',)),
    ('📁 Standard Files Missing:',
     ('missing_robots_txt', 'missing_security_txt', 'missing_sitemap', 'missing_llms_txt'),
     ()),
    ('🔗 Canonical Tag Issues:',
     ('canonical_chain', 'canonical_to_404', 'canonical_unreachable',
      'canonical_to_redirect', 'canonical_url_variation',
      'missing_canonical', 'empty_canonical'),
     ()),
    ('📊 Structured Data Issues:',
     ('missing_structured_data', 'json_ld_invalid_json', 'json_ld_missing_properties',
      'json_ld_missing_type', 'json_ld_short_headline', 'json_ld_unknown_type',
      'microdata_missing_type', 'microdata_unknown_type', 'rdfa_unknown_type'),
     ('json_ld_', 'microdata_', 'rdfa_')),
    ('📄 Thin Content Issues:',
     ('thin_content',),
     ()),
    ('📁 Orphan Pages (no incoming links):',
     ('orphan_page',),
     ()),
]

_STANDARD_FILES_FOUND_TYPES = ('robots_txt_found', 'security_txt_found', 'sitemap_found', 'llms_txt_found')


def _group_issues_by_type(issues: list) -> dict:
    """
    Group a flat issue list into {issue_type: [issues...]} preserving order.

    Args:
        issues: Flat list of issue dictionaries

    Returns:
        Dictionary of issue_type -> list of issues (in original order)
    """
    groups = {}
    for issue in issues:
        groups.setdefault(issue.get('issue_type', 'unknown'), []).append(issue)
    return groups


def _format_issue(issue: dict, show_source: bool = True, show_type: bool = False) -> str:
    """
    Format a single issue as '[issue_type] url (in source_page) - description'.

    Args:
        issue: Issue dictionary
        show_source: Whether to include the source page
        show_type: Whether to prefix the raw issue_type (used for unknown types)

    Returns:
        Formatted issue line
    """
    parts = []
    if show_type:
        parts.append(f"[{issue.get('issue_type', 'unknown')}]")
    parts.append(issue.get('url') or 'N/A')
    if show_source and issue.get('source_page'):
        parts.append(f"(in {issue['source_page']})")
    if issue.get('description'):
        parts.append(f"- {issue['description']}")
    return ' '.join(parts)


def _print_issue_section(title: str, issues: list, show_source: bool = True,
                         show_type: bool = False):
    """
    Print a full issue section: header plus EVERY issue, without truncation.

    Args:
        title: Section title (with emoji)
        issues: Issues belonging to the section
        show_source: Whether to include the source page in each line
        show_type: Whether to prefix each line with the raw issue_type
    """
    click.echo(f"{title} ({len(issues)}):")
    for issue in issues:
        click.echo(f"   • {_format_issue(issue, show_source=show_source, show_type=show_type)}")
    click.echo()


def _print_standard_files_found(issues: list):
    """
    Print the "Standard Files Found" informational section.

    Args:
        issues: Issues whose type is one of *_found
    """
    click.echo(f"📁 Standard Files Found ({len(issues)}):")
    for issue in issues:
        file_name = issue['issue_type'].replace('_found', '').replace('_', '.')
        click.echo(f"   • {file_name}: {issue.get('url', 'N/A')}")
    click.echo()


def display_results(results: dict):
    """
    Display scan results in terminal.

    Every issue found is printed in full (url + source_page + description),
    with no truncation and no "... and N more" summaries. Any issue_type
    without a dedicated section falls through to "Other Issues".

    Args:
        results: Scan results dictionary
    """
    scan = results.get('scan', {})
    issues = results.get('issues', [])
    seo_grade = results.get('seo_grade', {})
    resource_analysis = results.get('resource_analysis', {})

    click.echo()
    click.echo("=" * 60)
    click.echo("📊 SCAN RESULTS")
    click.echo("=" * 60)
    click.echo(f"🌐 URL: {scan.get('url', 'N/A')}")
    click.echo(f"📅 Scan Time: {scan.get('timestamp', 'N/A')}")
    click.echo(f"📄 Pages Analyzed: {scan.get('total_pages', 0)}")
    click.echo(f"⚠️  Total Issues: {scan.get('total_issues', 0)}")
    info_notices = len(issues) - count_actionable_issues(issues)
    if info_notices:
        click.echo(f"ℹ️  Info Notices: {info_notices}")

    if seo_grade:
        grade = seo_grade.get('grade', 'N/A')
        score = seo_grade.get('score', 0)
        grade_color = _get_grade_color_ansi(grade)
        click.echo(f"🎯 SEO Grade: {grade_color}{grade} ({score}%)\033[0m")

    if resource_analysis:
        click.echo()
        click.echo("📦 Resources Found:")
        click.echo(f"   • HTML Pages: {resource_analysis['html_pages']}")
        click.echo(f"   • CSS Files: {resource_analysis['css_files']}")
        click.echo(f"   • JavaScript Files: {resource_analysis['js_files']}")
        click.echo(f"   • Images: {resource_analysis['images']}")
        click.echo(f"   • Other Resources: {resource_analysis['other_resources']}")
        click.echo(f"   • Total Resources: {resource_analysis['total_resources']}")

    click.echo()

    if issues:
        groups = _group_issues_by_type(issues)
        covered_types = set()

        for title, exact_types, prefixes in _ISSUE_CATEGORIES:
            section_issues = []
            for issue_type, type_issues in groups.items():
                if issue_type in exact_types or any(issue_type.startswith(prefix) for prefix in prefixes):
                    section_issues.extend(type_issues)
                    covered_types.add(issue_type)
            if section_issues:
                _print_issue_section(title, section_issues)

        found_standard_files = [
            issue
            for issue_type in _STANDARD_FILES_FOUND_TYPES
            for issue in groups.get(issue_type, [])
        ]
        covered_types.update(_STANDARD_FILES_FOUND_TYPES)
        if found_standard_files:
            _print_standard_files_found(found_standard_files)

        other_issues = [
            issue
            for issue_type, type_issues in groups.items()
            if issue_type not in covered_types
            for issue in type_issues
        ]
        if other_issues:
            _print_issue_section('🧩 Other Issues:', other_issues, show_type=True)
    else:
        click.echo("✅ No issues found!")
        click.echo()

    click.echo("=" * 60)


def main():
    """Entry point for CLI."""
    scan()


def _get_grade_color_ansi(grade: str) -> str:
    """
    Get ANSI color code for grade display in terminal.

    Args:
        grade: Grade letter ('A', 'B', 'C', 'D', 'F')

    Returns:
        ANSI color code
    """
    colors = {
        'A': '\033[92m',  # Green
        'B': '\033[94m',  # Blue
        'C': '\033[93m',  # Yellow
        'D': '\033[95m',  # Orange/Magenta
        'F': '\033[91m'   # Red
    }
    return colors.get(grade, '\033[0m')


if __name__ == '__main__':
    main()
