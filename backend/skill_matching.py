"""Conservative, versioned matching vocabulary; no model or similarity scoring.

Approved job-related skill labels may be outside the alias table. Aliases are
equivalences only, not related capabilities, prerequisites or seniority.
"""
import re
from unicodedata import normalize


def normalized_text(text: str) -> str:
    return " ".join(normalize("NFKC", text).casefold().split())


# Illustrative, deliberately small equivalence groups. Changes to this table
# or matching rules require a new scorer version.
ALIAS_GROUPS = (
    ("JavaScript", "JS"),
    ("TypeScript", "TS"),
    ("Node.js", "NodeJS"),
    ("React", "React.js", "ReactJS"),
    ("Vue.js", "VueJS"),
    ("PostgreSQL", "Postgres"),
    ("Kubernetes", "K8s"),
    ("Amazon Web Services", "AWS"),
    ("Google Cloud Platform", "GCP"),
    ("Power BI", "Microsoft Power BI", "PowerBI"),
    ("Microsoft Excel", "MS Excel", "Excel"),
    ("Adobe Photoshop", "Photoshop"),
    ("Adobe Illustrator", "Illustrator"),
)
ALIASES = {
    normalized_text(alias): normalized_text(group[0])
    for group in ALIAS_GROUPS for alias in group
}
ALIASES_BY_KEY = {
    normalized_text(group[0]): tuple(normalized_text(alias) for alias in group)
    for group in ALIAS_GROUPS
}

# A guard against obvious non-skill/personal criteria, not a comprehensive
# fairness classifier. Recruiters must still review every criterion.
PERSONAL_ATTRIBUTES = re.compile(
    r"\b(?:age|date of birth|birthdate|birthday|gender|sex|male|female|"
    r"nationality|citizenship|ethnicity|ethnic background|religion|marital status|"
    r"pregnan\w*|disability status|(?:university|college|school) attended|"
    r"(?:candidate|applicant|given|first|last|full) name|young|old age)\b"
)
PERSONAL_LABELS = {"name", "race", "photo", "photograph", "university", "school", "college", "disability"}
INSTITUTION_LABEL = re.compile(r"^(?:university|college) of\b|\b(?:university|college|school)$")
UNCERTAIN_LABELS = re.compile(
    r"\?|\b(?:no(?![- ]code\b)|not|never|without|lack(?:s|ing)?|unfamiliar|"
    r"currently learning|still learning|learning to|beginner|aspiring|interested in|willing to learn|"
    r"limited (?:experience|knowledge)|exposure only|only exposure|currently studying|"
    r"heard of|aware of|planning to learn|might|maybe|possibly|unsure|none|"
    r"yet to|haven['’]t|hasn['’]t|don['’]t|doesn['’]t)\b"
)
LIST_SEPARATOR = re.compile(r"[,;|•]")

SKILL_HEADING = re.compile(
    r"^(?:(?:(?:technical|professional|core|relevant|key|soft|hard|programming) )?skills"
    r"|programming languages"
    r"|(?:core |technical )?competencies|tools (?:and|&) technologies"
    r"|technologies (?:and|&) frameworks|technical expertise)\s*(?::\s*|$)"
)
SKILL_GROUP_LABELS = {
    normalized_text(label) for label in (
        "languages", "tech stack", "programming & development", "data science & ai",
        "cloud & mlops", "management & operations", "communication & collaboration",
    )
}
SKILL_VALUE_PREFIXES = {
    normalized_text(label) for label in (
        "languages", "programming languages", "technologies", "tools", "frameworks",
        "libraries", "databases", "database systems", "languages & frameworks",
        "tools & libraries", "core skills", "frameworks & tools", "applications",
        "platforms", "practices", "proficient", "experience",
    )
}
SKILL_AND_PREFIXES = {normalized_text("proficient"), normalized_text("experience")}
SKILL_COLUMN_SEPARATOR = re.compile(r"\t+| {2,}")
OTHER_SECTION = re.compile(
    r"(?:summary|profile|about me|work history|employment(?: history)?|"
    r"(?:work |professional |relevant )?experience|(?:selected |personal )?projects|"
    r"education|qualifications|certifications|training|achievements|awards|"
    r"interests|hobbies|references|publications|volunteering)"
)


def canonical_skill_key(text: str) -> str:
    label = normalized_text(text)
    return ALIASES.get(label, label)


