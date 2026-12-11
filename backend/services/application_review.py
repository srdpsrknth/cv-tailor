"""Read-only application review and deterministic comparisons. No provider calls."""

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import hashlib

from models.profile import resolve_cv_section_order
from services.application_health import PAGE_LIMITS
from services.artifact_provenance import artifact_freshness
from services.profile_store import validate_profile_id


def application_folder(config, profile_id, job_id):
    candidate = validate_profile_id(profile_id)
    expected = (Path(config.store.root) / "outputs").resolve() / candidate
    root = config.store.outputs_dir(candidate).resolve()
    if root != expected:
        raise ValueError(
            "Candidate output directory resolves outside its own namespace."
        )
    if (
        not isinstance(job_id, str)
        or not re.fullmatch(r"[\w.-]+", job_id)
        or job_id in (".", "..")
    ):
        raise ValueError("Invalid application identifier.")
    folder = root / job_id
    if folder.resolve() != folder or not folder.is_dir():
        raise ValueError(
            f"Application {job_id!r} not found for candidate {profile_id!r}."
        )
    return folder


def read_json(folder, name, warnings):
    path = folder / "source" / name
    if not path.exists():
        return {}
    try:
        if (
            not path.resolve().is_relative_to(folder.resolve())
            or path.stat().st_size > 10_000_000
        ):
            raise ValueError("file is outside the application or too large")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        return value
    except (OSError, ValueError) as error:
        warnings.append(f"Could not read {name}: {error}")
        return {}


def read_saved_posting(folder):
    path = folder / "source" / "job_description.txt"
    if not path.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Posting resolves outside the application.")
    if not path.is_file():
        return ""
    if path.stat().st_size > 10_000_000:
        raise ValueError("Saved posting is too large.")
    return path.read_text(encoding="utf-8")


def load_saved_sources(config, profile_id, job_id):
    """Read drafting inputs from the selected application revision."""
    folder = application_folder(config, profile_id, job_id)
    warnings = []
    try:
        posting = read_saved_posting(folder)
    except (OSError, ValueError) as error:
        posting = ""
        warnings.append(f"Could not read the saved posting: {error}")
    return {
        "folder": folder,
        "posting": posting,
        "content": read_json(folder, "content.json", warnings),
        "snapshot": read_json(folder, "profile_snapshot.json", warnings),
        "warnings": warnings,
    }


def text(value):
    if isinstance(value, list):
        return "\n".join(
            str(item) for item in value if isinstance(item, (str, int, float))
        )
    return value if isinstance(value, str) else ""


def compare_cv(snapshot, cv):
    """Compare sections and uniquely named roles/projects; never guess an alignment."""
    changes = []

    def add(section, before, after, kind=None):
        before, after = text(before), text(after)
        if before != after or kind:
            changes.append(
                {
                    "section": section,
                    "before": before,
                    "after": after,
                    "kind": kind
                    or (
                        "Added" if not before else "Omitted" if not after else "Changed"
                    ),
                }
            )

    add("Summary", snapshot.get("summary_base", []), cv.get("summary", []))
    original_skills, final_skills = snapshot.get("skills") or {}, cv.get("skills") or {}
    if isinstance(original_skills, dict) and isinstance(final_skills, dict):
        add(
            "Skills · order and emphasis",
            [f"{k}: {text(v)}" for k, v in original_skills.items()],
            [f"{k}: {text(v)}" for k, v in final_skills.items()],
        )

    def align(before, after, identity, label, compare):
        old, new = defaultdict(list), defaultdict(list)
        for row in before if isinstance(before, list) else []:
            if isinstance(row, dict):
                old[identity(row)].append(row)
        for row in after if isinstance(after, list) else []:
            if isinstance(row, dict):
                new[identity(row)].append(row)
        for key in dict.fromkeys([*old, *new]):
            name = label(key)
            if len(old[key]) > 1 or len(new[key]) > 1:
                add(
                    name,
                    "Multiple source or output entries share this identity.",
                    "Review the saved documents; no automatic alignment was made.",
                    "Ambiguous alignment",
                )
            else:
                compare(
                    old[key][0] if old[key] else {},
                    new[key][0] if new[key] else {},
                    name,
                )

    def project(before, after, name):
        add(name, before.get("bullets", []), after.get("bullets", []))

    def role(before, after, name):
        add(name + " · bullets", before.get("bullets", []), after.get("bullets", []))
        align(
            before.get("selected_projects", []),
            after.get("projects", []),
            lambda r: str(r.get("name", "")).strip().casefold(),
            lambda k: name + " · project: " + k,
            project,
        )

    align(
        snapshot.get("experience", []),
        cv.get("experience", []),
        lambda r: tuple(
            str(r.get(k, "")).strip().casefold()
            for k in ("company", "role", "start_date", "end_date")
        ),
        lambda k: " / ".join(k),
        role,
    )
    for key in ("education", "certifications"):
        if cv.get("include_" + key) is False:
            add(
                key.title(),
                "Included in saved profile",
                "Excluded from tailored CV",
                "Omitted",
            )
    return changes


