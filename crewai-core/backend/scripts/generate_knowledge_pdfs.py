"""Generate the sample technical PDF guides used as knowledge by the Technical crew.

    python scripts/generate_knowledge_pdfs.py

Replace the generated files in `knowledge/` with your real guides whenever you
want; keep the same file names or update them in technical_crew.py.
"""

from pathlib import Path

from fpdf import FPDF

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"

GUIDES = {
    "lms_platform_guide.pdf": (
        "LMS Platform Guide - Technical Support Tier 1",
        [
            ("1. Platform architecture", [
                "The academy LMS is a web application (Django) served behind an Nginx load balancer.",
                "All course data (users, enrollments, progress, grades, certificates, payments) is stored "
                "in a PostgreSQL 16 database with a read replica for reports.",
                "Course videos are stored in object storage and delivered through a CDN using HLS streaming.",
                "Authentication uses email + password with optional SSO; sessions expire after 14 days.",
            ]),
            ("2. Routing rules for Tier 1", [
                "Route to the DATABASE specialist: lost or reset course progress, missing certificate, wrong "
                "grade or quiz score, enrollment not visible after payment, duplicate accounts, account data "
                "not saved, very slow dashboard or reports, error messages mentioning 'database', 'query' or "
                "'500 Internal Server Error' on data pages.",
                "Route to the NETWORK specialist: site not loading, ERR_CONNECTION_TIMED_OUT, "
                "ERR_NAME_NOT_RESOLVED, SSL/certificate warnings, video buffering or stuck at loading, "
                "upload of assignments failing, problems that appear only on a specific ISP, VPN or office network.",
                "If the issue is unclear, ask for: browser and version, device, exact error message, time of "
                "the incident and a screenshot.",
            ]),
            ("3. First checks before routing", [
                "Confirm the student's account email and the course name.",
                "Check the status page (status.academy.example) for ongoing incidents.",
                "Ask the student to log out, clear the browser cache and log in again.",
                "Never ask the student for their password.",
            ]),
            ("4. Service levels", [
                "Critical (platform down, exam in progress): response within 1 hour.",
                "High (cannot access a paid course): response within 4 hours.",
                "Normal: response within 1 working day.",
            ]),
        ],
    ),
    "database_troubleshooting_guide.pdf": (
        "Database Troubleshooting Guide - LMS PostgreSQL",
        [
            ("DB-01 Lost or reset course progress", [
                "Cause: progress events are written asynchronously; if the student watched lessons on several "
                "devices at once or the session expired, the events may be rejected.",
                "Procedure: 1) Look up the user_id by email. 2) Query lesson_progress for the user and course. "
                "3) If events exist in progress_event_log but not in lesson_progress, run the "
                "'rebuild_progress' maintenance job for that user and course. 4) Ask the student to reload the "
                "course page after 10 minutes.",
                "If no events exist at all, restore from the nightly backup (see DB-05) with approval of the DBA lead.",
            ]),
            ("DB-02 Missing certificate", [
                "Certificates are generated only when progress = 100% and the final quiz score >= 70.",
                "Procedure: 1) Verify progress and final quiz score. 2) If both conditions are met but no row "
                "exists in certificates, run 'issue_certificate' for the user and course. 3) If progress is not "
                "100% because of DB-01, solve DB-01 first.",
                "Certificates can take up to 30 minutes to appear in the profile after issuing.",
            ]),
            ("DB-03 Enrollment not visible after payment", [
                "Cause: payment gateway callback failed, so the enrollment row was not created.",
                "Procedure: 1) Check payments table for the transaction id. 2) If status = 'paid' and no "
                "enrollment exists, run 'sync_enrollment'. 3) If status = 'pending' for more than 1 hour, "
                "escalate to the finance team. Never create enrollments manually with SQL INSERT.",
            ]),
            ("DB-04 Wrong grade or quiz score", [
                "Procedure: 1) Compare quiz_attempts with the answer key version. 2) If the answer key was "
                "updated after the attempt, run 'regrade_attempts' for the quiz. 3) Inform the instructor of "
                "any manual change.",
            ]),
            ("DB-05 Backup and restore policy", [
                "Full backups run nightly at 02:00 UTC and are kept for 30 days; WAL archiving allows "
                "point-in-time recovery for the last 7 days.",
                "Single-user restores are done into a staging database and copied back with the "
                "'restore_user_data' script. Production-wide restores need CTO approval.",
            ]),
            ("DB-06 Slow pages and 500 errors", [
                "Check pg_stat_activity for long-running queries (> 30 s) and locks.",
                "Dashboards and reports must use the read replica; if replication lag > 5 minutes, report "
                "data may look outdated - tell the student it will refresh automatically.",
                "Repeated 500 errors on data pages must be reported to on-call engineering with the request id.",
            ]),
        ],
    ),
    "network_troubleshooting_guide.pdf": (
        "Network Troubleshooting Guide - LMS, CDN and Streaming",
        [
            ("NET-01 Site does not load / timeout", [
                "Check the status page and the load balancer health dashboard first.",
                "Student steps: 1) Try another browser or incognito mode. 2) Try mobile data instead of the "
                "current network. 3) Disable VPN or proxy. 4) Flush DNS (Windows: ipconfig /flushdns, "
                "macOS: sudo dscacheutil -flushcache). 5) Change DNS to 1.1.1.1 or 8.8.8.8.",
                "If the problem happens only on one ISP, collect traceroute output (tracert academy.example) "
                "and escalate to the network team.",
            ]),
            ("NET-02 Video buffering or stuck loading", [
                "Videos use adaptive HLS streaming; the player lowers quality automatically on slow connections.",
                "Student steps: 1) Manually set quality to 480p from the player settings. 2) Close other "
                "downloads/streams. 3) Disable browser extensions such as ad blockers that may block the CDN "
                "domain cdn.academy.example. 4) Test speed: at least 5 Mbps is required for 720p.",
                "Internal: check CDN edge errors for the student's region; purge the cache of the video if "
                "segments return 403 or 404.",
                "Downloaded offline videos in the mobile app are available as a temporary workaround.",
            ]),
            ("NET-03 SSL / certificate warnings", [
                "Ask the student to check the device date and time - wrong clock is the most common cause.",
                "Corporate networks with SSL inspection may break the certificate chain; ask to try another network.",
                "Never tell students to ignore certificate warnings.",
            ]),
            ("NET-04 Assignment upload fails", [
                "Maximum upload size is 200 MB; uploads time out after 10 minutes.",
                "Student steps: compress files into a ZIP, use a wired or stable connection, avoid VPN.",
                "Internal: check Nginx error log for 413 (too large) or 504 (timeout) for the request id.",
            ]),
            ("NET-05 Firewall, VPN and restricted networks", [
                "Required domains: academy.example, cdn.academy.example, api.academy.example (HTTPS port 443).",
                "Students on university or office networks should ask their IT department to allow these domains.",
                "Some VPN exit nodes are rate-limited by the CDN; switching server location usually helps.",
            ]),
        ],
    ),
}


class GuidePDF(FPDF):
    def __init__(self, title: str):
        super().__init__()
        self.guide_title = title
        self.set_auto_page_break(auto=True, margin=15)

    def header(self):
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(120)
        self.cell(0, 8, self.guide_title, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 8, f"Page {self.page_no()}", align="C")


def build(filename: str, title: str, sections) -> Path:
    pdf = GuidePDF(title)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    for heading, paragraphs in sections:
        pdf.set_font("Helvetica", "B", 12)
        pdf.multi_cell(0, 8, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        for paragraph in paragraphs:
            pdf.multi_cell(0, 6, paragraph, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        pdf.ln(3)

    path = KNOWLEDGE_DIR / filename
    pdf.output(str(path))
    return path


if __name__ == "__main__":
    KNOWLEDGE_DIR.mkdir(exist_ok=True)
    for name, (title, sections) in GUIDES.items():
        print("created", build(name, title, sections))
