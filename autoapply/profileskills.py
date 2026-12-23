"""The three skills lists in config/profile.md, and what they allow.

One resume plan put Linux under "do not add" while the profile lists it as solid
and the posting asks for it. The model proposes that list; the profile
decides.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


def _norm(term: str) -> str:
    t = re.sub(r"\s+", " ", term.strip().strip(".*").lower())
    return t[:-1] if t.endswith("s") and not t.endswith(("ss", "aws")) else t


@dataclass
class ProfileSkills:
    solid: List[str] = field(default_factory=list)
    not_solid: List[str] = field(default_factory=list)      # weak and absent

    def is_solid(self, term: str) -> bool:
        return (_norm(term) in {_norm(s) for s in self.solid}
                and _norm(term) not in {_norm(s) for s in self.not_solid})


def _section(profile: str, heading: str) -> str:
    m = re.search(r"^##\s+" + heading + r".*?\n(.*?)(?=^##\s|\Z)", profile,
                  re.S | re.M | re.I)
    return m.group(1) if m else ""


def _terms(text: str) -> List[str]:
    out = []
    for para in re.split(r"\n\s*\n", text):
        # "AWS, ... and IAM became claimable after the deployment."
        para = re.split(r"\s+became\s+", re.sub(r"\s+", " ", para))[0]
        for part in re.split(r",|\s+and\s+", para):
            part = part.strip().strip(".")
            if part:
                out.append(part)
    return out


def read(profile: str) -> ProfileSkills:
    weak = [t.strip() for bold in
            re.findall(r"\*\*(.+?)\*\*", _section(profile, "Skills . weak"))
            for t in bold.split("/")]
    return ProfileSkills(_terms(_section(profile, "Skills . solid")),
                         weak + _terms(_section(profile, "Absent")))


def clean_do_not_add(terms: List[str], skills: ProfileSkills) -> List[str]:
    return [t for t in terms if not skills.is_solid(t)]


# Which line of his resume each solid skill belongs on. A solid skill that is
# not here is never added.
LINES: Dict[str, Tuple[str, ...]] = {
    "Languages": ("Python", "C++"),
    "Machine Learning": ("PyTorch", "XGBoost", "scikit-learn", "CNNs",
                         "Attention Mechanisms", "NumPy", "Pandas",
                         "Feature Engineering",
                         "Data Validation", "Data Pipelines",
                         "Dataset Curation", "Experimental Design",
                         "Ablation Studies"),
    "LLMs and Retrieval": ("LLMs", "RAG", "Agentic Workflows", "Tool Calling",
                           "Vector Search", "Embeddings", "Prompt Engineering",
                           "LLM Evaluation", "LLM-as-judge", "ChromaDB",
                           "OpenAI API"),
    "Engineering": ("Docker", "Docker Compose", "GitHub Actions", "CI/CD",
                    "Git", "Linux", "REST APIs", "Integration Testing",
                    "Robot Framework", "AWS", "Amazon ECR", "Amazon ECS",
                    "AWS Fargate", "AWS Secrets Manager", "IAM"),
}


def names(term: str, text: str) -> bool:
    """Is this skill in the text, as its own word?"""
    base = term[:-1] if term.endswith("s") and not term.endswith("AWS") \
        and len(term) > 3 else term
    flags = 0 if len(term) <= 3 else re.I        # "Git", "RAG", "IAM", "AWS"
    return bool(re.search(r"(?<![\w])" + re.escape(base)
                          + r"(?:s)?(?![\w+#])", text or "", flags))


def to_add(posting_text: str, resume_text: str, skills: ProfileSkills
           ) -> Dict[str, List[str]]:
    """Solid skills the posting names and the resume does not, by line."""
    out: Dict[str, List[str]] = {}
    for label, terms in LINES.items():
        for term in terms:
            if (skills.is_solid(term) and names(term, posting_text)
                    and not names(term, resume_text)):
                out.setdefault(label, []).append(term)
    return out