def _expected_cv_text(content, *, section_order=None, summary_visible=None, employer_projects_visible=None):
    cv = content.get("cv") if isinstance(content.get("cv"), dict) else {}
    snapshot = content.get("_profile_snapshot")
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    hidden = snapshot.get("cv_hidden_sections")
    hidden = hidden if isinstance(hidden, list) else []
    sections = section_order if isinstance(section_order, list) else resolve_cv_section_order(
        snapshot.get("cv_section_order"), hidden,
    )
    if summary_visible is None:
        summary_visible = "summary" not in hidden
    if employer_projects_visible is None:
        employer_projects_visible = "employer_projects" not in hidden
    summary = cv.get("summary")
    paragraphs = [item for item in summary if isinstance(item, str)] if summary_visible and isinstance(summary, list) else []
    experience_paragraphs = []
    project_paragraphs = []
    fields = {}
    if isinstance(cv.get("title"), str) and cv["title"].strip():
        fields["CV title"] = cv["title"]
    experiences = cv.get("experience")
    for experience in experiences if "experience" in sections and isinstance(experiences, list) else []:
        if not isinstance(experience, dict):
            continue
        for key in ("role", "company"):
            value = experience.get(key)
            if isinstance(value, str) and value.strip():
                fields[f"{key.title()} {len(fields) + 1}"] = value
        for date_key in ("start_date", "end_date"):
            value = experience.get(date_key)
            if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}", value):
                try:
                    value = datetime.strptime(value, "%Y-%m").strftime("%b %Y")
                except ValueError:
                    continue
                fields[f"Employment date {len(fields) + 1}"] = value
        bullets = experience.get("bullets")
        for bullet in bullets if isinstance(bullets, list) else []:
            if isinstance(bullet, str):
                experience_paragraphs.append(bullet)
        projects = experience.get("projects")
        for project in projects if employer_projects_visible and isinstance(projects, list) else []:
            if isinstance(project, dict):
                if isinstance(project.get("name"), str):
                    experience_paragraphs.append(project["name"])
                project_bullets = project.get("bullets")
                if isinstance(project_bullets, list):
                    experience_paragraphs.extend(
                        bullet for bullet in project_bullets if isinstance(bullet, str)
                    )
    skill_map = cv.get("skills")
    for skills in skill_map.values() if "skills" in sections and isinstance(skill_map, dict) else []:
        for skill in skills if isinstance(skills, list) else []:
            if isinstance(skill, str) and skill.strip():
                fields[f"Skill {len(fields) + 1}"] = skill
    selected_projects = cv.get("standalone_projects")
    if "projects" in sections and isinstance(selected_projects, list):
        source_projects = snapshot.get("standalone_projects")
        if isinstance(source_projects, list):
            project_rows = {
                row["name"]: row for row in source_projects
                if isinstance(row, dict) and isinstance(row.get("name"), str)
            }
            for selected in selected_projects:
                # A name shows the profile's bullets; {name, bullets} shows its own.
                name = selected.get("name") if isinstance(selected, dict) else selected
                if not isinstance(name, str) or name not in project_rows:
                    continue
                project_paragraphs.append(name)
                bullets = (selected if isinstance(selected, dict) else project_rows[name]).get("bullets")
                if isinstance(bullets, list):
                    project_paragraphs.extend(bullet for bullet in bullets if isinstance(bullet, str))
                row = project_rows[name]
                for key in ("context", "dates"):
                    if isinstance(row.get(key), str) and row[key].strip():
                        fields[f"Project {name} {key}"] = row[key]
                if isinstance(row.get("technologies"), list) and row["technologies"]:
                    fields[f"Project {name} technologies"] = ", ".join(
                        str(item) for item in row["technologies"])
    prose_by_section = {"experience": experience_paragraphs, "projects": project_paragraphs}
    for section in sections:
        paragraphs.extend(prose_by_section.get(section, ()))
    if "education" in sections and cv.get("include_education") is not False:
        education_rows = snapshot.get("education")
        for education in education_rows if isinstance(education_rows, list) else []:
            if not isinstance(education, dict):
                continue
            for key in ("degree", "institution"):
                value = education.get(key)
                if isinstance(value, str) and value.strip():
                    fields[f"Education {len(fields) + 1}"] = value
            highlights = education.get("highlights")
            if isinstance(highlights, list) and highlights:
                fields[f"Education {len(fields) + 1}"] = " · ".join(str(item) for item in highlights)
    if "certifications" in sections and cv.get("include_certifications") is not False:
        certifications = snapshot.get("certifications")
        for certification in certifications if isinstance(certifications, list) else []:
            if isinstance(certification, dict):
                details = ", ".join(
                    str(certification[key]) for key in ("issuer", "year") if certification.get(key)
                )
                certification = (
                    f"{certification.get('name', '')} ({details})" if details
                    else str(certification.get("name", ""))
                )
            if isinstance(certification, str) and certification.strip():
                fields[f"Certification {len(fields) + 1}"] = certification
    for section in ("publications", "activities"):
        entries = snapshot.get(section)
        if section in sections and isinstance(entries, list):
            for index, entry in enumerate(entries):
                if isinstance(entry, dict):
                    for bullet_index, bullet in enumerate(entry.get("bullets") or []):
                        if isinstance(bullet, str) and bullet.strip():
                            fields[f"{section.title()} {index} bullet {bullet_index}"] = bullet
                    entry = entry.get("text")
                if isinstance(entry, str) and entry.strip():
                    fields[f"{section.title()} {index}"] = entry
    return paragraphs, fields