def valid_skill_label(text: str) -> bool:
    label = normalized_text(text)
    return (
        0 < len(label) <= 80
        and any(character.isalnum() for character in label)
        and not LIST_SEPARATOR.search(label)
        and label not in PERSONAL_LABELS
        and not PERSONAL_ATTRIBUTES.search(label)
        and not INSTITUTION_LABEL.search(label)
        and not UNCERTAIN_LABELS.search(label)
    )


def recorded_skill_labels(text: str) -> list[str]:
    """Read complete skill labels and discard the whole list if ambiguous."""
    labels = [label.strip() for label in LIST_SEPARATOR.split(normalized_text(text))]
    return labels if all(valid_skill_label(label) for label in labels) else []


def recorded_skill_keys(text: str) -> list[str]:
    return list(dict.fromkeys(canonical_skill_key(label) for label in recorded_skill_labels(text)))


def uncertain_skill_statement(text: str) -> bool:
    return UNCERTAIN_LABELS.search(normalized_text(text)) is not None


SKILL_TABLE_HEADER = re.compile(
    r"^(?:skill|technology|tool|framework)s?\s*\|\s*(?:level|rating|proficiency|experience)\b"
)


def is_skill_heading(text: str) -> bool:
    return SKILL_HEADING.match(normalized_text(text)) is not None


def _clean_skill_cell(cell: str) -> str:
    text = normalized_text(cell)
    return re.sub(r"^(?:[•●▪◦‣*–—-]\s*|\d+[.)]\s+)", "", text)


def _skill_cell_labels(cell: str) -> set[str]:
    text = _clean_skill_cell(cell)
    if not text or text in SKILL_GROUP_LABELS:
        return set()

    combined_language_field = re.match(
        r"^languages?\s+(?=(?:proficient|experience):)(.*)$", text
    )
    if combined_language_field:
        text = combined_language_field.group(1)

    tech_stack_value = re.match(r"^tech stack\s+(.+)$", text)
    if tech_stack_value:
        text = tech_stack_value.group(1)

    if ":" in text:
        prefix, value = text.split(":", 1)
        prefix = normalized_text(prefix)
        if not value.strip():
            return set()
        if prefix not in SKILL_VALUE_PREFIXES:
            return set()
        if prefix in SKILL_AND_PREFIXES:
            value = re.sub(r"\s+\band\b\s+", ", ", value, flags=re.IGNORECASE)
        text = value

    return set(recorded_skill_labels(text))


def explicit_skill_labels(page: str) -> set[str]:
    """Find complete labels under skills headings, including labeled columns."""
    labels = set()
    in_skills = False
    for source_line in page.splitlines():
        line = normalized_text(source_line)
        if not line or SKILL_TABLE_HEADER.match(line):
            in_skills = False
            continue

        cells = SKILL_COLUMN_SEPARATOR.split(source_line.strip())
        normalized_cells = [normalized_text(cell) for cell in cells]
        # A row crossing into another section is ambiguous; don't credit either
        # column as a skill list.
        if any(OTHER_SECTION.fullmatch(cell) for cell in normalized_cells):
            in_skills = False
            continue

        heading = SKILL_HEADING.match(line)
        if heading:
            in_skills = True
            cells = [line[heading.end():]]
        elif not in_skills:
            continue

        if in_skills:
            for cell in cells:
                clean_cell = _clean_skill_cell(cell)
                if ":" not in clean_cell:
                    continue
                prefix = normalized_text(clean_cell.split(":", 1)[0])
                if prefix not in SKILL_GROUP_LABELS and prefix not in SKILL_VALUE_PREFIXES:
                    in_skills = False
                    break
        if not in_skills:
            continue

        for cell in cells:
            labels.update(_skill_cell_labels(cell))
    return labels


def mentions_skill(text: str, key: str) -> bool:
    """Find a literal skill/alias mention for human review only.

    The caller must never interpret a mention as skill proficiency or
    positive evidence: it may be negated, historical or ambiguous.
    """
    normalized = normalized_text(text)
    suffix = r"(?!\s+native\b)" if key == "react" else ""
    return any(
        re.search(
            rf"(?<![\w+#])(?<!\w[./-]){re.escape(alias)}(?![\w+#]|[./-]\w){suffix}",
            normalized,
        )
        for alias in ALIASES_BY_KEY.get(key, (key,))
    )
