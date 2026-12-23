"""Made-up tracker rows in the shapes that stress the matcher.

Several ATS URL styles, a company with two rows, a legal suffix, old and
recent dates, and an "Open" row.
"""

from autoapply.models import TrackerRow

# status, company, position, url, applied_on
RAW = [
    ("Applied", "Hooli", "Applied Machine Learning Scientist (Remote)",
     "https://job-boards.greenhouse.io/hooli/jobs/1000000001?gh_src=aaaa", "16-Jun-26"),
    ("Applied", "Hooli", "Machine Learning Engineer (Remote)",
     "https://job-boards.greenhouse.io/hooli/jobs/1000000002?gh_src=bbbb", "3-Apr-26"),
    ("Applied", "Initrode", "AI Application QA Specialist",
     "https://xxxx.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_2001/job/10001/?keyword=ai", "26-Jun-26"),
    ("Applied", "Vandelay", "AI/ML Developer, IT",
     "https://vandelay.wd10.myworkdayjobs.com/en-US/VI/job/Vancouver-BC/AI-ML-Developer--IT_JR100001-1?source=LinkedIn", "13-Jul-26"),
    ("Applied", "Globex", "Machine Learning Scientist",
     "https://globex.avature.net/en_US/careers/JobDetail/Machine-Learning-Scientist/100001", "25-Mar-26"),
    ("Applied", "Umbrella", "AI Developer (LLM & Agentic Systems)",
     "https://yyyy.fa.ca3.oraclecloud.com/hcmUI/CandidateExperience/fr-CA/sites/CX_2001/job/10002?utm_medium=jobshare", "4-May-26"),
    ("Applied", "Acme", "Machine Learning Engineer II (Fraud)",
     "https://job-boards.greenhouse.io/acme/jobs/1000000003?gh_src=cccc", "27-Apr-26"),
    ("Applied", "Wonka", "Machine Learning Engineer, New Grad (Remote)",
     "https://jobs.ashbyhq.com/wonka/00000000-0000-4000-8000-000000000001?utm_source=dddd", "26-Oct-26"),
    ("Applied", "Tyrell", "Junior Software Developer",
     "https://job-boards.greenhouse.io/tyrell/jobs/1000004", "23-Nov-26"),
    ("Applied", "Wayne, Inc.", "Machine Learning Engineer",
     "https://jobs.ashbyhq.com/WayneInc/00000000-0000-4000-8000-000000000002?departmentId=0&utm_source=eeee", "24-Mar-26"),
    # "Open" is not a closed outcome: a posting matching this must NOT be suppressed.
    ("Open", "Cyberdyne", "Senior Software Developer - Artificial Intelligence",
     "https://grnh.se/000000us", ""),
]


def tracker_rows():
    return [
        TrackerRow(status=s, company=c, position=p, url=u, applied_on=d, row_number=i + 2)
        for i, (s, c, p, u, d) in enumerate(RAW)
    ]