def _expected_letter_text(content):
    letter = (
        content.get("cover_letter")
        if isinstance(content.get("cover_letter"), dict)
        else {}
    )
    letter_paragraphs = letter.get("paragraphs")
    paragraphs = (
        [item for item in letter_paragraphs if isinstance(item, str)]
        if isinstance(letter_paragraphs, list)
        else []
    )
    fields = {}
    for label, value in (
        ("Candidate name", letter.get("signature_name")),
        ("Job title", letter.get("role_title") or content.get("role_title")),
        ("Company", letter.get("company_name") or content.get("company_name")),
    ):
        if isinstance(value, str) and value.strip():
            fields[label] = value
    return paragraphs, fields


def lines_spare(layout, page_count, limit):
    """Whole body lines of blank space left on the last CV page, from the PDF's own measurement.

    ``None`` when the PDF carries no layout data or is over its page limit. The web UI shows
    this figure as given; it does no unit conversion of its own (WP7).
    """
    if not isinstance(layout, dict) or not isinstance(page_count, int) or page_count > limit:
        return None
    leading = layout.get("leading")
    pages = layout.get("pages")
    if type(leading) not in (int, float) or leading <= 0 or not isinstance(pages, list) or not pages:
        return None
    tail_mm = pages[-1].get("blank_tail_mm") if isinstance(pages[-1], dict) else None
    if type(tail_mm) not in (int, float):
        return None
    return int(tail_mm / 25.4 * 72 / leading + 1e-6)


def inspect_application_pdfs(folder, content, snapshot, manifest):
    """Run local advisory extraction checks on saved PDFs, without invoking Office."""
    from services.document_quality import inspect_cv_bullets, inspect_document

    identity = snapshot.get("identity") if isinstance(snapshot, dict) else {}
    identity = identity if isinstance(identity, dict) else {}
    pdfs = [path for path in _document_files(folder) if path.suffix.lower() == ".pdf"]
    key_scopes = {
        "cv_path": "cv",
        "cl_pdf_path": "cover_letter",
    }
    from services.manifest_paths import artifact_name

    manifest_names = {
        artifact_name(manifest.get(key)): scope
        for key, scope in key_scopes.items()
        if artifact_name(manifest.get(key))
    }
    reports = {}
    for path in pdfs:
        scope = manifest_names.get(path.name)
        if scope is None:
            scope = "cover_letter" if "cover_letter" in path.stem.lower() else "cv"
        layout = None
        if scope == "cover_letter":
            paragraphs, fields = _expected_letter_text(content)
        else:
            from renderers.cv_layout import read_layout_metadata

            layout = read_layout_metadata(path)
            content_with_snapshot = dict(content)
            content_with_snapshot["_profile_snapshot"] = snapshot
            paragraphs, fields = _expected_cv_text(
                content_with_snapshot, section_order=(layout or {}).get("section_order"),
                summary_visible=(layout or {}).get("summary_visible"),
                employer_projects_visible=(layout or {}).get("employer_projects_visible"),
            )
        for label in ("Candidate name", "Email"):
            value = identity.get("full_name" if label == "Candidate name" else "email")
            if isinstance(value, str) and value.strip():
                fields[label] = value
        report = inspect_document(
            path, expected_paragraphs=paragraphs, expected_fields=fields
        )
        if scope == "cv":
            report["layout"] = layout
            report["bullet_lines"] = inspect_cv_bullets(path)
        limit = PAGE_LIMITS[scope]
        report["page_limit"] = limit  # WP5: the web UI shows the limit from here, never its own
        if scope == "cv":
            report["lines_spare"] = lines_spare(layout, report.get("page_count"), limit)
        if isinstance(report.get("page_count"), int) and report["page_count"] > limit:
            report["warnings"].append(
                f"This {scope.replace('_', ' ')} PDF has {report['page_count']} pages; the target is {limit}."
            )
        reports[path.name] = report
    return reports


def _word_layout_freshness(folder, manifest):
    saved = manifest.get("word_layout")
    saved = saved if isinstance(saved, dict) else {}
    result = {}
    for path in _document_files(folder):
        if path.suffix.lower() != ".docx":
            continue
        row = saved.get(path.name)
        if not isinstance(row, dict) or not isinstance(row.get("artifact_sha256"), str):
            result[path.name] = {"status": "unknown", "report": row or {}}
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            result[path.name] = {"status": "unknown", "report": row}
            continue
        result[path.name] = {
            "status": "current" if digest == row["artifact_sha256"] else "stale",
            "report": row,
        }
    return result


def check_saved_word_layout(config, profile_id, job_id):
    """Run opt-in Word pagination checks and merge them into the run manifest."""
    from services.word_layout import inspect_word_layout

    folder = application_folder(config, profile_id, job_id)
    manifest_path = folder / "source" / "generation_result.json"
    manifest = {}
    if manifest_path.exists():
        try:
            value = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError("Cannot save Word pagination because the application manifest is unreadable.") from error
        if not isinstance(value, dict):
            raise ValueError("Cannot save Word pagination because the application manifest is not an object.")
        manifest = value
    saved = manifest.get("word_layout")
    if not isinstance(saved, dict):
        saved = {}
    report_by_name = {}
    cover_letter_path = manifest.get("cover_letter_path")
    from services.manifest_paths import artifact_name

    cover_letter_name = artifact_name(cover_letter_path)
    for path in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
        if not path.is_file() or path.suffix.lower() != ".docx":
            continue
        is_letter = path.name == cover_letter_name or "cover_letter" in path.stem.casefold()
        report = inspect_word_layout(path, page_limit=PAGE_LIMITS["cover_letter" if is_letter else "cv"])
        saved[path.name] = report
        report_by_name[path.name] = report
    manifest["word_layout"] = saved
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    from services.safe_files import write_json as _write_json_atomic

    _write_json_atomic(manifest_path, manifest)
    return report_by_name


def _document_files(folder, listing=None):
    """The application's documents, without sync conflict copies. ``listing`` reuses
    :func:`services.sync_conflicts.list_files` output, so the folder is listed once."""
    # Resolve both sides: the store's outputs folder may be linked to a sync folder (F1).
    from services.sync_conflicts import is_sync_conflict, list_files

    listing = list_files(folder) if listing is None else listing
    if not listing:
        return []
    root = Path(folder).resolve()
    names = set(listing)
    return [
        path
        for path in (Path(folder) / name for name in names)
        if path.suffix.lower() in {".pdf", ".docx", ".txt"}
        and not is_sync_conflict(path.name, names, is_dir=False)
        and path.is_file()
        and path.resolve().is_relative_to(root)
    ]


def _quality_fingerprint(paths, content, snapshot, manifest):
    pdfs = {}
    for path in paths:
        if path.suffix.lower() == ".pdf":
            try:
                pdfs[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                return None
    from services.manifest_paths import artifact_name

    # S4: basenames, so the same application fingerprints the same on the Mac and on Windows.
    inputs = [
        pdfs, content, snapshot, artifact_name(manifest.get("cv_path")),
        artifact_name(manifest.get("cl_pdf_path")),
    ]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode("utf-8")).hexdigest()


def _review_metadata(folder):
    warnings = []
    manifest = read_json(folder, "generation_result.json", warnings)
    for key in ("models", "token_usage"):
        if key in manifest and not isinstance(manifest[key], dict):
            warnings.append(
                f"{key} has an unsupported shape; historical values are unavailable."
            )
            manifest[key] = {}
    content = read_json(folder, "content.json", warnings)
    return manifest, content, warnings


def _application_summary(folder, content, manifest):
    letter = content.get("cover_letter")
    letter = letter if isinstance(letter, dict) else {}
    recorded_date = text(manifest.get("created_at"))
    title = text(content.get("role_title")) or text(letter.get("role_title"))
    status = {"failed": "Failed", "success": "Generated", "answers_only": "Answers only"}.get(
        text(manifest.get("status")), "Legacy / incomplete"
    )
    # A run that kept a valid CV when its letter failed (services.cover_letter_draft).
    if status == "Generated" and isinstance(content.get("cv"), dict) and not content.get("cover_letter"):
        status = "CV only"
    from services.application_stage import read_stage

    return {
        "job_id": folder.name,
        "title": title or folder.name.replace("_", " "),
        "company": text(content.get("company_name")) or text(letter.get("company_name")),
        "created_at": recorded_date or datetime.fromtimestamp(
            folder.stat().st_mtime, timezone.utc
        ).isoformat(timespec="seconds"),
        "date_source": "recorded" if recorded_date else "folder modified",
        "status": status,
        **read_stage(folder),
    }


def load_application_summary(config, profile_id, job_id):
    """Read recent-list labels without inspecting document bytes or layout."""
    folder = application_folder(config, profile_id, job_id)
    manifest, content, _ = _review_metadata(folder)
    return {
        **_application_summary(folder, content, manifest),
        "manifest": {"models": manifest.get("models", {})},
    }


def load_review(config, profile_id, job_id, *, include_quality=False):
    folder = application_folder(config, profile_id, job_id)
    manifest, content, warnings = _review_metadata(folder)
    snapshot = read_json(folder, "profile_snapshot.json", warnings)
    provenance = read_json(folder, "posting_provenance.json", warnings)
    saved_artifact_provenance = manifest.get("artifact_provenance")
    saved_artifact_provenance = (
        saved_artifact_provenance
        if isinstance(saved_artifact_provenance, dict)
        else {}
    )
    renderable_files = _document_files(folder)
    freshness = artifact_freshness(
        config.project_root,
        content,
        renderable_files,
        saved_artifact_provenance,
        profile_snapshot=snapshot or None,
    )
    cv = content.get("cv") if isinstance(content.get("cv"), dict) else {}
    letter = (
        content.get("cover_letter")
        if isinstance(content.get("cover_letter"), dict)
        else {}
    )
    explanation = manifest.get("tailoring_explanation")
    explanation = (
        {k: v for k, v in explanation.items() if isinstance(v, str) and v.strip()}
        if isinstance(explanation, dict)
        else {}
    )
    hit = manifest.get("cache_hit")
    calls = manifest.get("calls") if isinstance(manifest.get("calls"), list) else []
    run_type = (
        ("Reused draft + new calls" if calls else "Cached result")
        if hit is True
        else "Fresh draft" if hit is False else "Not recorded"
    )
    return {
        **_application_summary(folder, content, manifest),
        "path": str(folder),
        "manifest": manifest,
        "content": content,
        "snapshot": snapshot,
        "posting_provenance": provenance,
        "artifact_freshness": freshness,
        "word_layout": _word_layout_freshness(folder, manifest),
        "document_quality": (
            inspect_application_pdfs(folder, content, snapshot, manifest)
            if include_quality
            else {}
        ),
        "quality_fingerprint": _quality_fingerprint(
            renderable_files, content, snapshot, manifest
        ),
        "explanation": explanation,
        "warnings": warnings,
        "run_type": run_type,
        "changes": compare_cv(snapshot, cv) if snapshot and cv else [],
        "comparison_available": bool(snapshot and cv),
        "letter_words": (
            len(text(letter.get("paragraphs", [])).split()) if letter else None
        ),
    }
